"""The Docker adapter's volumes and secrets (ARCHITECTURE.md › Volumes and secrets on Docker): directories of the
user's in `env`'s HOME, where the sandbox service's container has them of the stack's volume, at the places at which the sandbox kept those files before
there were volumes (RTM-13). Docker is handed the directory as a mount's source.

    volumes = Volumes(env, cleared, by_hand)    `cleared(folder)` removes what other users wrote in a directory of the user's; `by_hand(folder)`
                                                is the command with which root removes it on the host
    volumes.create(name, labels), .list(labels), .within(name, path), .remove(name)
    secrets = Secrets(env)
    secrets.put(name, key, data), .remove(name, key), .mounted(name, keys)

A name is a place by the tables below, and no other place is reached by one: each folder on the way is entered without
following a link, but for what lies above the sandbox's own (~/.local/share may be one). What a volume holds is its
workloads' to write, so a path in one is looked at a folder at a time too (RTM-12); without a broker, which opens each
source once more itself, nothing holds it so until Docker has mounted it.

The labels a volume was made with lie in ~/.local/state/claude-sandbox/volumes, out of its workloads' reach; a folder without
such a file, one from before there were volumes, is a volume without labels. A run's mirror is found by the end of its
folder's name, its RUN_ID; the rest of that name (MIR-01) comes from two labels, and is read back off it.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import secrets
import shutil
import stat
import threading
import time
from pathlib import Path

from . import Failed, NotFound, Refused

LINK = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
AGENT = r"[a-z0-9][a-z0-9-]*"
RUN_ID = r"[0-9a-f]{6}"
OWN = r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}"  # a plugin's volume's name, a value's key (CRED-04)
SHARE, STATE, MIRRORS = ".local/share", ".local/state", ".agent-workspaces"
# Each kind of volume: its name, the folder of HOME it is under, and the folders from there on. A run's mirror is found by its
# RUN_ID, whatever comes before it.
VOLUMES = (
    (re.compile(rf"home/({AGENT})/({RUN_ID})"), STATE, ("claude-sandbox", "agent", "homes", "{0}", "{1}")),
    (re.compile(r"data/([^/\0]+)"), SHARE, ("claude-sandbox", "data", "{0}")),
    (re.compile(rf"plugin/([A-Za-z0-9][A-Za-z0-9._-]*)/({RUN_ID})/({OWN})"), SHARE, ("claude-sandbox", "plugins", "{0}", "{1}", "{2}")),
)
MIRROR = re.compile(rf"workspace/({RUN_ID})")
OF_A_RUN = re.compile(rf".+-({RUN_ID})")  # a mirror's folder: <repo>-<date>-<RUN_ID>
REPO, DATE = "claude-sandbox.repo", "claude-sandbox.date"  # the labels a mirror's folder is named after, and read back off it
# A service's folder for the secrets it names, in the state directory; a run's credentials lie where they always did.
SERVICES = {"sandbox": "sessions", "agent": "agent", "plugin-data": "plugin-data", "credproxy": "credproxy", "delegation": "delegation"}
LABELS = ("claude-sandbox", "volumes")  # under STATE: <the volume's name, a `/` as `+`>.json
SECRET = re.compile(r"([a-z-]+)/([A-Za-z0-9_][A-Za-z0-9_.-]{0,127})")
changing = threading.Lock()  # a secret's values are the one service's whose it is, which is one process


def home_of(env) -> Path:
    return Path(env.get("HOME") or Path.home())


def entered(base: Path, parts, make: bool) -> int:
    """The folder `parts` under `base`, opened: its folders, and `base` with what it lacks above it, made (0700) where
    missing (`make`), those there left as they are. FileNotFoundError where one is missing, Refused where one is a link
    or no folder: then nothing is made through it."""
    if make:
        missing, at = [], base
        while not os.path.lexists(at):
            missing.append(at)
            at = at.parent
        for folder in reversed(missing):
            with contextlib.suppress(FileExistsError):
                os.mkdir(folder, 0o700)
    fd = os.open(base, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        for part in parts:
            if make:
                with contextlib.suppress(FileExistsError):
                    os.mkdir(part, 0o700, dir_fd=fd)
            try:
                inner = os.open(part, LINK, dir_fd=fd)
            except FileNotFoundError:
                raise
            except OSError:
                raise Refused(f"{base.joinpath(*parts)} leads through a symbolic link or no directory ({part})") from None
            os.close(fd)
            fd = inner
        return fd
    except BaseException:
        os.close(fd)
        raise


def put(folder: int, name: str, data: bytes, beside: int | None = None) -> None:
    """The file `name` (0600) of `data` in `folder`, replacing one there in one step; written in `beside`, where given,
    which whoever sees `folder` does not see."""
    at = folder if beside is None else beside
    tmp = f".put-{secrets.token_hex(8)}"
    try:
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=at), "wb") as f:
            f.write(data)
        os.rename(tmp, name, src_dir_fd=at, dst_dir_fd=folder)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp, dir_fd=at)
        raise


@contextlib.contextmanager
def _said(what: str):
    """An OSError as the port's `failed`: `what`, and why."""
    try:
        yield
    except OSError as e:
        raise Failed(f"{what}: {e.strerror or e}") from None


