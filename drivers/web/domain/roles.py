"""The roles (~/.config/claude-sandbox/roles.json): who an agent is (its briefing) and what it
sets in each project group (the authentication methods it holds), which
every project can be started as; and
this machine's settings (settings.json), the project groups among them, each with settings of its
own (groups/<name>.json). The user's executor reads and saves them, and checks what is saved (USR-19: the driver interface's `settings`).
"""
import os

from domain import errors, projects

from interfaces.driver.host import Die, agents, scopes, settings
from interfaces.driver.host.delegation import orchestrates  # the project groups a role orchestrates (ORC-03)

ABOUT = ("label", "description")  # what the page shows of a role when one is picked


def read_roles():
    """Every role, by name, with what the sandbox declares: the page's roles form."""
    return projects.declared("roles", scopes.roles_file(os.environ))


def about(roles):
    """The roles a session may be started as, in their order: each one's name, label and description,
    and the project groups it is an orchestrator for (WEB-181)."""
    return [{"name": name, **{k: role[k] for k in ABOUT if isinstance(role.get(k), str)}, "orchestrates": orchestrates(role)}
            for name, role in roles.items()]


def default_role(roles):
    """The role a project's + preselects (WEB-309..WEB-311): this machine's defaultRole where it names
    one of `roles`, else None (the first role)."""
    name = (settings.read("system") or {}).get("defaultRole")
    return name if isinstance(name, str) and name in roles else None


def write_role(name, role):
    """Adds or replaces one role."""
    check_models(role, projects.all_roles().get(name))
    settings.save(f"role:{name}", role)


def check_models(role, held):
    """WEB-281: each project group's model of `role` is one its agent's API lists, where that list can
    be read (WEB-189), or the one `held` (the role as roles.json holds it) has for that group. Here, as listing
    them takes the agent service; everything else is checked by who saves it."""
    held = held.get("groupSettings") if isinstance(held, dict) else None
    parts = role.get("groupSettings") if isinstance(role, dict) else None
    for group, part in parts.items() if isinstance(parts, dict) else ():
        if not isinstance(part, dict):  # refused as it is saved
            continue
        before = held.get(group) if isinstance(held, dict) else None
        if "model" not in part or (isinstance(before, dict) and before.get("model") == part["model"]):
            continue
        try:
            listed = agents.models(group)
        except Die:  # its agent takes no model, say
            continue
        if "models" in listed and part["model"] not in (ids := [m["id"] for m in listed["models"]]):
            raise ValueError(f'.groupSettings["{group}"].model: the {listed["agent"]} agent of project group {group}'
                             f" lists no model {part['model']!r} (there: {', '.join(ids) or 'none'})")


def delete_role(name):
    settings.remove(f"role:{name}")


def read_system():
    """This machine's settings, with what the sandbox declares."""
    return projects.declared("system", scopes.system_file(os.environ))


def read_groups():
    """The project groups in their order, each with its projects; projects in none of
    them (a file naming none, or one there is not) last, under the name ""."""
    there, of = settings.groups(), settings.projects()
    found = [{"name": g, "agent": agent, "projects": [p for p, group in of.items() if group == g]} for g, agent in there.items()]
    if loose := [p for p, group in of.items() if group not in there]:
        found.append({"name": "", "projects": loose})
    return found


def _there(name):
    if name not in settings.groups():
        raise errors.NotFound(f"no project group {name!r}")


def group_models(name):
    """The models a project group's agent's API lists, for a role's model there, asked with the
    group's credential, which never comes here: {agent, models} or {agent, error}, why there are none."""
    _there(name)
    try:
        return agents.models(name)
    except agents.HookFailed as e:
        raise ValueError(str(e)) from None


def add_group(name):
    """A new project group, last in this machine's settings."""
    if not isinstance(name, str) or not scopes.ROLE_NAME.fullmatch(name):
        raise ValueError("a group's name is letters, digits, '_', '-' and '.', not starting with '.' or '-'")
    there = list(settings.groups())
    if name in there:
        raise errors.Conflict(f"there is a project group '{name}' already")
    write_system({**(settings.read("system") or {}), "groups": [*there, name]})


def delete_group(name):
    """A project group goes, its settings with it; refused while a project or a role is still in it."""
    _there(name)
    write_system({**settings.read("system"), "groups": [g for g in settings.groups() if g != name]})
    try:
        settings.remove(f"group:{name}")
    except errors.NotFound:  # it had none of its own
        pass


def read_group(name):
    """A project group's own settings (what every project of it shares), with what the sandbox declares."""
    _there(name)
    return projects.declared(f"group:{name}", scopes.group_file(os.environ, name))


def write_group(name, config):
    settings.save(f"group:{name}", config)


def write_system(config):
    settings.save("system", config)
