"""The delegation contract, for a driver that serves it (drivers/orchestrator, the delegation
service): what an orchestrator's agent may ask of the sessions of its project group, as the
delegation service defines it (its host side's contract.py: the tools and their arguments), and what
of the configuration a server needs to check them: the group's projects, the roles there are. The
sessions themselves a driver asks the driver interface's `sessions` for.

    check(op, args)         a tool's arguments, checked for their shape; Refused otherwise
    server, wire            the service interface's server half and wire, which the service is built on
    projects(env, group)    the projects of a project group, by name
    roles(env)              every role: {name: {label, description}}
    orchestrates(role)      the project groups a role has the orchestrator plugin enabled for
    orchestrators(env, group)   the roles that have it enabled for `group`: none it may start (ORC-65)
    integration_branch(env, group, run_id, run_date, agent)
                            an orchestrator run's integration branch on its group's projects (ORC-180)

    service = RunDelegation(env, run)   a run on the delegation service, where it answers:
    service.open()          open_run (SVC-34), with the environment its sessions run with (its starter's,
                            ORC-67); nothing where the service does not answer, or where its directory
                            is unsafe (ORC-87): a run that delegates is refused then by its plugin (ORC-63)
    service.close()         close_run (SVC-35): the run's socket closed with it

What a session the service starts runs with is the environment the run's open handed it: the run's
starter's, as the driver interface had it before it added anything of the run.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from services.delegation.host.client import SOCKET, Delegation, directory, unsafe  # noqa: F401
from services.delegation.host.contract import (  # noqa: F401  the contract, as a driver speaks it
    CONTAINER_DIR, OPS, TEXT, VERSION, Refused, check, declared)
from services.interface import server, wire  # noqa: F401  the server half a driver that serves it is built on
from services.interface.wire import Error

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


class RunDelegation:
    """The run on the delegation service (ORC-61, ORC-216), where the service answers: an optional
    service, whose unit is the orchestrator driver's (ORC-76). The driver opens every run on it, so
    that a run's plugin may ask it for the run's socket (delegation_serve)."""

    def __init__(self, env: dict, run: str):
        self.env, self.run = env, run
        self.opened = None

    def starter(self) -> dict | None:
        """The run's starter's environment (SANDBOX_STARTER_ENV, a file): what its sessions run with;
        None where it cannot be had, never the run's own (ORC-67)."""
        file = self.env.get("SANDBOX_STARTER_ENV") or ""
        try:
            found = json.loads(Path(file).read_text()) if file else None
        except (OSError, ValueError):
            found = None
        if isinstance(found, dict) and found and all(isinstance(k, str) and isinstance(v, str) for k, v in found.items()):
            return found
        return None

    def open(self) -> dict | None:
        """open_run, once, where the service's socket is there in a safe directory (ORC-87: none is
        connected to in an unsafe one) and it answers at once; None otherwise."""
        if self.opened is None:
            if unsafe(self.env) is not None or not (directory(self.env) / "daemon.sock").is_socket():
                return None
            try:
                self.opened = Delegation(None, self.env, wait=1.0).open_run(self.run, os.getpid(), dict(self.env),
                                                                            self.starter())
            except Error:
                return None
        return self.opened

    def close(self) -> None:
        """close_run: the run's socket gone; where the service cannot be reached, it notices the run's
        process ending itself (SVC-34)."""
        if self.opened is None:
            return
        try:
            Delegation(None, self.env, wait=1.0).close_run(self.run)
        except Error:
            pass
        self.opened = None
