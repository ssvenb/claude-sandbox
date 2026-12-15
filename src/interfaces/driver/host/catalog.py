"""What the sandbox ships, as a driver sees it: the sandbox's own manifest (kernel.json), every
plugin's and every agent's. Where they are and how they are read is the plugin and agent
interfaces' business (PLUGIN_ROOT, AGENT_ROOT); a driver asks here, and never reads a manifest
itself. An agent's hooks (its sign-in, its suggestions) agents.py runs for it.

A manifest that cannot be read is left out: a driver shows what there is. Running a plugin or an
agent is what refuses a broken one (discover(), resolve_agent()).
"""
from __future__ import annotations

import json
import logging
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
    root = plugin_root()
    found = []
    for n, m in _each(root, "plugin.json"):
        try:
            found.append((n, {**m, "settings": [_keys_from(s, root / n) for s in m["settings"]]}
                          if isinstance(m.get("settings"), list) else m))
        except ValueError as e:  # a broken manifest: left out, and said why (#376)
            logging.getLogger(__name__).error("plugin %s left out: %s", n, e)
    return found


def _keys_from(spec, directory: Path):
    """A setting with its maps' `keysFrom` ([a JSON file of the plugin's, an object in it]) read
    into `keys`: the keys a map's value may have (token-auth's repository permissions: TOK-65).
    A file outside the plugin's folder, or one it cannot read, is a ValueError."""
    if not isinstance(spec, dict):
        return spec
    spec = dict(spec)
    if isinstance(spec.get("items"), dict):
        spec["items"] = _keys_from(spec["items"], directory)
    if isinstance(spec.get("fields"), list):
        spec["fields"] = [_keys_from(f, directory) for f in spec["fields"]]
    if isinstance(spec.get("keysFrom"), list) and len(spec["keysFrom"]) == 2:
        file, key = spec.pop("keysFrom")
        path = (directory / str(file)).resolve()
        if not path.is_relative_to(directory.resolve()):
            raise ValueError(f"keysFrom {file} leaves the plugin's folder")
        try:
            spec["keys"] = list(json.loads(path.read_text())[key])
        except (OSError, ValueError, KeyError, TypeError) as e:
            raise ValueError(f"keysFrom cannot read {key!r} from {file}: {e!r}") from None
    return spec


def agents(env=None) -> list[tuple[str, dict]]:
    """Every agent, by name, with its manifest and the "profiles" setting the sandbox gives it
    (config.with_profiles)."""
    env = os.environ if env is None else env
    sandbox = config.kernel(env)
    return [(n, config.with_profiles(m, sandbox)) for n, m in _each(agent_root(), "agent.json")]


def chats() -> set[str]:
    """The agents with a chat bridge (their chat.mjs): the ones a chat session can run (WEB-134)."""
    return {n for n, _ in _each(agent_root(), "agent.json") if (agent_root() / n / "chat.mjs").is_file()}


def owners(env=None) -> list[config.Owner]:
    """The sandbox, its agents and its plugins as the scopes take them (scopes.py): what each declares."""
    return config.declared(os.environ if env is None else env)

