"""The roles (~/.config/claude-sandbox/roles.json): who an agent is (its briefing) and the
authentication methods it holds in each project group, which every project can be started as; and
this machine's settings (settings.json), the project groups among them. The machine's are checked
against what the sandbox, its agents and its plugins declare, each key in its scope
(orchestrator/scopes.py).
"""
import os

from domain import errors, projects
from infra import storage

from orchestrator import Die, scopes

ABOUT = ("label", "description")  # what the page shows of a role when one is picked


def _roles():
    try:
        return scopes.load_roles(os.environ)
    except Die as e:
        raise ValueError(str(e)) from None


def read_roles():
    """Every role, by name, with what the sandbox declares: the page's roles form."""
    return projects.declared(_roles(), scopes.roles_file(os.environ))


def about():
    """The roles a session may be started as, in their order: each one's name, label and description."""
    roles = _roles() if scopes.roles_file(os.environ).exists() else {}
    return [{"name": name, **{k: role[k] for k in ABOUT if isinstance(role.get(k), str)}} for name, role in roles.items()]


def _auth_spec():
    """The setting a role's authentication methods are, for each group (token-auth's tokens)."""
    plugin, key = scopes.AUTH_PATH[1:]
    manifest = next(p for p in projects.plugin_manifests() if p["name"] == plugin)
    return next(s for s in manifest["settings"] if s.get("key") == key)


def check_role(role):
    """A role's file: its label, description and briefing, and its authentication methods per
    project group, each one of the groups there are."""
    if not isinstance(role, dict):
        raise ValueError("a role must be a JSON object")
    if extra := sorted(set(role) - set(scopes.OWN_KEYS["role"])):
        raise ValueError(f"a role holds only {', '.join(scopes.OWN_KEYS['role'])}, not {', '.join(extra)}:"
                         " everything else is the project's")
    for key in ABOUT + ("briefing",):
        if key in role and not isinstance(role[key], str):
            raise ValueError(f".{key} must be a string")
    auth = role.get("auth", {})
    if not isinstance(auth, dict):
        raise ValueError(".auth must be an object keyed by project group")
    there = projects.groups()
    if unknown := [g for g in auth if g not in there]:
        raise ValueError(f".auth: no project group {', '.join(map(repr, unknown))} (there: {', '.join(there) or 'none'})")
    spec = _auth_spec() if auth else None
    for group, tokens in auth.items():
        projects.check_setting(spec, tokens, f'.auth["{group}"]')


def write_role(name, role):
    """Adds or replaces one role, its settings checked first."""
    if not isinstance(name, str) or not scopes.ROLE_NAME.fullmatch(name):
        raise ValueError("a role's name is letters, digits, '_', '-' and '.', not starting with '.' or '-'")
    check_role(role)
    roles = _roles()
    roles[name] = role
    storage.write_json(scopes.roles_file(os.environ), roles)


def delete_role(name):
    roles = _roles()
    if name not in roles:
        raise errors.NotFound(f"no role {name!r}")
    del roles[name]
    storage.write_json(scopes.roles_file(os.environ), roles)


def read_system():
    """This machine's settings, with what the sandbox declares."""
    path = scopes.system_file(os.environ)
    return projects.declared(projects.read_json(path), path)


def read_groups(names):
    """The project groups in their order, each with its projects (of `names`); projects in none of
    them (a file naming none, or one there is not) last, under the name ""."""
    there = projects.groups()
    found = [{"name": g, "projects": [p for p in names if projects.group_of(p) == g]} for g in there]
    if loose := [p for p in names if projects.group_of(p) not in there]:
        found.append({"name": "", "projects": loose})
    return found


def add_group(name):
    """A new project group, last in this machine's settings."""
    if not isinstance(name, str) or not scopes.ROLE_NAME.fullmatch(name):
        raise ValueError("a group's name is letters, digits, '_', '-' and '.', not starting with '.' or '-'")
    config = projects.read_json(scopes.system_file(os.environ))
    if name in projects.groups():
        raise errors.Conflict(f"there is a project group '{name}' already")
    write_system({**config, "groups": [*projects.groups(), name]}, [])


def delete_group(name, names):
    """A project group goes; refused while a project (of `names`) or a role is still in it."""
    if name not in projects.groups():
        raise errors.NotFound(f"no project group {name!r}")
    config = projects.read_json(scopes.system_file(os.environ))
    write_system({**config, "groups": [g for g in projects.groups() if g != name]}, names)


def write_system(config, names):
    """This machine's settings; a project group goes only once no project (of `names`) and no role
    is in it any more."""
    projects.check_config(config, "system")
    kept = set(config.get("groups", []))
    using = [f"project {p}" for p in names if projects.group_of(p) and projects.group_of(p) not in kept]
    using += [f"role {r}" for r, role in _roles().items()
              if isinstance(role.get("auth"), dict) and set(role["auth"]) - kept]
    if using:
        raise errors.Conflict(f"a project group to remove is still used by {', '.join(using)}: take it out there first")
    storage.write_json(scopes.system_file(os.environ), config)
