"""Scopes: where a setting is made. Every setting the sandbox, an agent or a plugin declares
sits in one of these, which the sandbox service keeps (entered.py), as its manifest says (`"scope"` on the setting, else on the manifest, else
"project"):

    system   machine-wide: what concerns every sandbox       settings.json
             (an agent's profiles), and the project groups
             ("groups")
    group    per project group: what every project of it     groups/<name>.json
             shares (who works on the repo: the
             branch prefix, commit author, branch guard)
    project  per project: everything else (its repo, its     projects/<name>.json
             group, its agent, Node, setup, dev server,
             routes, sudo, Docker)
    role     what a role assigns for each project group:     roles.json,
             its authentication methods (the                a role per key, under
             tokens), where its work lands and on what (the  "groupSettings"
             sandbox's targetBranch, model, effort)
    profile  an agent's profile: its token, version (the     the system's file, a profile each under
             group picks one: "agent", "agentProfile")       .agents["<agent>"].profiles

The system's, a group's and the project's files have the project file's shape ("agent" at the
top, "agents", "plugins"); a key sits only in the file of its scope, so they never overlap. A
project names the group it is part of ("group", one of the system's "groups"; the group's own file
is optional), and every project can be started as every role. A role is a "label", a
"description", a "briefing" (the text its agent starts with) and "groupSettings": {group: its
settings there}, each in the project file's shape ("agents", "plugins") and holding only settings
of scope "role". A run's configuration is the files laid side by side (`merge`): the project's,
its group's, the role's part for that group (`role_part`) and the system's.
"""
from __future__ import annotations

import copy
import re

from common.host import Die

from . import entered

SCOPES = ("system", "group", "role", "project", "profile")
# What a file of that scope holds besides the declared settings.
OWN_KEYS = {"project": ("group",), "role": ("label", "description", "briefing", "demo", "triggers", "groupSettings"), "system": ("groups",), "group": (), "profile": ()}
# What a role's part for a group never holds: what a file holds of its own (a role's briefing, a
# project's group). The rest is settings, each in its part only if its scope is "role" (`misplaced`):
# the sandbox's own at the top level (targetBranch, model, effort), agents' and plugins' in their sections.
FILE_KEYS = frozenset(k for keys in OWN_KEYS.values() for k in keys)
ROLE_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")
WHERE = {"system": "the sandbox's settings", "group": "the project group's settings", "role": "a role",
         "project": "the project's file", "profile": "an agent's profile (.agents[\"<agent>\"].profiles in the sandbox's settings)"}


SYSTEM, ROLES = "settings.json", "roles.json"  # what a message calls each: the names that they have in an export (entered.py)


def group_file(name: str) -> str:
    """A project group's own settings, as a message calls them."""
    return f"groups/{name}.json"


def _object(found, what: str) -> dict:
    if not isinstance(found, dict):
        raise Die(f"{what} must be a JSON object.")
    return found


def load_group(env: dict, name: str) -> dict:
    """A project group's settings: {} where none were entered."""
    return _object(entered.of(env).group(name) or {}, f"Group '{name}' settings")


def load_roles(env: dict) -> dict:
    """Every role, by name."""
    return check_roles(entered.of(env).roles)


def check_roles(roles) -> dict:
    """`roles`, once each has a role's name and is an object."""
    for name, role in _object(roles, ROLES).items():
        if not ROLE_NAME.fullmatch(name):
            raise Die(f"{ROLES}: '{name}' is not a role name (letters, digits, '_', '-' and '.').")
        if not isinstance(role, dict):
            raise Die(f"{ROLES}: .{name} must be an object.")
    return roles


def load_system(env: dict) -> dict:
    return _object(entered.of(env).system, SYSTEM)


def groups(system: dict, where: str = "Settings") -> list[str]:
    """The project groups the system's settings define ("groups"): [] without any."""
    found = system.get("groups", [])
    if not isinstance(found, list) or not all(isinstance(g, str) and ROLE_NAME.fullmatch(g) for g in found):
        raise Die(f"{where}: .groups must be a list of group names (letters, digits, '_', '-' and '.').")
    return found


def role_part(role: dict, group: str, where: str = "Role") -> dict:
    """What `role` assigns to a project of `group`, in the project file's shape: {} without anything."""
    per_group = role.get("groupSettings", {})
    if not isinstance(per_group, dict):
        raise Die(f"{where}: .groupSettings must be an object keyed by project group.")
    part = per_group.get(group)
    if part is None:
        return {}
    if not isinstance(part, dict):
        raise Die(f"{where}: .groupSettings[\"{group}\"] must be an object (the project file's shape).")
    if extra := sorted(set(part) & FILE_KEYS):
        raise Die(f"{where}: .groupSettings[\"{group}\"] holds settings only, not {', '.join(extra)}.")
    return copy.deepcopy(part)


def _index(owners) -> dict:
    """Each owner by where its settings sit: () for the sandbox's own, ("agents", name), ("plugins", name)."""
    return {o.where: o for o in owners}


def scope_of(owner, key: str) -> str:
    """The scope of `key` in `owner`'s section: its setting's, else the owner's ("enabled" too); a key
    the owner does not declare is the project's (CFG-26, CFG-27)."""
    if owner is None:
        return "project"
    spec = next((s for s in owner.settings if s.get("key") == key), None)
    if spec is None and key != "enabled":
        return "project"
    scope = (spec or {}).get("scope") or owner.manifest.get("scope") or "project"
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
    """The keys of `config`, a file of `scope`, that belong in another file: "path → scope" each.
    Every key is where its scope says, an undeclared one the project's (CFG-26, CFG-27)."""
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


def pick_role(env: dict, roles: dict, asked: str = "") -> str:
    """The role a run takes: the one asked for, else the first in the roles' file; "" when there is
    none. Every project can be started as every role."""
    name = asked or next(iter(roles), "")
    if name and name not in roles:
        raise Die(f"No role '{name}' in {ROLES} (it has: {', '.join(sorted(roles)) or 'none'}).")
    return name
