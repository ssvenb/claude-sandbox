"""The jobs by which the user's executor reads the user's own files for the services, which open none of them (USR-01, USR-04;
jobs.py). Core code alone: they load no plugin's or agent's, and are handed no token. ARCHITECTURE.md says what goes over them.

    user-files            a worker, as long as its service: files watched, each change told with the file's version (USR-05, USR-09), a file looked at
                          (POLL-48), an entry of the authentication file as it is now with what its files hold (UPX-29, USR-11, USR-12)
    user-tree PATH NAME…  what is at PATH as `cp -a` sees it, less the names given (of what is in it itself, not deeper), as a tar whose names
                          are relative to it: "." the directory (or the file, or the link; PATH/. is what a link leads to) itself (AGS-03)
    user-login PATH       an agent's login file: the exclusive lock (flock) on its directory taken, waiting for whoever has it, then what it holds;
                          then each write it is told of, under that lock, which goes with the job (AGS-08, AGS-13)

What a file holds is said on this job's output alone, never in a message. The path of the last two is the agent's own to say (AGS-03, AGS-13), so none
may lead into the settings directory or to the services' keys and state."""
from __future__ import annotations

import base64
import contextlib
import fcntl
import json
import os
import select
import stat
import sys
import tarfile
import time
from pathlib import Path

from common.host import Die, say
from interfaces.service.host.client import state_place

from . import auth, config, federated, plan, scopes, versions

MISSING = 4  # user-tree's exit status where there is nothing at PATH (its service's NOTHING_THERE)
LOOK = 0.4  # seconds between two looks at the files watched (USR-05: a change is told within 2 s)
FILE_MAX = 1 << 20  # bytes of one file of an authentication
LOGIN_MAX = 16 << 20  # and of a login file
PIPE = 1 << 20  # bytes the pipe a tar goes through holds, where the kernel lets it


def _answer(value) -> None:
    data = json.dumps(value).encode() + b"\n"
    while data:
        data = data[os.write(1, data):]


# --- user-files --------------------------------------------------------------------------------------------------

def _of(settings_dir: str | None, files: dict | None) -> dict:
    """Where the user's files are: this process's own places, but for those a run has."""
    return {**os.environ, **({"SANDBOX_SETTINGS_DIR": settings_dir} if settings_dir else {}), **(files or {})}


def _base64(files: dict) -> dict:
    return {name: base64.b64encode(data).decode() for name, data in files.items()}


def entry(name: str, settings_dir: str | None = None, files: dict | None = None) -> dict:
    """The entry `name` of the authentication file as it is now, what the files in its place hold (AUTH-03), the host file of its type where it
    needs that one (USR-11), and the further files a federated credential among these names (`more`, by those names: USR-12), all in base64.
    `settings_dir`, `files` ({variable: path}): where a run has them, in place of this process's own."""
    env = _of(settings_dir, files)
    found = auth.load(env).get(name)
    if found is None:
        raise Die(f"No authentication '{name}' in {auth.auth_file(env)}.")
    held, host = auth.files_of(env, name, FILE_MAX), {}
    google = config.host_files_of([found.get("type")])
    for declared in google if plan.CREDENTIAL not in held else []:
        path = config.host_file(env, declared)
        with contextlib.suppress(OSError):
            data = auth.read_file(path, FILE_MAX)
            if data is not None:
                host[declared["env"]] = data
    more = {}
    for data in [held[plan.CREDENTIAL]] if plan.CREDENTIAL in held and google else host.values():
        try:
            if (further := federated.found(data, env)) is not None:
                more.update(further.files)
        except federated.Unusable as e:
            raise federated.refused(f"the authentication '{name}'", e) from None
    return {"entry": found, "files": _base64(held), "host_files": _base64(host), **({"more": _base64(more)} if more else {})}


def got(asked: dict) -> dict:
    """The answer to a `get`: the entry, or, with `plan`, its credential and that one's further files as a run's plan made now would have them (USR-13)."""
    where = asked.get("settings_dir"), asked.get("host_files")
    return {"plan_files": _base64(plan.renewed(_of(*where), asked["get"]))} if asked.get("plan") else entry(asked["get"], *where)


