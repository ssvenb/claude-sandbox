"""The host services' environment file (INST-88..INST-95): ~/.config/claude-sandbox/environment,
which install.sh writes (one NAME=VALUE line each, the value as it is), and which the web UI server,
the orchestrator driver, the user's job executor and every service daemon each read themselves, as the
user, at start.

    environment.load()               this process's environment from the file: PATH and the
                                     sandbox's settings over those it inherited (INST-90); Refused
                                     where the file is missing or unsafe (INST-91, INST-94)
    environment.start("orchestrator")  the same for a service's start: a refusal ends the process,
                                     the file named
    python -I environment.py NAME CMD...
                                     the same for service NAME, then this process becomes
                                     `python CMD...`: how the driver interface starts the session
                                     daemon and the polling service (layer 3), which may not use
                                     this module, so that each reads the file itself

The standard library alone: it runs as a script of its own, too.
"""
from __future__ import annotations

import errno
import os
import stat
import sys
from pathlib import Path

if __name__ == "__main__":  # run as a script: src, for common.host
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from common.host import get_logger, say  # noqa: E402
from interfaces.service.host.client import ADDRESSES  # noqa: E402

FILE = ".config/claude-sandbox/environment"
NAMES = ("PATH", "SANDBOX_SETTINGS_DIR", ADDRESSES, "CLAUDE_SANDBOX_LOG")
# What the file lacks of these is unset; PATH, which install.sh always writes, is kept.
UNSET = NAMES[1:]


class Refused(Exception):
    """The file is missing, or not one to take PATH from."""


def path() -> Path:
    return Path.home() / FILE


def read(file: Path | None = None) -> dict[str, str]:
    """The file's NAMES, as it gives them. Refused where it is missing (INST-91), a link, not the
    user's own, or writable by its group or others (INST-94): whoever can write it picks PATH."""
    file = file or path()
    try:
        fd = os.open(file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except FileNotFoundError:
        raise Refused(f"{file} is missing: run ./install.sh to write it") from None
    except OSError as e:
        if e.errno == errno.ELOOP:
            raise Refused(f"{file} is a symbolic link: remove it and run ./install.sh") from None
        raise Refused(f"{file}: {e.strerror}") from None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise Refused(f"{file} is not a regular file: remove it and run ./install.sh")
        if st.st_uid != os.geteuid():
            raise Refused(f"{file} is not yours (owner uid {st.st_uid}): remove it and run ./install.sh")
        if st.st_mode & 0o022:
            raise Refused(f"{file} is writable by others (mode {stat.S_IMODE(st.st_mode):04o}): run ./install.sh")
        with os.fdopen(os.dup(fd), "rb") as f:
            data = f.read().decode("utf-8", "surrogateescape")
    finally:
        os.close(fd)
    values = {}
    for line in data.split("\n"):
        name, eq, value = line.partition("=")
        if eq and name in NAMES:
            values[name] = value
    return values


def load(environ=None, file: Path | None = None) -> dict[str, str]:
    """Takes the file's NAMES into `environ` (this process's), over what it inherited, and unsets
    each setting the file lacks (INST-90). What it took."""
    environ = os.environ if environ is None else environ
    values = read(file)
    for name in UNSET:
        if name not in values:
            environ.pop(name, None)
    environ.update(values)
    return values


def start(service: str, log=None) -> None:
    """load() at a service's start; a refusal ends it, logged as one error line naming why (LOG-17)
    with the service's diagnostics logger `log`."""
    try:
        load()
    except Refused as e:
        if log is not None:
            log.error(f"cannot start: {e}")
        else:
            get_logger("environment").error(f"{service} cannot start: {e}")
        sys.exit(1)


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        say("usage: environment.py NAME SCRIPT [ARG]...", file=sys.stderr)
        return 2
    start(argv[0])
    os.execv(sys.executable, [sys.executable, *argv[1:]])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
