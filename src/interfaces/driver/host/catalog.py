"""What the sandbox ships, as a driver sees it: the sandbox's own manifest (kernel.json), every
plugin's and every agent's. Where they are and how they are read is the plugin and agent
interfaces' business (PLUGIN_ROOT, AGENT_ROOT); a driver asks here, and never reads a manifest
itself. An agent's hooks (its sign-in, its suggestions) agents.py runs for it.

And what serves a contract of the core's for a run (server(): the delegation service's, which a
plugin's host stage starts a server of per run): a driver that declares it in its driver.json
({"serves": [contract], "command": its file}). So the core starts a driver's process without
naming one, as it runs a plugin's stage without naming the plugin.

A manifest that cannot be read is left out: a driver shows what there is. Running a plugin or an
agent is what refuses a broken one (discover(), resolve_agent()).
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from common.host import SANDBOX

from interfaces.agent.host.agents import agent_root
from interfaces.plugin.host.plugins import plugin_root

from . import config


def _read(path: Path):
    try:
        found = json.loads(path.read_text())
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    return found if isinstance(found, dict) else None


def kernel() -> dict:
    """The sandbox's own manifest: its sections and its settings."""
    return _read(config.KERNEL) or {}


def _each(root: Path, name: str) -> list[tuple[str, dict]]:
    found = [(p.parent.name, _read(p)) for p in sorted(root.glob(f"*/{name}"))]
    return [(n, m) for n, m in found if m is not None]


def plugins(env=None) -> list[tuple[str, dict]]:
    """Every plugin, by name, with its manifest."""
    env = os.environ if env is None else env
    return _each(plugin_root(env), "plugin.json")


def agents(env=None) -> list[tuple[str, dict]]:
    """Every agent, by name, with its manifest."""
    env = os.environ if env is None else env
    return _each(agent_root(env), "agent.json")


def owners(env=None) -> list[config.Owner]:
    """The sandbox, its agents and its plugins as the scopes take them (scopes.py): what each declares."""
    return config.declared(os.environ if env is None else env)


def driver_root(env=None) -> Path:
    """Where the drivers are: DRIVER_ROOT, else the checkout's."""
    env = os.environ if env is None else env
    return Path(env.get("DRIVER_ROOT") or SANDBOX / "drivers")


def server(contract: str, env=None) -> list[str]:
    """The argv of what serves `contract` for one run (its own arguments follow): the first driver,
    by name, whose driver.json says it serves it, run by this Python. [] when none does."""
    for name, manifest in _each(driver_root(env), "driver.json"):
        serves, command = manifest.get("serves"), manifest.get("command")
        if isinstance(serves, list) and contract in serves and isinstance(command, str) and "/" not in command:
            path = driver_root(env) / name / command
            if path.is_file():
                return [sys.executable, str(path)]
    return []
