"""The roles (~/.config/claude-sandbox/roles.json): what an agent may do and who it is, which a
project names and a session picks one of; and this machine's settings (settings.json). Both are
checked against what the sandbox, its agents and its plugins declare, each key in its scope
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


def about(project):
    """The roles a session of `project` may be started as, in its order: each one's name, label
    and description. One its file names that is not there is left out (run.sh says so)."""
    roles = _roles() if scopes.roles_file(os.environ).exists() else {}
    return [{"name": name, **{k: roles[name][k] for k in ABOUT if isinstance(roles[name].get(k), str)}}
            for name in projects.allowed_roles(project) if name in roles]


def write_role(name, role):
    """Adds or replaces one role, its settings checked first."""
    if not isinstance(name, str) or not scopes.ROLE_NAME.fullmatch(name):
        raise ValueError("a role's name is letters, digits, '_', '-' and '.', not starting with '.' or '-'")
    projects.check_config(role, "role")
    roles = _roles()
    roles[name] = role
    storage.write_json(scopes.roles_file(os.environ), roles)


def delete_role(name, names):
    """A role goes; refused while a project (of `names`) still names it, which could not be started then."""
    roles = _roles()
    if name not in roles:
        raise errors.NotFound(f"no role {name!r}")
    if using := [p for p in names if name in projects.allowed_roles(p)]:
        raise errors.Conflict(f"'{name}' is still a role of {', '.join(using)}: take it out of their settings first")
    del roles[name]
    storage.write_json(scopes.roles_file(os.environ), roles)


def read_system():
    """This machine's settings, with what the sandbox declares."""
    path = scopes.system_file(os.environ)
    return projects.declared(projects.read_json(path), path)


def write_system(config):
    projects.check_config(config, "system")
    storage.write_json(scopes.system_file(os.environ), config)
