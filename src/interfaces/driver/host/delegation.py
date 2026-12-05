"""The delegation contract, for a driver that serves it (drivers/orchestrator): what an orchestrator's
agent may ask of the sessions of its project group, as the delegation service defines it (its
host side's contract.py: the socket, the requests and their answers), and what of the configuration
a server needs to check them: the group's projects, the roles there are. The sessions themselves a
driver asks the driver interface's `sessions` for.

    request(line)        a request's line, checked for its shape: (op, args); Refused otherwise
    ok(value), refusal(e)   an answer's line
    projects(env, group) the projects of a project group, by name
    roles(env)           every role: {name: {label, description}}
    starter_env(environ) the environment a session the server starts runs with: the server's, less
                         what is its own run's (its stage's variables, its settings)
"""
from __future__ import annotations

import json

from services.delegation.host.contract import (  # noqa: F401  the contract, as a driver speaks it
    CONTAINER_DIR, OPS, SOCKET, TEXT, Refused, ok, refusal, request)

from . import config, scopes
from common.host import Die

# What the core hands a run's stages, which a session the server starts must not inherit from the
# orchestrator's own run: its run, its project or group, its role, its stage's plumbing.
RUN_VARIABLES = frozenset("""
    RUN_ID RUN_DATE RESUME AGENT AGENT_DIR ENABLED_PLUGINS PROJECT_CONFIG_FILE PROJECT_CONFIG_JSON
    SANDBOX_AUTH_FILE SANDBOX_ROLE SANDBOX_GROUP HOST_CWD REPO_URL TARGET_BRANCH PLUGIN_NAME PLUGIN_DIR
    SANDBOX_STAGE_REPORT SANDBOX_STAGE_REPORT_FD SANDBOX_DELEGATION_SERVER SANDBOX_SPEC BUILD_ARGS
""".split())


def projects(env: dict, group: str) -> list[str]:
    """The projects whose file names `group` as theirs, by name. One whose file cannot be read is
    none of its."""
    found = []
    directory = config.projects_dir(env)
    for name in config.project_names(directory):
        try:
            own = json.loads((directory / f"{name}.json").read_text())
        except (OSError, ValueError, UnicodeDecodeError):
            continue
        if isinstance(own, dict) and own.get("group") == group:
            found.append(name)
    return found


def roles(env: dict) -> dict:
    """Every role, by name, with what it is called and says of itself."""
    try:
        found = scopes.load_roles(env)
    except Die:
        return {}
    return {name: {"label": str(r.get("label") or name), "description": str(r.get("description") or "")}
            for name, r in found.items()}


def starter_env(environ: dict) -> dict:
    """The server's environment, which its run's stage handed it, as a session's starter's: without
    the run's own variables and without any setting's (a run takes those from its configuration)."""
    owned = config.owned_names(config.declared(environ))
    return {k: v for k, v in environ.items() if k not in RUN_VARIABLES and k not in owned}
