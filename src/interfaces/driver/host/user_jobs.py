"""The jobs by which the user's executor reads the user's own files for the services, which open none of them (USR-01, USR-04;
jobs.py). Core code alone: they load no plugin's or agent's, and are handed no token.

    user-files            a worker, as long as its service: {"watch": [path, …]} on its input, then {"changed": path} on its output as each
                          changes (USR-05); {"get": name}: that entry of the authentication file as it is now, with what its files hold
                          (UPX-29): {"get": name, "entry": {…}, "files": {field: base64}}, or {"get": name, "error": why}
    user-tree PATH NAME…  what is at PATH as `cp -a` sees it, less the names given (of what is in it itself, not deeper), as a tar whose names
                          are relative to it: "." the directory (or the file, or the link) itself (AGS-03)
    user-login PATH       an agent's login file: the exclusive lock (flock) on its directory taken, waiting for whoever has it, then {"file": what
                          it holds, null for none}, with "fixed": why it is not to be written, where it is not; {"write": {key, value,
                          entry?}}: `value` put in it as `key` (or as `key`'s `entry`), its other keys kept, answered {"ok": true} or
                          {"error": why}. The lock goes with the job (AGS-08, AGS-13)

What a file holds is said on this job's output alone, never in a message. A path is the agent's own to say (AGS-03, AGS-13), but none of the
sandbox's own secrets is read for it: neither the authentication file with its files nor the services' keys and state."""
from __future__ import annotations

import base64
import contextlib
import fcntl
import hashlib
import json
import os
import select
import stat
import sys
import tarfile
import time
from pathlib import Path
from typing import NamedTuple

from common.host import Die, say
from interfaces.service.host.client import state_place

from . import auth

MISSING = 4  # user-tree's exit status where there is nothing at PATH (its service's NOTHING_THERE)
LOOK = 0.4  # seconds between two looks at the files watched (USR-05: a change is told within 2 s)
SETTLED = 50_000_000  # ns after a file's change in which another one may leave no trace in its times
FILE_MAX = 1 << 20  # bytes of one file of an authentication
LOGIN_MAX = 16 << 20  # and of a login file
PIPE = 1 << 20  # bytes the pipe a tar goes through holds, where the kernel lets it


def _say(value) -> None:
    data = json.dumps(value).encode() + b"\n"
    while data:
        data = data[os.write(1, data):]


# --- user-files --------------------------------------------------------------------------------------------------

class Seen(NamedTuple):
    """A file as it was looked at: what of it a change changes (None where there is none), and, where it had changed just then, a digest of
    what it held: what is written within the same tick of the clock leaves the times as they are."""
    marks: tuple | None
    held: str | None = None


def _held(path: str) -> str | None:
    try:
        with open(os.open(path, os.O_RDONLY | os.O_NONBLOCK), "rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest() if stat.S_ISREG(os.fstat(f.fileno()).st_mode) else None
    except OSError:
        return None


def look(path: str) -> Seen:
    try:
        st = os.stat(path)
    except OSError:
        return Seen(None)
    just = time.time_ns() - st.st_ctime_ns < SETTLED
    return Seen((st.st_dev, st.st_ino, st.st_size, st.st_mode, st.st_mtime_ns, st.st_ctime_ns), _held(path) if just else None)


def changed(before: Seen, now: Seen, path: str) -> bool:
    return now.marks != before.marks or before.held is not None and _held(path) != before.held


def entry(name: str) -> dict:
    """The entry `name` of the authentication file as it is now, and what the files in its place hold (AUTH-03)."""
    env = dict(os.environ)
    found = auth.load(env).get(name)
    if found is None:
        raise Die(f"No authentication '{name}' in {auth.auth_file(env)}.")
    return {"entry": found, "files": {field: base64.b64encode(data).decode() for field, data in auth.files_of(env, name, FILE_MAX).items()}}


def user_files() -> int:
    watched: dict = {}
    said, until = b"", 0.0
    _say({"ready": True})
    while True:
        if select.select([0], [], [], max(0.0, until - time.monotonic()))[0]:
            data = os.read(0, 1 << 16)
            if not data:
                return 0
            *lines, said = (said + data).split(b"\n")
            for line in lines:
                asked = json.loads(line)
                for path in asked.get("watch") or []:
                    watched.setdefault(path, look(path))
                if "get" in asked:
                    try:
                        _say({"get": asked["get"], **entry(asked["get"])})
                    except (Die, OSError) as e:
                        _say({"get": asked["get"], "error": str(e)})
        if time.monotonic() >= until:
            until = time.monotonic() + LOOK
            for path, before in watched.items():
                now = look(path)
                watched[path] = now
                if changed(before, now, path):
                    _say({"changed": path})


# --- user-tree ---------------------------------------------------------------------------------------------------

def _own_places() -> list[Path]:
    """What of the sandbox's own no request is answered with."""
    env = dict(os.environ)
    return [Path(os.path.realpath(p)) for p in (auth.auth_file(env), auth.files_dir(env), state_place(env))]


def _not_the_sandboxs(path: str) -> str:
    """`path`, absolute; Die where it leads into a place of the sandbox's own."""
    if not os.path.isabs(path):
        raise Die(f"{path} is not an absolute path")
    real = Path(os.path.realpath(path))
    if any(real.is_relative_to(own) for own in _own_places()):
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
    if not os.path.lexists(path):
        say(f"there is no {path}", file=sys.stderr)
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


def user_login(path: str) -> int:
    path = _not_the_sandboxs(path)
    directory, name = os.path.split(path)
    if not name or name in (".", ".."):
        raise Die(f"{path} names no file")
    folder = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    fcntl.flock(folder, fcntl.LOCK_EX)
    data, fixed = _read(folder, name)
    _say({"file": None if data is None else data.decode("utf-8", "replace"), **({"fixed": fixed} if fixed else {})})
    for line in sys.stdin:
        try:
            _write(folder, name, **json.loads(line)["write"])
            _say({"ok": True})
        except (Die, OSError) as e:
            _say({"error": f"{name}: {e.strerror}" if isinstance(e, OSError) else str(e)})
    return 0
