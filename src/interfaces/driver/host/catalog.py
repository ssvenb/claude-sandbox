"""What the sandbox ships, as a driver sees it: the sandbox's own manifest (kernel.json), every
plugin's and every agent's. Where they are and how they are read is the plugin and agent
interfaces' business (PLUGIN_ROOT, AGENT_ROOT); a driver asks here, and never reads a manifest
itself. An agent's hooks (its sign-in, its suggestions) agents.py runs for it.

A manifest that cannot be read is left out: a driver shows what there is. Running a plugin or an
agent is what refuses a broken one (discover(), resolve_agent()).
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from interfaces.agent.host.agents import agent_root
from interfaces.plugin.host.plugins import plugin_root

from . import config


def _read(path: Path):
    try:
        found = json.loads(path.read_text())
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    return found if isinstance(found, dict) else None


def kernel(env=None) -> dict:
    """The sandbox's own manifest: its sections and its settings, the agents shipped to pick from."""
    return config.kernel(os.environ if env is None else env)


def _each(root: Path, name: str) -> list[tuple[str, dict]]:
    found = [(p.parent.name, _read(p)) for p in sorted(root.glob(f"*/{name}"))]
    return [(n, m) for n, m in found if m is not None]


def plugins(env=None) -> list[tuple[str, dict]]:
    """Every plugin, by name, with its manifest."""
    env = os.environ if env is None else env
    return _each(plugin_root(env), "plugin.json")


def agents(env=None) -> list[tuple[str, dict]]:
    """Every agent, by name, with its manifest and the "profiles" setting the sandbox gives it
    (config.with_profiles)."""
    env = os.environ if env is None else env
    sandbox = config.kernel(env)
    return [(n, config.with_profiles(m, sandbox)) for n, m in _each(agent_root(env), "agent.json")]


def owners(env=None) -> list[config.Owner]:
    """The sandbox, its agents and its plugins as the scopes take them (scopes.py): what each declares."""
    return config.declared(os.environ if env is None else env)

