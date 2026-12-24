"""What starts a session's holder and a run's job executor outside the sandbox service's own unit: a systemd
scope of its own of the user's systemd, where that answers, so that a stop or restart of the unit ends no session
and no run (SVC-38).

    words(env)     systemd-run's words, before the command; [] where there is none (a container, CI)
    bus(env)       what systemd-run needs in the command's environment to reach the user's systemd
"""
from __future__ import annotations

import os
import shutil
import subprocess
import threading

BUS = ("XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS")

_found: dict = {}
_lock = threading.Lock()


def bus(environ=None) -> dict:
    """The environment's XDG_RUNTIME_DIR and DBUS_SESSION_BUS_ADDRESS, the runtime directory /run/user/<uid> where
    the environment names none (a daemon started without a login's variables) and that is there."""
    environ = os.environ if environ is None else environ
    found = {name: environ[name] for name in BUS if environ.get(name)}
    if "XDG_RUNTIME_DIR" not in found and os.path.isdir(f"/run/user/{os.getuid()}"):
        found["XDG_RUNTIME_DIR"] = f"/run/user/{os.getuid()}"
    return found


def words(environ=None) -> list[str]:
    """Whether the user's systemd answers is asked once."""
    environ = os.environ if environ is None else environ
    with _lock:
        if "words" not in _found:
            _found["words"] = []
            program = shutil.which("systemd-run", path=environ.get("PATH"))
            starts = [program, "--user", "--scope", "--quiet", "--collect", "--"]
            try:
                if program and subprocess.run([*starts, "true"], env={**environ, **bus(environ)}, stdin=subprocess.DEVNULL,
                                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15).returncode == 0:
                    _found["words"] = starts
            except (OSError, subprocess.TimeoutExpired):
                pass
        return list(_found["words"])
