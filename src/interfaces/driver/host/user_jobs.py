"""The jobs by which the user's executor reads the user's own files for the services, which open none of them (USR-01, USR-04;
jobs.py). Core code alone: they load no plugin's or agent's, and are handed no token. ARCHITECTURE.md says what goes over them.

    user-files            a worker, as long as its service: files watched, each change told with the file's version (USR-05, USR-09), a file looked at
                          (POLL-48), an entry of the authentication file as it is now with what its files hold (UPX-29, USR-11)
    user-tree PATH NAME…  what is at PATH as `cp -a` sees it, less the names given (of what is in it itself, not deeper), as a tar whose names
                          are relative to it: "." the directory (or the file, or the link) itself (AGS-03)
    user-login PATH       an agent's login file: the exclusive lock (flock) on its directory taken, waiting for whoever has it, then what it holds;
                          then each write it is told of, under that lock, which goes with the job (AGS-08, AGS-13)

What a file holds is said on this job's output alone, never in a message. The path of the last two is the agent's own to say (AGS-03, AGS-13), so none
may lead into the settings directory, what the sandbox itself has there, or to the services' keys and state."""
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

from . import auth, config, scopes, versions

MISSING = 4  # user-tree's exit status where there is nothing at PATH (its service's NOTHING_THERE)
LOOK = 0.4  # seconds between two looks at the files watched (USR-05: a change is told within 2 s)
FILE_MAX = 1 << 20  # bytes of one file of an authentication
LOGIN_MAX = 16 << 20  # and of a login file
OWN = ("auth.json", "auth-files", "settings.json", "roles.json", "groups", "projects", "environment")  # the sandbox's, in the settings directory
PIPE = 1 << 20  # bytes the pipe a tar goes through holds, where the kernel lets it


def _say(value) -> None:
    data = json.dumps(value).encode() + b"\n"
    while data:
        data = data[os.write(1, data):]


# --- user-files --------------------------------------------------------------------------------------------------

def entry(name: str, settings_dir: str | None = None, files: dict | None = None) -> dict:
    """The entry `name` of the authentication file as it is now, what the files in its place hold (AUTH-03), and the host file of its type where it
    needs that one (USR-11), all in base64. `settings_dir`, `files` ({variable: path}): where a run has them, in place of this process's own."""
    env = {**os.environ, **({"SANDBOX_SETTINGS_DIR": settings_dir} if settings_dir else {}), **(files or {})}
    found = auth.load(env).get(name)
    if found is None:
        raise Die(f"No authentication '{name}' in {auth.auth_file(env)}.")
    held = {field: base64.b64encode(data).decode() for field, data in auth.files_of(env, name, FILE_MAX).items()}
    host = {}
    for declared in config.host_files_of([found.get("type")] if "credential" not in held else []):
        path = config.host_file(env, declared)
        with contextlib.suppress(OSError):
            data = auth.read_file(path, FILE_MAX)
            if data is not None:
                host[declared["env"]] = base64.b64encode(data).decode()
    return {"entry": found, "files": held, "host_files": host}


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
                if "watch" in asked:
                    _watch(watched, asked["watch"], asked.get("seen"))
                elif "look" in asked:
                    _say({"look": asked["look"], "version": versions.version(asked["look"])})
                elif "get" in asked:
                    try:
                        _say({"get": asked["get"], **entry(asked["get"], asked.get("settings_dir"), asked.get("host_files"))})
                    except (Die, OSError) as e:
                        _say({"get": asked["get"], "error": str(e)})
        if time.monotonic() >= until:
            until = time.monotonic() + LOOK
            for path in list(watched):
                _told(watched, path)


def _watch(watched: dict, paths: list, seen: dict | None) -> None:
    """These files watched too: each as it is now, or, with `seen`, as it was when its service had it read, a difference told at once (USR-09)."""
    for path in paths:
        if seen is None:
            watched[path] = versions.version(path)
        elif path in seen:
            watched[path] = seen[path]
            _told(watched, path)
        else:
            watched[path] = versions.version(path)
            _say({"changed": path, "version": watched[path]})


def _told(watched: dict, path: str) -> None:
    if not versions.same(watched[path], path):
        watched[path] = versions.version(path)
        _say({"changed": path, "version": watched[path]})


# --- user-tree ---------------------------------------------------------------------------------------------------

def _own_places() -> list[Path]:
    """What of the sandbox's own no request is answered with: each file and folder that is its own in the settings directory (whatever else lies
    there is not), and the services' state."""
    settings = scopes.settings_dir(dict(os.environ))
    return [Path(os.path.realpath(p)) for p in (state_place(), *(settings / name for name in OWN))]


def _not_the_sandboxs(path: str) -> str:
    """`path`, absolute; Die where it leads into a place of the sandbox's own, or is the settings directory itself."""
    if not os.path.isabs(path):
        raise Die(f"{path} is not an absolute path")
    real = Path(os.path.realpath(path))
    if real == Path(os.path.realpath(scopes.settings_dir(dict(os.environ)))) or any(real.is_relative_to(own) for own in _own_places()):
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
    try:
        folder = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    except FileNotFoundError:  # no file, and nothing to lock
        _say({"file": None, "version": None, "fixed": f"there is no {directory}"})
        return 0
    fcntl.flock(folder, fcntl.LOCK_EX)
    version = versions.version(path)  # before it is read (USR-09)
    data, fixed = _read(folder, name)
    _say({"file": None if data is None else data.decode("utf-8", "replace"), "version": version, **({"fixed": fixed} if fixed else {})})
    for line in sys.stdin:
        try:
            _write(folder, name, **json.loads(line)["write"])
            _say({"ok": True, "version": versions.version(path)})
        except (Die, OSError) as e:
            _say({"error": f"{name}: {e.strerror}" if isinstance(e, OSError) else str(e)})
    return 0