class Volumes:
    def __init__(self, env, cleared, by_hand):
        self.home, self.cleared, self.by_hand = home_of(env), cleared, by_hand

    def _place(self, name: str, labels=None) -> tuple[Path, tuple] | None:
        """Where the volume is: a folder and the folders from there on; None for a mirror that is not there, but with
        `labels`, which say where it is to be. Refused for a name of no kind."""
        for form, base, parts in VOLUMES:
            if (m := form.fullmatch(name)) and not {".", ".."} & set(m.groups()):
                return self.home / base, tuple(p.format(*m.groups()) for p in parts)
        m = MIRROR.fullmatch(name)
        if m is None:
            raise Refused(f"'{name}' is no volume's name")
        there = self._mirrors(m[1])
        if there:
            return self.home, (MIRRORS, there[0])
        if labels is None:
            return None
        repo, date = labels.get(REPO) or "repo", labels.get(DATE) or time.strftime("%Y%m%d", time.gmtime())
        for label, value in ((REPO, repo), (DATE, date)):
            if re.search(r"[/:\0]", value):
                raise Refused(f"the volume {name}: its label {label} is part of a folder's name, without '/', ':' and NUL, not {value!r}")
        return self.home, (MIRRORS, f"{repo}-{date}-{m[1]}")

    def _mirrors(self, run_id: str) -> list[str]:
        """The folders of that run's mirror, by name: one, but where something went wrong before."""
        return sorted(p.name for p in self._folders(self.home / MIRRORS) if (of := OF_A_RUN.fullmatch(p.name)) and of[1] == run_id)

    @staticmethod
    def _folders(at: Path) -> list[Path]:
        try:
            return [p for p in at.iterdir() if p.is_dir() and not p.is_symlink()]
        except OSError:
            return []

    def _names(self):
        """Every volume there is."""
        state, share = self.home / STATE / "claude-sandbox/agent/homes", self.home / SHARE / "claude-sandbox"
        yield from (f"home/{a.name}/{r.name}" for a in self._folders(state) for r in self._folders(a))
        yield from (f"workspace/{m[1]}" for p in self._folders(self.home / MIRRORS) if (m := OF_A_RUN.fullmatch(p.name)))
        yield from (f"data/{p.name}" for p in self._folders(share / "data"))
        yield from (f"plugin/{p.name}/{r.name}/{v.name}" for p in self._folders(share / "plugins") for r in self._folders(p) for v in self._folders(r))

    def _file(self, name: str) -> str:
        return name.replace("/", "+") + ".json"

    def create(self, name: str, labels: dict) -> None:
        place = self._place(name, labels)
        if MIRROR.fullmatch(name):
            labels = {k: v for k, v in labels.items() if k not in (REPO, DATE)}
        with _said(f"the volume {name} cannot be made"):
            there = os.path.lexists(place[0].joinpath(*place[1]))
            os.close(entered(*place, make=True))
            if labels and not there:
                folder = entered(self.home / STATE, LABELS, make=True)
                try:
                    put(folder, self._file(name), json.dumps(labels).encode())
                finally:
                    os.close(folder)

    def list(self, labels: dict) -> list:
        found = []
        for name in sorted(set(self._names())):
            try:
                place = self._place(name)
                file = self.home.joinpath(STATE, *LABELS, self._file(name))
                its = json.loads(file.read_text()) if file.is_file() else {}
                if MIRROR.fullmatch(name):
                    its[REPO], its[DATE] = place[1][-1].rsplit("-", 2)[:2]
            except (Refused, OSError, ValueError, TypeError):
                continue  # a folder that is no volume, or went meanwhile
            if labels.items() <= its.items():
                found.append({"name": name, "labels": its})
        return found

    def within(self, name: str, path: str | None = None) -> str:
        """Where the volume, or `path` in it, is on this machine (RTM-12); NotFound where there is no such volume."""
        place = self._place(name)
        try:
            if place is None:
                raise FileNotFoundError
            root = entered(*place, make=False)
        except FileNotFoundError:
            raise NotFound(f"there is no volume {name}") from None
        except OSError as e:
            raise Failed(f"the volume {name}: {e.strerror}") from None
        where = place[0].joinpath(*place[1])
        try:
            if path is None:
                return str(where)
            parts = path.split("/")
            if not path or "" in parts or "." in parts or ".." in parts or "\0" in path:
                raise Refused(f"the volume {name} has no path '{path}': one in it is relative, without '..'")
            inside = [root]
            try:
                for n, part in enumerate(parts):
                    there = os.stat(part, dir_fd=inside[-1], follow_symlinks=False)
                    if stat.S_ISLNK(there.st_mode):
                        raise Refused(f"the path '{path}' in the volume {name} leads through a symbolic link")
                    if n < len(parts) - 1:
                        inside.append(os.open(part, LINK, dir_fd=inside[-1]))
            except OSError:
                raise Refused(f"the path '{path}' in the volume {name} is not there") from None
            finally:
                for fd in inside[1:]:
                    os.close(fd)
            return str(where / path)
        finally:
            os.close(root)

    def remove(self, name: str) -> bool:
        """RTM-11: the volume gone with all in it, whoever wrote it: whether there was one."""
        try:
            where = Path(self.within(name))
        except NotFound:
            return False
        m = MIRROR.fullmatch(name)
        for folder in [where.parent / other for other in self._mirrors(m[1])] if m else [where]:
            self._cleared(name, folder)
        with contextlib.suppress(FileNotFoundError), _said(f"the volume {name}: its labels"):
            self.home.joinpath(STATE, *LABELS, self._file(name)).unlink(missing_ok=True)
        if name.startswith("plugin/"):  # its run's folder and its plugin's, once they are empty
            with contextlib.suppress(OSError):
                where.parent.rmdir()
                where.parent.parent.rmdir()
        return True

    def _cleared(self, name: str, folder: Path) -> None:
        """The folder gone; Failed, naming it and how to remove it (MIR-05), where something of it is left."""
        shutil.rmtree(folder, ignore_errors=True)
        if not os.path.lexists(folder):
            return
        why = ""
        try:
            self.cleared(str(folder))
        except (Failed, Refused, NotFound) as e:
            why = f" ({e})"
        shutil.rmtree(folder, ignore_errors=True)
        if os.path.lexists(folder):
            raise Failed(f"could not remove everything in {folder}, the volume {name}{why}; remove it with: {self.by_hand(str(folder))}")


