#!/usr/bin/env python3
"""Layer 3, the agent service's daemon (REQUIREMENTS.md › Services › The agent service): one per user,
its systemd user unit's command (service.json), on the service interface (services/interface). What
a plugin has for the agent and the agent for a plugin, per open run (AGS-01), and the files an agent
keeps on the host: each run's home copy (AGS-02..AGS-07, AGS-10).

Its ops, each a run's plugin's or agent's (`plugin:<name>@<run>`, `agent:<name>@<run>`), each about
that run alone (SVC-31):

    agent_auth_provide()             a plugin brings the agent's credentials        (a plugin's)
    agent_auth_provided()            whether one of the run said so                 (the agent's, a plugin's)
    agent_home_handed(entries)       the agent's home as handed the sandbox         (the agent's)
    agent_home_spec()                that, for a container beside the sandbox       (a plugin's)
    agent_home()                     the run's home copy, homes/<agent>/<RUN_ID> (0700), made where
                                     there is none (one where the agent kept it before moved first,
                                     AGS-07): its path, which the agent mounts      (the agent's)
    agent_home_copy(source, target, exclude?)   a path of the user's copied into it as `cp -a`
                                     does, the names `exclude` lists left out, replacing `target`
    agent_home_put(path, data), agent_home_remove(path), agent_home_prune(keep)
    agent_login_put(path, key, value, entry?)   the user's login file `path` (the claude agent's
                                     .credentials.json) with `value` as its `key` (or `key`'s `entry`),
                                     its other keys kept, under a lock on its directory, replaced in
                                     one step (AGS-08): what the agent's provider refreshed (a job of
                                     the credential proxy's, AGT-12, AGT-29)              (the agent's)

A path in the copy is relative, holds no `..` and leads through no link in it (bad_request, nothing
written); what it names is replaced, never written through (AGS-10). A run's home copy is kept when the
run closes and across the daemon's restarts (AGS-06), until the driver's forget_run (AGS-05): which
copy is the run's is in runs/<run>/home.json, kept with it. Then the run's copy where an agent kept it
before (AGS-07's place) goes too, whichever agent's: no agent writes a file on the host itself (SVC-50).

The standard library alone.
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import secrets
import shutil
import stat
import sys
import time
from pathlib import Path

if __name__ == "__main__":  # as its unit runs it: the core's packages, from this checkout
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from services.interface.server import Error, Service  # noqa: E402

SERVICE = "agent"  # its name, and its directory's (SVC-10)
HOMES = "homes"  # in its directory: homes/<agent>/<RUN_ID>, each run's home copy (AGS-02)
RECORD = "home.json"  # in a run's directory: whose home copy is the run's, kept until forget_run
RUN_ID = re.compile(r"[0-9a-f]{6}")
NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
LOCK_WAIT = 60  # seconds the login file's directory may stay locked by another before a write gives up


def run_id_of(run) -> str:
    """The run's RUN_ID: its environment's, else its id on the services' first part."""
    found = (run.args.get("env") or {}).get("RUN_ID") or run.id.split("-", 1)[0]
    if not RUN_ID.fullmatch(found):
        raise Error("bad_request", f"run {run.id} has no RUN_ID (6 hex chars) to keep its home copy under")
    return found


def parts(path) -> list[str]:
    """AGS-10: a path in the copy as its names; bad_request where it is absolute or holds `..`."""
    if not isinstance(path, str) or not path or path.startswith("/") or "\0" in path:
        raise Error("bad_request", f"'{path}' is not a relative path in the run's home copy")
    names = [p for p in path.split("/") if p not in ("", ".")]
    if not names or ".." in names:
        raise Error("bad_request", f"'{path}' is not a path in the run's home copy (no '..')")
    return names


def walk(root: Path, names: list[str], make: bool) -> int | None:
    """The directory that holds the path's last name, opened (a descriptor) through no link: its
    directories made where missing (`make`), else None where one is missing; bad_request where one
    is a link or no directory (AGS-10)."""
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    for name in names[:-1]:
        try:
            nxt = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
        except FileNotFoundError:
            if not make:
                os.close(fd)
                return None
            try:
                os.mkdir(name, 0o700, dir_fd=fd)
                nxt = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            except OSError as e:
                os.close(fd)
                raise Error("bad_request", f"'{'/'.join(names)}': {e.strerror}") from None
        except OSError:
            os.close(fd)
            raise Error("bad_request", f"'{'/'.join(names)}' leads through a link or a file in the run's home copy") from None
        os.close(fd)
        fd = nxt
    return fd