def user_files() -> int:
    watched: dict = {}
    said, until = b"", 0.0
    _answer({"ready": True})
    while True:
        if select.select([0], [], [], max(0.0, until - time.monotonic()))[0]:
            data = os.read(0, 1 << 16)
            if not data:
                return 0
            *lines, said = (said + data).split(b"\n")
            for line in lines:
                asked = json.loads(line)
                if "watch" in asked:
                    _watch(watched, asked["watch"], asked.get("seen"))
                elif "look" in asked:
                    _answer({"look": asked["look"], "version": versions.version(asked["look"])})
                elif "get" in asked:
                    try:
                        _answer({"get": asked["get"], **got(asked)})
                    except (Die, OSError) as e:
                        _answer({"get": asked["get"], "error": str(e)})
        if time.monotonic() >= until:
            until = time.monotonic() + LOOK
            for path, file in watched.items():
                if file.look():
                    _answer({"changed": path, "version": file.version})


def _watch(watched: dict, paths: list, seen: dict | None) -> None:
    """These files watched too: each as it is now, or, with `seen`, as it was when its service had it read, a difference told at once (USR-09)."""
    for path in paths:
        file = watched[path] = versions.Watched(path)
        if seen is not None and (path not in seen or seen[path] != file.version):
            _answer({"changed": path, "version": file.version})


# --- user-tree ---------------------------------------------------------------------------------------------------

def _own_places() -> list[Path]:
    """What is the sandbox's own, of which no request is answered with anything: the settings directory and the services' state."""
    return [Path(os.path.realpath(p)) for p in (state_place(), scopes.settings_dir(dict(os.environ)))]


def _not_the_sandboxs(path: str) -> str:
    """`path`, absolute; Die where it leads into a place of the sandbox's own."""
    if not os.path.isabs(path):
        raise Die(f"{path} is not an absolute path")
    if any(Path(os.path.realpath(path)).is_relative_to(own) for own in _own_places()):
        raise Die(f"{path} is the sandbox's own: it is read for nobody")
    return path


class _Exactly:
    """A file read as if it had `size` bytes, whatever becomes of it meanwhile (the user's agent may write it now): cut, or filled up
    with zeros, as tar(1) does."""

    def __init__(self, file, size: int):
        self.file, self.left = file, size

    def read(self, size: int = -1) -> bytes:
        size = self.left if size < 0 else min(size, self.left)
        data = self.file.read(size)
        self.left -= size
        return data + b"\0" * (size - len(data))


def _add(tar: tarfile.TarFile, path: str, name: str) -> bool:
    """What is at `path` in the tar as `name`: whether it is a directory. One that went meanwhile is left out, as is what no tar holds (a
    socket)."""
    try:
        info = tar.gettarinfo(path, name)
        if info is None:
            return False
        if not info.isreg():
            if info.islnk():  # a second name of a file there already: a file of its own, as each entry is copied
                info.type, info.linkname, info.size = tarfile.REGTYPE, "", os.lstat(path).st_size
            else:
                tar.addfile(info)
                return info.isdir()
        with open(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
            tar.addfile(info, _Exactly(f, info.size))
    except FileNotFoundError:
        pass
    return False


def user_tree(path: str, *names: str) -> int:
    path = _not_the_sandboxs(path)
    if os.path.basename(path) in ("", ".", ".."):  # what it leads to: walked by its real path, by which the sandbox's own places are known
        path = os.path.realpath(path)
    if not os.path.lexists(path):
        say(f"there is no {path}: {scopes.SEEN}", file=sys.stderr)
        return MISSING
    with contextlib.suppress(OSError):
        fcntl.fcntl(1, fcntl.F_SETPIPE_SZ, PIPE)
    own, path = _own_places(), os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))
    with os.fdopen(os.dup(1), "wb", buffering=0) as out, tarfile.open(fileobj=out, mode="w|", bufsize=1 << 18) as tar:
        tar.copybufsize = 1 << 18
        looking = [(path, ".")]
        while looking:
            at, name = looking.pop()
            if Path(at) in own or not _add(tar, at, name):
                continue
            for one in sorted(os.listdir(at), reverse=True):
                if name != "." or one not in names:
                    looking.append((os.path.join(at, one), f"{name}/{one}"))
    return 0


