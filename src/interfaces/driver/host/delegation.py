"""The delegation contract, for a driver that serves it (drivers/orchestrator): what an orchestrator's
agent may ask of the sessions of its project group, as the delegation service defines it (its
host side's contract.py: the service's socket and the runs' sockets, the requests and their answers),
and what of the configuration a server needs to check them: the group's projects, the roles there
are. The sessions themselves a driver asks the driver interface's `sessions` for.

    request(line)           a run's request, checked for its shape: (op, args); Refused otherwise
    opening(args)           an open's arguments, checked: what the service takes
    ok(value), refusal(e)   an answer's line
    root(env), service_socket(env)   where the service listens, and keeps its runs' directories
    ask_service(op, args, env)       what the service answers (one asking whether another answers)
    projects(env, group)    the projects of a project group, by name
    roles(env)              every role: {name: {label, description}}

What a session the service starts runs with is the environment the open handed it: the run's
starter's, as the driver interface had it before it added anything of the run.
"""
from __future__ import annotations

from services.delegation.host.contract import (  # noqa: F401  the contract, as a driver speaks it
    CONTAINER_DIR, OPS, SERVICE, SOCKET, TEXT, VERSION, Refused, ask_service, ok, opening, refusal, request, root,
    service_socket)

from . import config, scopes
from common.host import Die


def projects(env: dict, group: str) -> list[str]:
    """The projects whose file names `group` as theirs, by name."""
    return [name for name in config.project_names(config.projects_dir(env)) if config.project_group(env, name) == group]


def roles(env: dict) -> dict:
    """Every role, by name, with what it is called and says of itself."""
    try:
        found = scopes.load_roles(env)
    except Die:
        return {}
    return {name: {"label": str(r.get("label") or name), "description": str(r.get("description") or "")}
            for name, r in found.items()}
