"""Layer 3, the delegation service, host side: what a host stage's hook gives its run's agent the
delegation contract (contract.py beside this file) with. What serves it is one daemon of this user's
(the delegation service, the orchestrator driver's systemd user unit: ORC-58, ORC-76), never started
by a run. The driver opened the run on it (open_run, where it answers); this asks it, as the plugin
of the run (plugin:<name>@<run>, ORC-215), for a socket of the run's own (`delegation_serve`), and
mounts the directory holding it read-only into the container at /run/delegation. The socket is the
run's capability: only its container has it, and the service checks everything it is asked.

    delegation_serve(helpers, max_sessions=3, roles=("coder",), how_to_start="...")

`roles`: those its agent may start ([]: any but its own); `how_to_start`: what the run's refusal says
to start the service, where it does not answer (ORC-63). The sessions its agent starts run with the
run's starter's environment, which the driver handed the service with open_run (ORC-67). The socket
is closed once the run is over (an exit hook, ORC-62), or by the service once the run is (SVC-35).
"""
from __future__ import annotations

from services.delegation.host import client, contract

STATE = "delegation"  # the run whose socket is open, in the run's spec's state
START = "start the delegation service's systemd user unit, which ./install.sh registers"  # its caller names the unit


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
    why = client.unsafe(env)
    if why:
        helpers.die(f"delegation: {why}")
    start = how_to_start or START
    try:
        service = client.Delegation(client.sign(helpers.identity(), env), env)
        directory = service.delegation_serve(max_sessions=most, roles=roles)["dir"]
    except client.Error as e:
        if e.kind == "refused" and "is not open on the" in e.message:  # the service came up after the run opened
            helpers.die(f"delegation: the delegation service did not answer when the run started: {start}")
        if isinstance(e, client.Unreachable):  # it does not answer (SVC-08)
            helpers.die(f"delegation: the delegation service does not answer at {client.directory(env) / 'daemon.sock'}: {start}")
        helpers.die(f"delegation: {e.message}")
    helpers.spec.state[STATE] = helpers.identity()

    def close():
        # The run is over: its socket goes (ORC-62). The sessions it started run on.
        try:
            service.delegation_serve(close=True)
        except client.Error:
            pass
    helpers.on_exit(close)
    # Read-only: connecting to a socket needs no write.
    helpers.pass_mount(directory, contract.CONTAINER_DIR, "ro")
