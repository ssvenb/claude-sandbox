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
    orchestrates(role)      the project groups a role has the orchestrator plugin enabled for
    orchestrators(env, group)   the roles that have it enabled for `group`: none it may start (ORC-65)
    integration_branch(env, group, run_id, run_date, agent)
                            an orchestrator run's integration branch on its group's projects (ORC-180)

What a session the service starts runs with is the environment the open handed it: the run's
starter's, as the driver interface had it before it added anything of the run.
"""
from __future__ import annotations

from services.delegation.host.contract import (  # noqa: F401  the contract, as a driver speaks it
    CONTAINER_DIR, OPS, SERVICE, SOCKET, TEXT, VERSION, Refused, ask_service, ok, opening, refusal, request, root,
    service_socket)

from . import config, scopes
from common.host import Die
from interfaces.agent.host.agents import resolve_agent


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


def orchestrates(role) -> list[str]:
    """The project groups whose part of `role` switches the orchestrator plugin on (ORC-03)."""
    per_group = role.get("groupSettings") if isinstance(role, dict) else None
    if not isinstance(per_group, dict):
        return []
    def on(part):  # noqa: E306
        section = ((part.get("plugins") if isinstance(part, dict) else None) or {}).get("orchestrator")
        value = section.get("enabled") if isinstance(section, dict) else None
        return value is True or value == 1 or (isinstance(value, str) and value.lower() in config.ON)
    return [group for group, part in per_group.items() if on(part)]


def orchestrators(env: dict, group: str) -> set[str]:
    """The roles that have the orchestrator plugin enabled for `group`: an orchestrator starts none
    of them (ORC-65, ORC-73)."""
    try:
        found = scopes.load_roles(env)
    except Die:
        return set()
    return {name for name, r in found.items() if group in orchestrates(r)}


def integration_branch(env: dict, group: str, run_id: str, run_date: str, agent: str = "") -> str:
    """The orchestrator run `run_id` (created on `run_date`, yyyymmdd)'s integration branch on each
    project of `group`: the name of the run's own branch (GW-04: <prefix>/<yyyymmdd>-<RUN_ID>), its
    prefix the group's git-workspace branchPrefix, else its agent's (`agent`, the run's, else the
    group's: the manifest's branchPrefix, else its name), as the git-workspace plugin names it (ORC-180)."""
    try:
        section = (scopes.load_group(env, group).get("plugins") or {}).get("git-workspace") or {}
    except (Die, AttributeError):
        section = {}
    prefix = section.get("branchPrefix") if isinstance(section, dict) else None
    if not isinstance(prefix, str) or not prefix:
        found = resolve_agent({"AGENT": agent or config.group_agent(env, group)})
        prefix = str((found.manifest.get("git") or {}).get("branchPrefix") or found.name)
    return f"{prefix}/{run_date}-{run_id}"
