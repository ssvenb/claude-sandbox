"""orchestrator's host side: this run's socket, which the delegation service's delegation_serve asks
the user's orchestrator service for (it runs on its own: claude-sandbox-orchestrator.service),
read-only at /run/delegation in the container (ORC-56). The limits are the role's for the run's
project group."""
import json
import re

# What serves it is the orchestrator driver's unit (drivers/orchestrator/driver.json): how to start
# it, where it does not answer (ORC-63).
HOW_TO_START = ("start it: install.sh registers it as the systemd user service claude-sandbox-orchestrator; "
                "without a systemd user session, sudo ./install-host.sh --user NAME --checkout DIR as a system service")


def register(api):
    api.on_start(start)


def start(run):
    if run.env.get("PROJECT_CONFIG_FILE"):
        # A project's run as a role that orchestrates its group: the group's run is the orchestrator (ORC-157).
        group, role = run.env.get("SANDBOX_GROUP", ""), run.env.get("SANDBOX_ROLE", "")
        run.die(f"the role {role} has the orchestrator plugin enabled for the project group {group}: "
                f"start the group's run instead (run.sh --group {group} --role {role}).")
    most = scalar(run.config(".maxSessions", 3)) or "3"
    if not re.fullmatch(r"[0-9]+", most) or int(most) < 1:
        run.die(f"maxSessions is a number from 1 on (got: {most}).")
    roles = run.config(".roles", [])
    if not isinstance(roles, list):
        run.die("roles is a list of role names.")
    roles = ",".join(r for r in roles if isinstance(r, str))
    run.delegation_serve(max_sessions=most, roles=roles, how_to_start=HOW_TO_START)
    print(f"🎼 orchestrator: up to {most} sessions at once in the project group {run.env.get('SANDBOX_GROUP', '')}, "
          f"as {roles or 'any role but its own'}", flush=True)


def scalar(value) -> str:
    """A setting as plugin_config gives it: a string as it is, anything else as JSON."""
    return value if isinstance(value, str) else json.dumps(value)
