"""orchestrator's host side: has the user's delegation service (it runs on its own, in the services' stack)
take the requests of this run's container (ORC-56, ORC-61). The limits are the role's for the run's
project group. Only of a run whose role orchestrates its group (the core's ORCHESTRATES=1, ORC-222)
(ORC-223)."""
import json
import re

from common.host import say


def register(api):
    api.on_start(start)


def start(run):
    if run.env.get("ORCHESTRATES") != "1":
        # The role does not orchestrate the run's group (ORC-222): no tools, nothing asked, nothing refused (ORC-223).
        return
    most = scalar(run.config(".maxSessions", 3)) or "3"
    if not re.fullmatch(r"[0-9]+", most) or int(most) < 1:
        run.die(f"maxSessions is a number from 1 on (got: {most}).")
    roles = run.config(".roles", [])
    if not isinstance(roles, list):
        run.die("roles is a list of role names.")
    roles = ",".join(r for r in roles if isinstance(r, str))
    run.delegation_serve(max_sessions=most, roles=roles)
    say(f"🎼 orchestrator: up to {most} sessions at once in the project group {run.env.get('SANDBOX_GROUP', '')}, "
          f"as {roles or 'any role but its own'}")


def scalar(value) -> str:
    """A setting as plugin_config gives it: a string as it is, anything else as JSON."""
    return value if isinstance(value, str) else json.dumps(value)
