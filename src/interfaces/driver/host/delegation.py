"""The delegation contract, for the driver that does what it asks (drivers/orchestrator): the delegation
service, which hands the driver the orchestrator runs' requests (ORC-295); and what of the configuration
the driver needs to answer them: the group's projects, the roles there are. The sessions themselves a
driver asks the driver interface's `sessions` for.

    service = connect(env)  the delegation service (interfaces/service/host/delegation.py's Delegation):
      service.requests()    the requests' stream; service.answer(id, answer)   a request answered
    Error, Refused          what the service refuses with; what a request is (`.kind`)
    check(op, args)         a tool's arguments, as the service checked them for their shape
    projects(env, group)    the projects of a project group, by name
    repo(env, project)      the repo a project's file names, "" for none
    roles(env)              every role: {name: {label, description}}
    orchestrates(role)      the project groups a role orchestrates (its `orchestrates`, ORC-222)
    orchestrators(env, group)   the roles that orchestrate `group`: none it may start (ORC-65)

    service = RunDelegation(env, run)   a run on the delegation service, where it answers:
    service.open()          open_run (SVC-34), with the environment its sessions run with (its starter's,
                            ORC-67), and the run held; nothing where the service does not answer, or what
                            answers is not the user's (SEC-98): a run that delegates is refused then by its
                            plugin (ORC-63, ORC-87)
    service.close()         close_run (SVC-35): the run's socket closed with it

What a session the driver starts runs with is the environment the run's open handed the service: the
run's starter's, as the driver interface had it before it added anything of the run.
"""
from __future__ import annotations

import json
from pathlib import Path

from interfaces.service.host.client import Error
from interfaces.service.host.delegation import (  # noqa: F401  the contract's names, as a driver speaks it
    BRANCH, CONTAINER_DIR, OPS, SOCKET, Delegation, Refused, check)

from . import config, scopes
from .holds import Hold
from common.host import Die


def connect(env: dict | None = None, wait: float = 0.0) -> Delegation:
    """The delegation service of `env`'s HOME, tried for `wait` seconds."""
    return Delegation(None, env, wait=wait)


def projects(env: dict, group: str) -> list[str]:
    """The projects whose file names `group` as theirs, by name."""
    return [name for name in config.project_names(config.projects_dir(env)) if config.project_group(env, name) == group]


def repo(env: dict, project: str) -> str:
    """The repo a project's file names (its `repo`, the sandbox's own setting: CFG-04), "" for none."""
    try:
        found = json.loads((config.projects_dir(env) / f"{project}.json").read_text())
    except (OSError, ValueError, UnicodeDecodeError):
        return ""
    value = found.get("repo") if isinstance(found, dict) else None
    return value.strip() if isinstance(value, str) else ""


def roles(env: dict) -> dict:
    """Every role, by name, with what it is called and says of itself."""
    try:
        found = scopes.load_roles(env)
    except Die:
        return {}
    return {name: {"label": str(r.get("label") or name), "description": str(r.get("description") or "")}
            for name, r in found.items()}


def orchestrates(role) -> list[str]:
    """The project groups `role` orchestrates: its `orchestrates` there, the sandbox's own setting (ORC-222)."""
    per_group = role.get("groupSettings") if isinstance(role, dict) else None
    if not isinstance(per_group, dict):
        return []
    def on(part):  # noqa: E306
        value = part.get("orchestrates") if isinstance(part, dict) else None
        return value is True or value == 1 or (isinstance(value, str) and value.lower() in config.ON)
    return [group for group, part in per_group.items() if on(part)]


def orchestrators(env: dict, group: str) -> set[str]:
    """The roles that orchestrate `group`: an orchestrator starts none of them (ORC-65, ORC-73)."""
    try:
        found = scopes.load_roles(env)
    except Die:
        return set()
    return {name for name, r in found.items() if group in orchestrates(r)}


class RunDelegation:
    """The run on the delegation service (ORC-61, ORC-216), where the service answers: an optional
    service, which only an orchestrator's run needs. The driver interface opens every run on it, so
    that a run's plugin may ask it for the run's socket (delegation_serve)."""

    def __init__(self, env: dict, run: str):
        self.env, self.run = env, run
        self.opened = self.hold = None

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
        """open_run, once, where the service answers at once, and the run held; None otherwise."""
        if self.opened is None:
            try:
                service = Delegation(None, self.env, wait=1.0 if self.env.get("ORCHESTRATES") == "1" else 0)
                self.opened = service.open_run(self.run, dict(self.env), self.starter())
                self.hold = Hold(service.client, self.run)
            except Error:
                return None
        return self.opened

    def close(self) -> None:
        """close_run: the run's socket gone; where the service cannot be reached, it closes the run once
        nothing holds it any more (SVC-34)."""
        if self.opened is None:
            return
        if self.hold is not None:
            self.hold.closing()
        try:
            Delegation(None, self.env, wait=1.0).close_run(self.run)
        except Error:
            pass
        if self.hold is not None:
            self.hold.finish()
        self.opened = self.hold = None
