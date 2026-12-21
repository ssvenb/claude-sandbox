"""The roles (~/.config/claude-sandbox/roles.json): who an agent is (its briefing) and what it
sets in each project group (the authentication methods it holds), which
every project can be started as; and
this machine's settings (settings.json), the project groups among them, each with settings of its
own (groups/<name>.json). The machine's are checked
against what the sandbox, its agents and its plugins declare, each key in its scope
(interfaces/driver/host/scopes.py).
"""
import json
import os

from domain import errors, projects
from infra import storage

from interfaces.driver.host import Die, agents, scopes
from interfaces.driver.host.delegation import orchestrates  # the project groups a role orchestrates (ORC-03)
from interfaces.driver.host import config as project_config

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
    """The roles a session may be started as, in their order: each one's name, label and description,
    and the project groups it is an orchestrator for (WEB-181)."""
    roles = _roles() if scopes.roles_file(os.environ).exists() else {}
    return [{"name": name, **{k: role[k] for k in ABOUT if isinstance(role.get(k), str)}, "orchestrates": orchestrates(role)}
            for name, role in roles.items()]


def default_role():
    """The role a project's + preselects (WEB-309..WEB-311): this machine's defaultRole where it names
    a role of roles.json, else None (the first role)."""
    name = projects.read_json(scopes.system_file(os.environ)).get("defaultRole")
    return name if isinstance(name, str) and any(r["name"] == name for r in about()) else None


def check_role(role, name="this role"):
    """A role's file: its label, description and briefing, whether its sessions get a demo (`demo`,
    DEV-74: true or false, unset for off), and what it sets for each project group
    there is (in the project file's shape: its settings of scope "role", such as its authentication
    methods and who works on the repo). A model or an effort only where the group's agent takes one."""
    if not isinstance(role, dict):
        raise ValueError("a role must be a JSON object")
    if extra := sorted(set(role) - set(scopes.OWN_KEYS["role"])):
        raise ValueError(f"a role holds only {', '.join(scopes.OWN_KEYS['role'])}, not {', '.join(extra)}:"
                         " everything else is the project's")
    for key in ABOUT + ("briefing",):
        if key in role and not isinstance(role[key], str):
            raise ValueError(f".{key} must be a string")
    if role.get("demo") is not None and not isinstance(role["demo"], bool):
        raise ValueError(f"role {name!r}: .demo must be true or false (got: {json.dumps(role['demo'])})")
    check_triggers(role)
    per_group = role.get("groupSettings", {})
    if not isinstance(per_group, dict):
        raise ValueError(".groupSettings must be an object keyed by project group")
    there = projects.groups()
    if unknown := [g for g in per_group if g not in there]:
        raise ValueError(f".groupSettings: no project group {', '.join(map(repr, unknown))} (there: {', '.join(there) or 'none'})")
    for group, part in per_group.items():
        at = f'.groupSettings["{group}"]'
        if not isinstance(part, dict):
            raise ValueError(f"{at} must be an object (the project file's shape)")
        if extra := sorted(set(part) & scopes.FILE_KEYS):
            raise ValueError(f"{at} holds settings only, not {', '.join(extra)}")
        try:
            projects.check_config(part, "role")
        except ValueError as e:
            raise ValueError(f"{at}: {e}") from None
        agent = project_config.group_agent(os.environ, group)
        takes = project_config.agent_takes(os.environ, agent)
        for spec in project_config.taken_settings(projects.manifest_owners()):
            if spec["key"] in part and spec["key"] not in takes:
                raise ValueError(f"{at}.{spec['key']}: the {agent} agent, group {group}'s, takes no {spec['key']}: leave it out")


def check_triggers(role):
    """WEB-327: a role's `triggers` (ORC-269), where it has one, is a list of objects each holding
    exactly a non-empty string `event` and a non-empty string `message`; else it is refused, naming
    each entry at fault by its index."""
    if "triggers" not in role:
        return
    triggers = role["triggers"]
    if not isinstance(triggers, list):
        raise ValueError(".triggers must be a list of {event, message}")
    good = lambda t: (isinstance(t, dict) and set(t) == {"event", "message"}  # noqa: E731
                      and all(isinstance(t[k], str) and t[k] for k in ("event", "message")))
    if bad := [str(i) for i, t in enumerate(triggers) if not good(t)]:
        raise ValueError(f".triggers: each entry must hold exactly a non-empty string event and a non-empty string message;"
                         f" not so at index {', '.join(bad)}")


def write_role(name, role):
    """Adds or replaces one role, its settings checked first."""
    if not isinstance(name, str) or not scopes.ROLE_NAME.fullmatch(name):
        raise ValueError("a role's name is letters, digits, '_', '-' and '.', not starting with '.' or '-'")
    check_role(role, name)
    roles = _roles()
    check_models(role, roles.get(name))
    roles[name] = role
    storage.write_json(scopes.roles_file(os.environ), roles)


