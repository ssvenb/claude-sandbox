"""Layer 3, the delegation service's typed wrappers on the service interface's client half (SVC-48):
a function per op of its daemon (drivers/orchestrator/main.py, ORC-215), each taking the op's args
and returning its result, or raising the service's Error (.kind, .message). The standard library alone.

    service = Delegation(token)          token: a run's plugin's (plugin:<name>@<run>); None: the driver
    service.open_run(run, pid, env, starter)   the run opened (SVC-34); `starter`: the environment the
                                         sessions it starts run with (ORC-67), `env` by default
    service.delegation_serve(run=, max_sessions=, roles=)
                                         the run's socket (SOCKET) in a directory of the run's own:
                                         {"dir": …}, which the run mounts read-only at /run/delegation
    service.delegation_serve(close=True) the run's socket closed (ORC-62)
    service.close_run(run); service.forget_run(run)

    unsafe(env)                          why the service's directory is no place to connect to (ORC-87):
                                         a link, not the user's own or open to others; None where it is fine

The service is at $HOME/.local/state/claude-sandbox/delegation/daemon.sock, whatever the environment
says otherwise (ORC-59); its unit is the orchestrator driver's (ORC-76).
"""
from __future__ import annotations

import os
import stat

from services.interface import wire
from services.interface.client import WAIT, Client, Error, Unreachable, own_token, sign  # noqa: F401  (sign: a caller's token)

SERVICE = "delegation"  # its name, and its directory's (SVC-10, ORC-59)
SOCKET = "sessions.sock"  # a run's socket, in the run's directory, which its container has at /run/delegation
UNIT = "claude-sandbox-orchestrator.service"  # its systemd user unit (ORC-76)


def directory(env=None):
    """The service's directory (ORC-59): HOME's, whatever else the environment names."""
    return wire.directory(SERVICE, env)


def unsafe(env=None) -> str | None:
    """ORC-87: why the service's directory may not be connected to (its socket would get the run's
    environment): a link, no directory, not the user's own, open to its group or others. None where
    it is safe, or not there (nothing listens there)."""
    folder = directory(env)
    try:
        st = os.lstat(folder)
    except FileNotFoundError:
        return None
    except OSError as e:
        return f"the delegation service's directory {folder} cannot be looked at ({e.strerror})"
    if stat.S_ISLNK(st.st_mode):
        return f"the delegation service's directory {folder} is a link: remove it (rm {folder})"
    if not stat.S_ISDIR(st.st_mode):
        return f"the delegation service's directory {folder} is not a directory: remove it"
    if st.st_uid != os.getuid():
        return f"the delegation service's directory {folder} is not yours (owner uid {st.st_uid}): have it removed (sudo rm -r {folder})"
    if st.st_mode & 0o077:
        return (f"the delegation service's directory {folder} is open to other users "
                f"(mode {stat.S_IMODE(st.st_mode):04o}): remove it (rm -r {folder})")
    return None


class Delegation:
    """The delegation service, as caller `token` (None: the driver), in `env`'s HOME; `wait`: how long
    it has to answer at its socket (SVC-08)."""

    def __init__(self, token: str | None = None, env=None, wait: float = WAIT):
        self.client = Client(SERVICE, token, env, wait=wait)

    # --- the driver's --------------------------------------------------------------------------

    def open_run(self, run: str, pid: int, env: dict, starter: dict | None = None) -> dict:
        """Opens the run (SVC-34): {"dir": its directory}."""
        return self.client.call("open_run", run=run, pid=pid, env=env, starter=starter)

    def close_run(self, run: str) -> None:
        self.client.call("close_run", run=run)

    def forget_run(self, run: str) -> None:
        self.client.call("forget_run", run=run)

    # --- the driver's and a run's plugin's (ORC-61, ORC-62, ORC-215) -----------------------------

    def delegation_serve(self, run: str | None = None, max_sessions: int | None = None, roles: list | None = None,
                         close: bool | None = None) -> dict:
        """The run's socket made (anew), with these limits: {"dir": its directory}; with `close`, closed: {}."""
        return self.client.call("delegation_serve", run=run, max_sessions=max_sessions, roles=roles, close=close)
