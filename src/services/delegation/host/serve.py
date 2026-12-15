"""Layer 3, the delegation service, host side: what a host stage's hook gives its run's agent the
delegation contract (contract.py beside this file) with. What serves it is one long-running service
of this user's, never started by a run: this asks it for a socket of the run's own, and mounts the
directory holding it read-only into the container at /run/delegation. The socket is the run's
capability: only its container has it, and the service checks everything it is asked.

    delegation_serve(helpers, max_sessions=3, roles=("coder",), how_to_start="...")

`roles`: those its agent may start ([]: any but its own); `how_to_start`: what the run's refusal says
to start the service, where it does not answer. The sessions its agent starts run with the run's
starter's environment: the snapshot the driver interface took before it added anything of the run
(SANDBOX_STARTER_ENV, a file). The socket is closed once the run is over (an exit hook), or by the
service once the run's process is gone.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from services.delegation.host import contract

STATE = "delegation"  # the run whose socket is open, in the run's spec's state


def delegation_serve(helpers, max_sessions=None, roles=None, how_to_start=None) -> None:
    """Opens the run's socket, with the caller's limits, and mounts it."""
    env = helpers.env
    if not env.get("SANDBOX_GROUP"):
        helpers.die("the run has no project group to delegate in.")
    if helpers.spec.state.get(STATE):
        helpers.die("the run's delegation socket is open already.")
    starter = env.get("SANDBOX_STARTER_ENV") or ""
    if not (starter and os.access(starter, os.R_OK)):
        helpers.die("the run's starter environment is not there (SANDBOX_STARTER_ENV).")
    if isinstance(roles, str):
        roles = roles.split(",")
    try:
        try:
            most = 3 if max_sessions is None else int(max_sessions)
        except (TypeError, ValueError):
            raise contract.Refused(f"max_sessions: a number from 1 on, not {max_sessions!r}", "invalid") from None
        try:
            started_with = json.loads(Path(starter).read_text())
        except (OSError, ValueError) as e:
            raise contract.Refused(f"the starter's environment ({starter}) cannot be read: {e}", "invalid") from None
        args = contract.opening({"run_id": env.get("RUN_ID"), "group": env["SANDBOX_GROUP"], "role": env.get("SANDBOX_ROLE") or "",
                                 "owner_pid": os.getpid(), "max_sessions": most, "roles": [r for r in roles or [] if r],
                                 "env": started_with, "run_date": env.get("RUN_CREATED") or env.get("RUN_DATE") or "",
                                 "agent": env.get("AGENT") or ""})
        directory = contract.ask_service("open", args, env=env, start=how_to_start or None)["dir"]
    except contract.Refused as e:
        helpers.die(f"delegation: {e}")
    run_id = args["run_id"]
    helpers.spec.state[STATE] = run_id

    def close():
        # The run is over: its socket goes. The sessions it started run on.
        try:
            contract.ask_service("close", {"run_id": run_id}, env=env)
        except contract.Refused:
            pass
    helpers.on_exit(close)
    # Read-only: connecting to a socket needs no write.
    helpers.pass_mount(directory, "/run/delegation", "ro")
