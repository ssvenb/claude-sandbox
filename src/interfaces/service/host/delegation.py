"""Layer 4, the delegation service's typed wrappers on the service interface's client half (SVC-48: Delegation,
a function per op of its daemon), and what a host stage's hook gives its run's agent the delegation
contract (the service's contract.py) with. What serves it is one daemon of this user's (its own systemd
user unit, ORC-58), never started by a run. The driver interface opened the run on it (open_run, where it
answers); this asks it, as the plugin of the run (plugin:<name>@<run>, ORC-216), for a socket of the
run's own (`delegation_serve`), and mounts the directory holding it read-only into the container at
/run/delegation. The socket is the run's capability: only its container has it, and everything asked on
it is checked.

    delegation_serve(helpers, max_sessions=3, roles=("coder",), how_to_start="...")

`roles`: those its agent may start ([]: any but its own); `how_to_start`: what the run's refusal says
to start the service, where it does not answer (ORC-63). The sessions its agent starts run with the
run's starter's environment, which the driver handed the service with open_run (ORC-67). The socket
is closed once the run is over (an exit hook, ORC-62), or by the service once the run is (SVC-35).
"""
from __future__ import annotations

import json
import os
import stat

from services.delegation.host import contract
from services.delegation.host.contract import BRANCH, CONTAINER_DIR, OPS, SOCKET, Refused, check  # noqa: F401  the contract's names
from services.interface import wire

from .client import WAIT, Client, Error, Stream, Unreachable, sign

SERVICE = "delegation"  # its name, and its directory's (SVC-10, ORC-59)
PART = 100_000  # characters of an answer sent at once: a request's line is at most 1 MiB (SVC-22), escapes included
STATE = "delegation"  # the run whose socket is open, in the run's spec's state
START = "start the delegation service's systemd user unit, which ./install.sh registers"  # its caller names the unit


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

    # --- the orchestrator driver's (ORC-295, ORC-302) ------------------------------------------------

    def requests(self) -> Stream:
        """What the orchestrator runs' containers ask, as the one driver that answers it: a stream, {"ok":
        {"runs": [the runs whose socket is open]}} first, then {"event"}: {"open": run}, {"close": id},
        {"request": {id, run, op, args}}, {"gone": id}. Error, conflict where another driver is connected (ORC-299)."""
        return self.client.stream("requests")

    def answer(self, request: str, answer: dict) -> None:
        """A request answered: {"ok": value} or {"error": {kind, message}}. Error, not_found where nobody waits any more."""
        text = json.dumps(answer, ensure_ascii=False)
        for at in range(0, len(text), PART):
            self.client.call("answer", request=request, part=text[at:at + PART], last=at + PART >= len(text))

    # --- the driver's and a run's plugin's (ORC-61, ORC-62, ORC-216) -----------------------------

    def delegation_serve(self, run: str | None = None, max_sessions: int | None = None, roles: list | None = None,
                         close: bool | None = None) -> dict:
        """The run's socket made (anew), with these limits: {"dir": its directory}; with `close`, closed: {}."""
        return self.client.call("delegation_serve", run=run, max_sessions=max_sessions, roles=roles, close=close)


def delegation_serve(helpers, max_sessions=None, roles=None, how_to_start=None) -> None:
    """Opens the run's socket, with the caller's limits, and mounts it."""
    env = helpers.env
    if not env.get("SANDBOX_GROUP"):
        helpers.die("the run has no project group to delegate in.")
    if helpers.spec.state.get(STATE):
        helpers.die("the run's delegation socket is open already.")
    if isinstance(roles, str):
        roles = roles.split(",")
    try:
        most = 3 if max_sessions is None else int(max_sessions)
    except (TypeError, ValueError):
        most = 0
    if most < 1:
        helpers.die(f"delegation: max_sessions: a number from 1 on, not {max_sessions!r}")
    roles = [r for r in roles or [] if r]
    for r in roles:
        if not isinstance(r, str) or not contract.NAME.fullmatch(r):
            helpers.die(f"delegation: roles: a list of role names, not {r!r}")
    # Its socket would get the run's environment: none is connected to in an unsafe directory (ORC-87).
    why = unsafe(env)
    if why:
        helpers.die(f"delegation: {why}")
    start = how_to_start or START
    try:
        service = Delegation(sign(helpers.identity(), env), env)
        directory = service.delegation_serve(max_sessions=most, roles=roles)["dir"]
    except Error as e:
        if e.kind == "refused" and "is not open on the" in e.message:  # the service came up after the run opened
            helpers.die(f"delegation: the delegation service did not answer when the run started: {start}")
        if isinstance(e, Unreachable):  # it does not answer (SVC-08)
            helpers.die(f"delegation: the delegation service does not answer at {directory(env) / 'daemon.sock'}: {start}")
        helpers.die(f"delegation: {e.message}")
    helpers.spec.state[STATE] = helpers.identity()

    def close():
        # The run is over: its socket goes (ORC-62). The sessions it started run on.
        try:
            service.delegation_serve(close=True)
        except Error:
            pass
    helpers.on_exit(close)
    # Read-only: connecting to a socket needs no write.
    helpers.pass_mount(directory, contract.CONTAINER_DIR, "ro")