def drop(fd: int, name: str) -> None:
    """What `name` in the directory `fd` is, gone: a link or a file unlinked, a directory with all it holds."""
    try:
        st = os.lstat(name, dir_fd=fd)
    except FileNotFoundError:
        return
    if stat.S_ISDIR(st.st_mode):
        shutil.rmtree(name, dir_fd=fd)
    else:
        os.unlink(name, dir_fd=fd)


class Agent(Service):
    """The agent service."""

    def __init__(self):
        super().__init__(SERVICE)
        both, plugin, agent = ("plugin", "agent"), ("plugin",), ("agent",)
        self.op("agent_auth_provide", callers=plugin)(self.auth_provide)
        self.op("agent_auth_provided", callers=both)(lambda call: bool(self._run(call).state.get("auth")))
        self.op("agent_home_handed", args={"entries": "array"}, callers=agent)(self.home_handed)
        self.op("agent_home_spec", callers=plugin)(lambda call: list(self._run(call).state.get("home") or []))
        self.op("agent_home", callers=agent)(lambda call: str(self.copy_of(call)))
        self.op("agent_home_copy", args={"source": "string", "target": "string", "exclude": ("array", False)},
                callers=agent)(self.home_copy)
        self.op("agent_home_put", args={"path": "string", "data": "string"}, callers=agent)(self.home_put)
        self.op("agent_home_remove", args={"path": "string"}, callers=agent)(self.home_remove)
        self.op("agent_home_prune", args={"keep": "array"}, callers=agent)(self.home_prune)
        self.op("agent_login_put", args={"path": "string", "key": "string", "value": "object", "entry": ("string", False)},
                callers=agent)(self.login_put)

    def keep(self) -> tuple:
        return (RECORD,)

    def _run(self, call):
        if call.run is None:
            raise Error("refused", f"{call.caller.identity} may not call {call.op}: it is no run's")
        return call.run

    # --- what a plugin says for the agent, and the agent for a plugin (AGS-01) ----------------------

    def auth_provide(self, call):
        run = self._run(call)
        with run.lock:
            run.state["auth"] = True
            self.save(run)
        return None

    def home_handed(self, call, entries):
        run = self._run(call)
        if not all(isinstance(e, str) for e in entries):
            raise Error("bad_request", "agent_home_handed: the entries are strings")
        with run.lock:
            run.state["home"] = list(entries)
            self.save(run)
        return None

    # --- the run's home copy (AGS-02..AGS-07, AGS-10) -----------------------------------------------

    def copy_of(self, call) -> Path:
        """The run's home copy, made where there is none (AGS-02), the one where the agent kept it
        before moved there first (AGS-07); which it is recorded with the run (AGS-05)."""
        run = self._run(call)
        agent, run_id = call.caller.name, run_id_of(run)
        if not NAME.fullmatch(agent):
            raise Error("bad_request", f"'{agent}' is no agent's name to keep a home copy under")
        with run.lock:
            homes = self.dir / HOMES / agent
            homes.mkdir(mode=0o700, parents=True, exist_ok=True)
            copy = homes / run_id
            if not copy.is_dir() or copy.is_symlink():
                if copy.is_symlink() or copy.exists():
                    fd = os.open(homes, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                    try:
                        drop(fd, run_id)
                    finally:
                        os.close(fd)
                old = self.before(run, agent, run_id)
                if old is not None:
                    shutil.move(str(old), str(copy))
                    try:
                        old.parent.rmdir()  # the agent's old place, where nothing else is left in it
                    except OSError:
                        pass
                else:
                    copy.mkdir(mode=0o700)
            os.chmod(copy, 0o700)
            record = run.dir / RECORD
            if not record.exists():
                tmp = run.dir / f".{RECORD}.{secrets.token_hex(4)}"
                tmp.write_text(json.dumps({"agent": agent, "run_id": run_id}))
                os.replace(tmp, record)
        return copy

    @staticmethod
    def before(run, agent: str, run_id: str) -> Path | None:
        """AGS-07: the run's copy where the agent kept it before, in the run's environment's
        ${XDG_STATE_HOME:-$HOME/.local/state}/claude-sandbox/<agent>-home/<RUN_ID>; None where there is none."""
        env = run.args.get("env") or {}
        base = env.get("XDG_STATE_HOME") or (f"{env['HOME']}/.local/state" if env.get("HOME") else "")
        if not base:
            return None
        old = Path(base) / "claude-sandbox" / f"{agent}-home" / run_id
        return old if old.is_dir() and not old.is_symlink() else None

    def _in_home(self, call, path, make: bool):
        """The home copy's directory holding `path`'s last name (a descriptor, None where missing and
        not `make`), and that name."""
        names = parts(path)
        return walk(self.copy_of(call), names, make), names[-1]

    def home_copy(self, call, source, target, exclude=None):
        """AGS-03: `source` copied as `cp -a` does to `target`, replacing it; `exclude`'s names left out."""
        exclude = list(exclude or [])
        if not all(isinstance(e, str) for e in exclude):
            raise Error("bad_request", "agent_home_copy: exclude is names")
        src = Path(source)
        if not src.is_absolute() or not os.path.lexists(src):
            raise Error("bad_request", f"agent_home_copy: there is no {source} to copy")
        fd, name = self._in_home(call, target, make=True)
        try:
            tmp = f".copy-{secrets.token_hex(6)}"
            dest = f"/proc/self/fd/{fd}/{tmp}"
            try:
                if src.is_symlink():
                    os.symlink(os.readlink(src), tmp, dir_fd=fd)
                elif src.is_dir():
                    shutil.copytree(src, dest, symlinks=True, ignore=shutil.ignore_patterns(*exclude) if exclude else None)
                else:
                    shutil.copy2(src, dest, follow_symlinks=False)
                drop(fd, name)
                os.rename(tmp, name, src_dir_fd=fd, dst_dir_fd=fd)
            except (OSError, shutil.Error) as e:
                try:
                    drop(fd, tmp)
                except OSError:
                    pass
                raise Error("failed", f"agent_home_copy: could not copy {source} to {target}: {e}") from None
        finally:
            os.close(fd)
        return None

    def home_put(self, call, path, data):
        """AGS-04: a file of `data` at `path` (0600), replacing what was there."""
        fd, name = self._in_home(call, path, make=True)
        try:
            tmp = f".put-{secrets.token_hex(6)}"
            out = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
            with os.fdopen(out, "w", encoding="utf-8") as f:
                f.write(data)
            if _is_dir(fd, name):  # a file replaces a link or a file in one step; a directory goes first
                drop(fd, name)
            os.rename(tmp, name, src_dir_fd=fd, dst_dir_fd=fd)
        finally:
            os.close(fd)
        return None

    def home_remove(self, call, path):
        """AGS-04: what `path` names gone; nothing there: nothing changes."""
        fd, name = self._in_home(call, path, make=False)
        if fd is None:
            return None
        try:
            drop(fd, name)
        finally:
            os.close(fd)
        return None

    def home_prune(self, call, keep):
        """AGS-04: all but the names `keep` lists gone from the copy."""
        if not all(isinstance(k, str) for k in keep):
            raise Error("bad_request", "agent_home_prune: keep is names")
        fd = os.open(self.copy_of(call), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            for name in os.listdir(fd):
                if name not in keep:
                    drop(fd, name)
        finally:
            os.close(fd)
        return None

    # --- the user's agent login file (AGS-08) ----------------------------------------------------------

    def login_put(self, call, path, key, value, entry=None):
        """The agent's refreshed login written into the user's login file `path` (`.credentials.json`
        in the claude agent's config directory): `value` as its `key` (or as `key`'s `entry`), its
        other keys kept, under a lock on its directory (that held by the descriptor handed with the
        request, where one came: the provider's own), replacing the file in one step (mode 0600)."""
        self._run(call)
        name = os.path.basename(path)
        if not os.path.isabs(path) or ".." in path.split("/") or not name or name in (".", "..") or not key:
            raise Error("bad_request", f"agent_login_put: '{path}' is no login file's absolute path")
        try:
            folder = os.open(os.path.dirname(path), os.O_RDONLY | os.O_DIRECTORY)
        except OSError as e:
            raise Error("not_found", f"agent_login_put: {os.path.dirname(path)}: {e.strerror}") from None
        lock = folder
        try:
            handed = call.fds[0] if call.fds else None
            if handed is not None:
                mine, theirs = os.fstat(folder), os.fstat(handed)
                if (mine.st_dev, mine.st_ino) != (theirs.st_dev, theirs.st_ino):
                    raise Error("bad_request", f"agent_login_put: the descriptor handed is not {os.path.dirname(path)}'s")
                lock = handed  # its lock, the provider's own: taken already
            if os.fstat(folder).st_uid != os.geteuid():
                raise Error("refused", f"agent_login_put: {os.path.dirname(path)} is not yours")
            deadline = time.monotonic() + LOCK_WAIT
            while True:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise Error("timeout", f"agent_login_put: {os.path.dirname(path)} stayed locked {LOCK_WAIT} s") from None
                    time.sleep(0.1)
            data = _read_login(folder, name)
            if entry is None:
                data[key] = value
            else:
                kept = data.get(key) if isinstance(data.get(key), dict) else {}
                data[key] = {**kept, entry: value}
            _replace(folder, name, json.dumps(data, indent=2).encode())
        finally:
            os.close(folder)  # its lock with it, where it took one of its own
        return None

    # --- the run deleted for good (AGS-05) -----------------------------------------------------------

    def forgetting(self, run_id: str) -> None:
        self.forget_before(run_id.split("-", 1)[0])
        record = self.run_dir(run_id) / RECORD
        try:
            said = json.loads(record.read_text())
            agent, rid = said["agent"], said["run_id"]
        except (OSError, ValueError, KeyError, TypeError):
            return
        if NAME.fullmatch(str(agent)) and RUN_ID.fullmatch(str(rid)):
            homes = self.dir / HOMES / agent
            if homes.is_dir() and not homes.is_symlink():
                fd = os.open(homes, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                try:
                    drop(fd, rid)
                finally:
                    os.close(fd)


    def forget_before(self, rid: str) -> None:
        """AGS-05: the run's copy where an agent kept it before the service did (AGS-07's place,
        ${XDG_STATE_HOME:-~/.local/state}/claude-sandbox/<agent>-home/<RUN_ID>), never moved here (the
        run not resumed since), gone too, whichever agent's; no link followed."""
        if not RUN_ID.fullmatch(rid):
            return
        base = Path(os.environ.get("XDG_STATE_HOME") or Path(self.home) / ".local/state") / "claude-sandbox"
        try:
            names = os.listdir(base)
        except OSError:
            return
        for name in names:
            if not (name.endswith("-home") and NAME.fullmatch(name[:-len("-home")])):
                continue
            try:
                fd = os.open(base / name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            except OSError:
                continue
            try:
                drop(fd, rid)
            finally:
                os.close(fd)


def _read_login(folder: int, name: str) -> dict:
    """The login file `name` in `folder`: its JSON object ({} where there is none); refused where it
    is a link, not a regular file or not the user's own."""
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    except FileNotFoundError:
        return {}
    except OSError as e:
        raise Error("refused", f"agent_login_put: {name}: {e.strerror}") from None
    with os.fdopen(fd, "rb") as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.geteuid():
            raise Error("refused", f"agent_login_put: {name} is no file of yours")
        try:
            data = json.loads(f.read().decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise Error("conflict", f"agent_login_put: {name} holds no JSON object: left as it is") from None
    if not isinstance(data, dict):
        raise Error("conflict", f"agent_login_put: {name} holds no JSON object: left as it is")
    return data


def _replace(folder: int, name: str, data: bytes) -> None:
    """`name` in `folder` replaced by a file holding `data` (mode 0600), in one step."""
    tmp = f".{name}.{secrets.token_hex(6)}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, name, src_dir_fd=folder, dst_dir_fd=folder)
    except BaseException:
        try:
            os.unlink(tmp, dir_fd=folder)
        except OSError:
            pass
        raise


def _is_dir(fd: int, name: str) -> bool:
    try:
        return stat.S_ISDIR(os.lstat(name, dir_fd=fd).st_mode)
    except FileNotFoundError:
        return False


if __name__ == "__main__":
    sys.exit(Agent().main())
