"""Scopes: the three layers a setting is made on, a file each. Every setting the sandbox, an agent
or a plugin declares sits in one of them, as its manifest says (`"scope"` on the setting, else on
the manifest, else "project"):

    system   machine-wide: what concerns every sandbox       ~/.config/claude-sandbox/settings.json
             (an agent's config directory, its mount and token, where mirrors go, CA certificates)
    role     per role: what does not concern every sandbox   ~/.config/claude-sandbox/roles.json,
             but must be shareable (its agent, version,      a role per key
             model and effort, tokens, route grants, sudo,
             where notifications go, its briefing)
    project  per project: what concerns only the sandboxes   ~/.config/claude-sandbox/projects/<name>.json
             of one project (its repo, Node, setup, dev
             server, routes, Docker)

All three have the project file's shape ("agent" at the top, "agents", "plugins"); a key sits only
in the file of its scope, so they never overlap, and a run's configuration is the three laid side
by side (`merge`). A plugin's "enabled" is of the plugin's own scope. A project names the roles it
may be started under ("roles"); a session picks one of them. A role also has a "label", a
"description" and a "briefing", the text its agent starts with.
"""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path

from . import Die

SCOPES = ("system", "role", "project")
# What a file of that scope holds besides the declared settings.
OWN_KEYS = {"project": ("repo", "roles"), "role": ("label", "description", "briefing"), "system": ()}
ROLE_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")
WHERE = {"system": "the sandbox's settings", "role": "a role", "project": "the project's file"}


def config_dir(env: dict) -> Path:
    """Where the sandbox's own files are: the authentications, the roles, its settings."""
    return Path(env.get("XDG_CONFIG_HOME") or Path(env.get("HOME") or Path.home()) / ".config") / "claude-sandbox"


def roles_file(env: dict) -> Path:
    return Path(env.get("SANDBOX_ROLES_FILE") or config_dir(env) / "roles.json")


def system_file(env: dict) -> Path:
    return Path(env.get("SANDBOX_SETTINGS_FILE") or config_dir(env) / "settings.json")


def _read(path: Path, what: str) -> dict:
    try:
        found = json.loads(path.read_text())
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, UnicodeDecodeError):
        found = None
    if not isinstance(found, dict):
        raise Die(f"{what} '{path}' must be a JSON object.")
    return found


def load_roles(env: dict) -> dict:
    """Every role, by name: {} without the file."""
    path = roles_file(env)
    roles = _read(path, "Roles")
    for name, role in roles.items():
        if not ROLE_NAME.fullmatch(name):
            raise Die(f"Roles '{path}': '{name}' is not a role name (letters, digits, '_', '-' and '.').")
        if not isinstance(role, dict):
            raise Die(f"Roles '{path}': .{name} must be an object.")
    return roles


def load_system(env: dict) -> dict:
    return _read(system_file(env), "Settings")


def _index(owners) -> dict:
    """Each owner by where its settings sit: () for the sandbox's own, ("agents", name), ("plugins", name)."""
    return {o.where: o for o in owners}


def scope_of(owner, key: str) -> str:
    """The scope of `key` in `owner`'s section: its setting's, else the owner's ("enabled" too)."""
    if owner is None:
        return "project"
    spec = next((s for s in owner.settings if s.get("key") == key), {})
    scope = spec.get("scope") or owner.manifest.get("scope") or "project"
    return scope if scope in SCOPES else "project"


def leaves(config: dict):
    """(path, value) of every key a scope decides on: the top level's, and each one of an agent's
    or a plugin's section."""
    for key, value in config.items():
        if key in ("agents", "plugins") and isinstance(value, dict):
            for name, section in value.items():
                if isinstance(section, dict):
                    for k, v in section.items():
                        yield (key, name, k), v
                else:
                    yield (key, name), section
        else:
            yield (key,), value


def scope_at(path: tuple, owners) -> str:
    """The scope of the key at `path` (as leaves gives it)."""
    if len(path) == 1:
        for scope, keys in OWN_KEYS.items():
            if path[0] in keys:
                return scope
        return scope_of(_index(owners).get(()), path[0])
    if len(path) == 2:
        return "project"
    return scope_of(_index(owners).get(path[:2]), path[2])


def put(config: dict, path: tuple, value) -> None:
    for key in path[:-1]:
        config = config.setdefault(key, {})
    config[path[-1]] = copy.deepcopy(value)


def split(config: dict, owners) -> dict:
    """One configuration in the project file's shape, cut into the three files: {scope: its part}."""
    parts = {s: {} for s in SCOPES}
    for path, value in leaves(config or {}):
        put(parts[scope_at(path, owners)], path, value)
    return parts


def misplaced(config: dict, scope: str, owners) -> list[str]:
    """The keys of `config`, a file of `scope`, that belong in another file: "path → scope" each."""
    out = []
    for path, _ in leaves(config or {}):
        belongs = scope_at(path, owners)
        if belongs != scope:
            out.append(f"{dotted(path)} belongs in {WHERE[belongs]}")
    return out


def dotted(path: tuple) -> str:
    return "".join(f'["{p}"]' if i == 1 else f".{p}" for i, p in enumerate(path))


def merge(parts: dict, owners) -> dict:
    """The run's configuration: each file's keys of its own scope, laid side by side."""
    out = {}
    for scope in SCOPES:
        for path, value in leaves(parts.get(scope) or {}):
            if scope_at(path, owners) == scope:
                put(out, path, value)
    return out


def pick_role(env: dict, roles: dict, allowed: list | None, asked: str = "") -> str:
    """The role a run takes: the one asked for, which the project must allow (`allowed`, its
    "roles"; None: a run without a project's file, any role), else the project's first; "" for
    none, when it names none."""
    if allowed is not None and (not isinstance(allowed, list) or not all(isinstance(r, str) for r in allowed)):
        raise Die("A project's \"roles\" must be a list of role names.")
    name = asked or (allowed[0] if allowed else "")
    if not name:
        return ""
    if name not in roles:
        raise Die(f"No role '{name}' in {roles_file(env)} (it has: {', '.join(sorted(roles)) or 'none'}).")
    if allowed is not None and name not in allowed:
        raise Die(f"The project may not be started as '{name}': its roles are {', '.join(allowed) or 'none'}.")
    return name