# --- user-login --------------------------------------------------------------------------------------------------

def _read(folder: int, name: str) -> tuple[bytes | None, str | None]:
    """What the login file holds (None: there is none), and why it is not to be written, where it is not."""
    fixed = None
    try:
        st = os.lstat(name, dir_fd=folder)
        if stat.S_ISLNK(st.st_mode):
            fixed = f"{name} is a link"
        elif st.st_uid != os.geteuid():
            fixed = f"{name} is not yours"
        fd = os.open(name, os.O_RDONLY | os.O_NONBLOCK, dir_fd=folder)
    except FileNotFoundError:
        return None, fixed
    with os.fdopen(fd, "rb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise Die(f"{name} is no regular file")
        data = f.read(LOGIN_MAX + 1)
    if len(data) > LOGIN_MAX:
        raise Die(f"{name} is more than {LOGIN_MAX >> 20} MiB")
    return data, fixed


def _replace(folder: int, name: str, data: bytes) -> None:
    """`name` in `folder` replaced by a file holding `data` (mode 0600), in one step."""
    tmp = f".{name}.{os.urandom(6).hex()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, name, src_dir_fd=folder, dst_dir_fd=folder)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp, dir_fd=folder)
        raise


def _write(folder: int, name: str, key: str, value: dict, entry: str | None = None) -> None:
    data, fixed = _read(folder, name)
    if fixed:
        raise Die(f"{fixed}: it is left as it is")
    try:
        login = {} if data is None else json.loads(data)
    except ValueError:
        login = None
    if not isinstance(login, dict):
        raise Die(f"{name} holds no JSON object: it is left as it is")
    kept = login.get(key) if isinstance(login.get(key), dict) else {}
    login[key] = value if entry is None else {**kept, entry: value}
    _replace(folder, name, json.dumps(login, indent=2).encode())


def sign(path: Path, login: bytes) -> None:
    """USR-23: what a sign-in left, `login`, in the user's login file `path`, under the lock on its directory (AGS-08): each key it has, the file's others kept."""
    try:
        new = json.loads(login)
    except ValueError:
        new = None
    if not isinstance(new, dict):
        raise Die("the sign-in left a login that is no JSON object: yours is left as it is")
    try:
        folder = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    except OSError as e:
        raise Die(f"{path.parent} cannot be opened: {e.strerror}: {scopes.SEEN}") from None
    try:
        fcntl.flock(folder, fcntl.LOCK_EX)
        data, fixed = _read(folder, path.name)
        if fixed:
            raise Die(f"{fixed}: it is left as it is")
        try:
            before = json.loads(data) if data else {}
        except ValueError:
            before = {}  # nothing of it is of use to anybody
        _replace(folder, path.name, json.dumps({**(before if isinstance(before, dict) else {}), **new}, indent=2).encode())
    finally:
        os.close(folder)


def user_login(path: str) -> int:
    path = _not_the_sandboxs(path)
    directory, name = os.path.split(path)
    if not name or name in (".", ".."):
        raise Die(f"{path} names no file")
    try:
        folder = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    except FileNotFoundError:  # no file, and nothing to lock
        _answer({"file": None, "version": None, "fixed": f"there is no {directory}: {scopes.SEEN}"})
        return 0
    fcntl.flock(folder, fcntl.LOCK_EX)
    version = versions.version(path)  # before it is read (USR-09)
    data, fixed = _read(folder, name)
    _answer({"file": None if data is None else data.decode("utf-8", "replace"), "version": version, **({"fixed": fixed} if fixed else {})})
    for line in sys.stdin:
        try:
            _write(folder, name, **json.loads(line)["write"])
            _answer({"ok": True, "version": versions.version(path)})
        except (Die, OSError) as e:
            _answer({"error": f"{name}: {e.strerror}" if isinstance(e, OSError) else str(e)})
    return 0
