"""The environment file (INST-88..INST-95): ~/.config/claude-sandbox/environment, one NAME=VALUE line each, the value as it is. install.sh hands it to root's
program, from which the stack's executor, the sweep and the drivers each have it in their container; each reads it itself at its start.

    environment.load()               this process's environment from the file, over what it inherited (INST-90): Refused
                                     where the file is missing or unsafe (INST-91, INST-94)
    environment.start(log)           the same for a program's start: a refusal ends the process,
                                     the file named
    environment.host_name()          the host's name, as the file has it (USR-10)
    environment.certificates()       the directory with the certificates that install.sh handed over (STK-37), there where there are any
    environment.ready(connected)     what such a program's container is known to be ready by (STK-06); environment.keep_ready(services, also)   kept so, in a thread of its own, by
                                     whether each of these services answers, and what else the program waits for
"""
from __future__ import annotations

import contextlib
import errno
import os
import socket
import stat
import sys
import threading
import time
from pathlib import Path

from interfaces.service.host.client import ADDRESSES, Client, Error

FILE = ".config/claude-sandbox/environment"
ELSEWHERE = Path("/run/stack/environment")  # where the stack's executor has it
CERTIFICATES = "CLAUDE_SANDBOX_CERTIFICATES"  # names the directory where that one has the host's certificates (STK-37), else beside it
READY = Path("/tmp/claude-sandbox-ready")  # as src/broker/compose.yml looks for it
LOOK, SOON = 10.0, 1.0  # seconds between two looks at whether the services answer: while they do, and while one does not
ANSWERS = 5.0  # seconds one has to
# What stays as the container has it, whatever the file says: where programs, the services and the certificate authorities are.
OWN = ("PATH", "HOME", ADDRESSES, "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", CERTIFICATES)
UNSET = ("CLAUDE_SANDBOX_LOG",)  # what the file lacks of these is unset


class Refused(Exception):
    """The file is missing, or not one to take an environment from."""


def path() -> Path:
    return ELSEWHERE if ELSEWHERE.exists() else Path.home() / FILE


def read(file: Path | None = None) -> dict[str, str]:
    """The file's variables but OWN, as it gives them. Refused where it is missing (INST-91), a link, not the
    user's own, or writable by its group or others (INST-94): whoever can write it chooses what its readers go by."""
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
        if eq and name and name not in OWN:
            values[name] = value
    return values


def load(environ=None, file: Path | None = None) -> dict[str, str]:
    """Takes the file's variables into `environ` (this process's), over what it inherited, and unsets
    each setting the file lacks (INST-90). What it took."""
    environ = os.environ if environ is None else environ
    values = read(file)
    for name in UNSET:
        if name not in values:
            environ.pop(name, None)
    environ.update(values)
    return values


def host_name() -> str:
    """USR-10: the host's name as the file has it, which a container's own is not; this machine's where there is no sound file."""
    try:
        return read().get("SANDBOX_HOST_NAME") or socket.gethostname()
    except Refused:
        return socket.gethostname()


def certificates() -> Path:
    return Path(os.environ.get(CERTIFICATES) or ELSEWHERE.with_name("certificates"))


def ready(connected: bool) -> bool:
    """STK-06: whether this program of a container of the stack is connected to each service it uses, said to the container's health check."""
    with contextlib.suppress(OSError):  # a test's, beside another's
        READY.touch() if connected else READY.unlink(missing_ok=True)
    return connected


def answer(services) -> bool:
    try:
        for name in services:
            Client(name, wait=0, timeout=ANSWERS).call("ping")
        return True
    except Error:
        return False


def keep_ready(services, also=lambda: True) -> None:
    def look():
        while True:
            time.sleep(LOOK if ready(also() and answer(services)) else SOON)
    threading.Thread(target=look, daemon=True, name="ready").start()


def start(log) -> None:
    """load() at a program's start; a refusal ends it, logged as one error line naming why (LOG-17)
    with its diagnostics logger `log`."""
    try:
        load()
    except Refused as e:
        log.error(f"cannot start: {e}")
        sys.exit(1)