def check_models(role, held):
    """WEB-281: each project group's model of `role` is one its agent's API lists, where that list can
    be read (WEB-189), or the one `held` (the role as roles.json holds it) has for that group."""
    held = held.get("groupSettings") if isinstance(held, dict) else None
    for group, part in role.get("groupSettings", {}).items():
        before = held.get(group) if isinstance(held, dict) else None
        if "model" not in part or (isinstance(before, dict) and before.get("model") == part["model"]):
            continue
        try:
            listed = agents.models(group)
        except Die:  # its agent takes no model, or its settings keep it from being listed
            continue
        if "models" in listed and part["model"] not in (ids := [m["id"] for m in listed["models"]]):
            raise ValueError(f'.groupSettings["{group}"].model: the {listed["agent"]} agent of project group {group}'
                             f" lists no model {part['model']!r} (there: {', '.join(ids) or 'none'})")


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
    found = [{"name": g, "agent": project_config.group_agent(os.environ, g),
              "projects": [p for p in names if projects.group_of(p) == g]} for g in there]
    if loose := [p for p in names if projects.group_of(p) not in there]:
        found.append({"name": "", "projects": loose})
    return found


def group_models(name):
    """The models a project group's agent's API lists, for a role's model there, asked with the
    group's credential, which stays here: {agent, models} or {agent, error}, why there are none."""
    if name not in projects.groups():
        raise errors.NotFound(f"no project group {name!r}")
    try:
        return agents.models(name)
    except agents.HookFailed as e:
        raise ValueError(str(e)) from None
    except Die as e:  # the group's settings, its profile: what keeps them from being listed
        return {"agent": project_config.group_agent(os.environ, name), "error": str(e)}


def add_group(name):
    """A new project group, last in this machine's settings."""
    if not isinstance(name, str) or not scopes.ROLE_NAME.fullmatch(name):
        raise ValueError("a group's name is letters, digits, '_', '-' and '.', not starting with '.' or '-'")
    config = projects.read_json(scopes.system_file(os.environ))
    if name in projects.groups():
        raise errors.Conflict(f"there is a project group '{name}' already")
    write_system({**config, "groups": [*projects.groups(), name]}, [])


def delete_group(name, names):
    """A project group goes, its settings with it; refused while a project (of `names`) or a role is
    still in it."""
    if name not in projects.groups():
        raise errors.NotFound(f"no project group {name!r}")
    config = projects.read_json(scopes.system_file(os.environ))
    write_system({**config, "groups": [g for g in projects.groups() if g != name]}, names)
    scopes.group_file(os.environ, name).unlink(missing_ok=True)


def _group_file(name):
    if name not in projects.groups():
        raise errors.NotFound(f"no project group {name!r}")
    return scopes.group_file(os.environ, name)


def read_group(name):
    """A project group's own settings (what every project of it shares), with what the sandbox declares."""
    path = _group_file(name)
    return projects.declared(projects.read_json(path), path)


def write_group(name, config):
    """A project group's settings, each key checked to be one of scope "group"."""
    path = _group_file(name)
    projects.check_config(config, "group")
    storage.write_json(path, config)


def write_system(config, names):
    """This machine's settings; a project group goes only once no project (of `names`) and no role
    is in it any more."""
    projects.check_config(config, "system")
    kept = set(config.get("groups", []))
    using = [f"project {p}" for p in names if projects.group_of(p) and projects.group_of(p) not in kept]
    using += [f"role {r}" for r, role in _roles().items()
              if isinstance(role.get("groupSettings"), dict) and set(role["groupSettings"]) - kept]
    if using:
        raise errors.Conflict(f"a project group to remove is still used by {', '.join(using)}: take it out there first")
    if named := _profiles_named(config):
        raise errors.Conflict(f"a profile to remove is the one {', '.join(named)} run with: pick another there first")
    storage.write_json(scopes.system_file(os.environ), config)


def _profiles_named(config):
    """The agent profiles `config` (this machine's settings, about to be written) no longer has that
    a project group's agentProfile names: "group <name> (<agent> <profile>)" each."""
    names = lambda c, agent: {p.get("name") for p in project_config.profiles_of(c, agent) if isinstance(p, dict)}  # noqa: E731
    old = projects.read_json(scopes.system_file(os.environ))
    named = []
    for group in projects.groups():
        try:
            own = projects.read_json(scopes.group_file(os.environ, group))
        except ValueError:
            continue
        agent, profile = own.get("agent") or "claude", own.get("agentProfile")
        if isinstance(agent, str) and profile in names(old, agent) - names(config, agent):
            named.append(f"group {group} ({agent} {profile})")
    return named