class Secrets:
    """Each a folder (0700) of files (0600), one a value, replaced by a rename (RTM-14). A mount is the folder itself, so
    that a value put later shows; one of some `keys` alone is a folder beside it that is kept as those are."""

    def __init__(self, env):
        self.state = home_of(env) / STATE

    def _place(self, name: str) -> tuple[tuple, str]:
        m = SECRET.fullmatch(name)
        if m and m[1] == "credentials":
            return ("claude-sandbox", "credentials", "runs", m[2]), "credentials"
        if m is None or m[1] not in SERVICES:
            raise Refused(f"'{name}' is no secret's name")
        return ("claude-sandbox", SERVICES[m[1]], "secrets"), m[2]

    @contextlib.contextmanager
    def _held(self, name: str, make: bool):
        """The folder the secret's is in, opened, and its name there; None where it is missing and not to be made."""
        parts, own = self._place(name)
        with changing, _said(f"the secret {name}"):
            try:
                parent = entered(self.state, parts, make)
            except FileNotFoundError:
                yield None, own
                return
            try:
                yield parent, own
            finally:
                os.close(parent)

    @staticmethod
    def _folder(parent: int, name: str, make: bool) -> int | None:
        if make:
            with contextlib.suppress(FileExistsError):
                os.mkdir(name, 0o700, dir_fd=parent)
        try:
            return os.open(name, LINK, dir_fd=parent)
        except FileNotFoundError:
            return None
        except OSError:
            raise Refused(f"'{name}' is a symbolic link or no directory") from None

    def _views(self, parent: int, own: str) -> dict:
        """The folders of some of its keys alone: {folder's name: its keys}; none of another's whose name begins with this one's."""
        found = {}
        for entry in os.listdir(parent):
            if re.fullmatch(rf"\.{re.escape(own)}-[0-9a-f]{{16}}\.keys", entry):
                with os.fdopen(os.open(entry, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=parent)) as f:
                    found[entry.removesuffix(".keys")] = json.load(f)
        return found

    def put(self, name: str, key: str, data: bytes) -> None:
        with self._held(name, make=True) as (parent, own):
            for folder in (own, *(v for v, keys in self._views(parent, own).items() if key in keys)):
                fd = self._folder(parent, folder, make=True)
                try:
                    put(fd, key, data, beside=parent)
                finally:
                    os.close(fd)

    def remove(self, name: str, key: str | None = None) -> bool:
        """The value `key`, or all of it, gone: whether there was one."""
        with self._held(name, make=False) as (parent, own):
            if parent is None:
                return False
            views, there = self._views(parent, own), False
            for folder in (*views, own):
                fd = self._folder(parent, folder, make=False)
                if fd is None:
                    continue
                there = there or key is None and folder == own
                try:
                    for value in os.listdir(fd) if key is None else [key]:
                        with contextlib.suppress(FileNotFoundError):
                            if stat.S_ISDIR(os.lstat(value, dir_fd=fd).st_mode):  # a place for another mount in this one
                                shutil.rmtree(value, dir_fd=fd)
                                continue
                            os.unlink(value, dir_fd=fd)
                            there = True
                finally:
                    os.close(fd)
                if key is None:
                    os.rmdir(folder, dir_fd=parent)
            for view in views if key is None else ():
                os.unlink(f"{view}.keys", dir_fd=parent)
            return there

    def mounted(self, name: str, keys=None) -> str:
        """The folder a mount of the secret, or of those `keys` of it, is of; made where no value was put yet. Of a service whose directory this
        process's container has not (ARCHITECTURE.md, A service without the broker): its place, which whoever mounts it finds on the host or refuses."""
        parts, own = self._place(name)
        if keys is None and os.path.lexists(self.state / parts[0]) and not os.path.lexists(self.state.joinpath(*parts[:2])):
            return str(self.state.joinpath(*parts, own))
        with self._held(name, make=True) as (parent, _):
            whole = self._folder(parent, own, make=True)
            try:
                if keys is None:
                    return str(self.state.joinpath(*parts, own))
                view = f".{own}-{hashlib.sha256(json.dumps(sorted(set(keys))).encode()).hexdigest()[:16]}"
                put(parent, f"{view}.keys", json.dumps(sorted(set(keys))).encode())
                fd = self._folder(parent, view, make=True)
                try:
                    for key in set(keys):
                        with contextlib.suppress(FileNotFoundError):
                            with os.fdopen(os.open(key, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=whole), "rb") as f:
                                put(fd, key, f.read(), beside=parent)
                finally:
                    os.close(fd)
                return str(self.state.joinpath(*parts, view))
            finally:
                os.close(whole)
