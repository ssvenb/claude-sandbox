"""What is saved of the settings, checked before it lands in a file: what a run would refuse (WEB-55, WEB-185, WEB-327, SET-47, SET-61, SET-64, SET-71, CFG-18, CFG-26,
TOK-57, TOK-65), each value against what the sandbox, its agents and its plugins declare (offered.py). For the job `settings` (settings_job.py):
what a value may name it reads in the user's own files. A ValueError, or a Die, says what is wrong and where."""
from __future__ import annotations

import json
import re

from common.host import Die

from . import auth, catalog, config, offered, scopes

ABOUT = ("label", "description", "briefing")  # a role's texts


def known(env: dict) -> offered.Known:
    try:
        entries, problem = auth.load(env), ""
    except Die as e:
        entries, problem = {}, str(e)
    return offered.Known(str(auth.auth_file(env)), scopes.load_system(env), entries, problem)


def groups(env: dict) -> list[str]:
    """The project groups this machine's settings define."""
    return scopes.groups(scopes.load_system(env), str(scopes.system_file(env)))


def check_config(env: dict, found, scope: str = "project", roles: dict | None = None) -> None:
    """`found`, the content of a file of `scope` (scopes.py), or a role's part for a project group. `roles`: those there are, where not
    roles.json's: as they are being saved."""
    if not isinstance(found, dict):
        raise ValueError("the configuration must be a JSON object")
    if scope == "project" and (group := found.get("group")) not in (there := groups(env)):
        raise ValueError(f".group must name one of the project groups ({', '.join(there) or 'none yet'}:"
                         f" made in the sandbox's settings), not {group!r}")
    if scope == "system":
        scopes.groups(found, "the sandbox's settings")
        config.check_profiles(found, "the sandbox's settings")
    there = known(env)
    declared = offered.plugins(there)
    by_settings = {name for name, p in declared if p.get("enabledBy") == "settings"}
    plugins = found.get("plugins", {})
    if not isinstance(plugins, dict):
        raise ValueError(".plugins must be an object keyed by plugin name")
    for name, section in plugins.items():
        if not isinstance(section, dict):
            raise ValueError(f".plugins[\"{name}\"] must be an object")
        if section.get("enabled", True) not in (True, False, 0, 1):
            raise ValueError(f".plugins[\"{name}\"].enabled must be true or false")
        if "enabled" in section and name in by_settings:
            raise ValueError(f".plugins[\"{name}\"].enabled: {name} has no switch; it runs once any of its settings is set")
    agents = found.get("agents", {})
    if not isinstance(agents, dict) or not all(isinstance(v, dict) for v in agents.values()):
        raise ValueError(".agents must be an object of objects keyed by agent name")
    if wrong := scopes.misplaced(found, scope, catalog.owners(env)):
        raise ValueError("; ".join(wrong))
    # What the kernel, the agents and the plugins declare is checked against its declared type;
    # anything else is left to the run and the plugins.
    owners = [((), found, offered.kernel(there)["settings"])]
    owners += [(("agents", name), agents.get(name, {}), a["settings"]) for name, a in offered.agents(there)]
    owners += [(("plugins", name), plugins.get(name, {}), p["settings"]) for name, p in declared]
    for where, section, settings in owners:
        for spec in settings:
            if spec.get("choicesOf"):  # one of the choices its sibling's value has (a group's agent's profiles)
                of = next((s for s in settings if s.get("key") == spec["choicesOf"]), {})
                spec = {**spec, "choices": spec["choicesBy"].get(section.get(spec["choicesOf"], of.get("default")), [])}
            if "key" in spec and spec["key"] in section:
                path = (f'.{where[0]}["{where[1]}"]' if where else "") + f'.{spec["key"]}'
                check_setting(env, spec, section[spec["key"]], path, roles)


def check_setting(env: dict, spec: dict, value, where: str, roles: dict | None = None) -> None:
    """One value against the type its owner declared for it (see ARCHITECTURE.md, "Declaring settings")."""
    kind = spec.get("type", "string")
    if value is None:
        raise ValueError(f"{where} must not be null: leave it out instead")
    if spec.get("authTypes") and value not in spec.get("choices", []):  # an authentication (offered.py)
        raise ValueError(f"{where}: no {' or '.join(spec['authTypes'])} called '{value}' in "
                         f"{auth.auth_file(env)} (there: {', '.join(spec['choices']) or 'none'})")
    if kind == "boolean":
        ok = isinstance(value, bool)
    elif kind in ("string", "path"):
        ok = isinstance(value, str) and not (spec.get("pattern") and not re.fullmatch(spec["pattern"], value))
    elif kind == "text":
        ok = isinstance(value, str) or (isinstance(value, list) and all(isinstance(v, str) for v in value))
    elif kind == "integer":
        ok = isinstance(value, int) and not isinstance(value, bool) \
            and spec.get("min", value) <= value <= spec.get("max", value)
    elif kind == "enum":
        ok = value in spec.get("choices", [])
    elif kind == "list":
        if not isinstance(value, list):
            raise ValueError(f"{where} must be a list")
        for i, item in enumerate(value):
            check_setting(env, spec.get("items", {"type": "string"}), item, f"{where}[{i}]", roles)
        if spec.get("kinds"):  # {kind, auth} entries (token-auth's tokens): one per kind, of its type
            kinds = {k: {} for k in spec["kinds"]}
            config.kind_entries({"kinds": kinds}, value, where)
            entries = auth.load(env)
            for i, item in enumerate(value):
                found = entries.get(item["auth"], {}).get("type")
                if found != item["kind"]:
                    raise ValueError(f"{where}[{i}]: '{item['auth']}' is a {found}, not a {item['kind']}")
        return
    elif kind == "map":
        ok = isinstance(value, dict) and all(isinstance(v, (str, int, float)) and not isinstance(v, bool)
                                             and (not spec.get("choices") or v in spec["choices"]) for v in value.values())
        if ok and "keys" in spec and (unknown := [k for k in value if k not in spec["keys"]]):
            raise ValueError(f"{where}: no such key: {', '.join(unknown)}")
    elif kind == "role":  # a role's name: one there is (WEB-185), alone or in a list
        ok = isinstance(value, str) and bool(scopes.ROLE_NAME.fullmatch(value))
        if ok and value not in (there := scopes.load_roles(env) if roles is None else roles):
            raise ValueError(f"{where}: no role '{value}' in {scopes.roles_file(env)}"
                             f" (there: {', '.join(there) or 'none'})")
    elif kind == "object":
        if not isinstance(value, dict):
            raise ValueError(f"{where} must be an object")
        for field in spec.get("fields", []):
            if not applies(field, value, spec["fields"]):
                continue
            key = field["key"]
            if key in value:
                check_setting(env, field, value[key], f"{where}.{key}", roles)
            elif field.get("required"):
                raise ValueError(f"{where}.{key} is required")
        return
    else:  # json: anything JSON holds
        ok = True
    if not ok:
        raise ValueError(f"{where} is not a valid {kind}" + (
            f" (one of {', '.join(map(str, spec['choices']))})" if kind == "enum" else
            f" (each value one of {', '.join(map(str, spec['choices']))})" if kind == "map" and spec.get("choices") else ""))


def applies(field: dict, siblings: dict, fields: list) -> bool:
    """Whether a field applies, given the object it sits in: its `when` names the values a sibling
    must have, that sibling's declared default while it is unset."""
    for key, allowed in field.get("when", {}).items():
        default = next((f.get("default") for f in fields if f.get("key") == key), None)
        if siblings.get(key, default) not in allowed:
            return False
    return True


def check_role(env: dict, role, name: str = "this role", roles: dict | None = None) -> None:
    """A role: its label, description and briefing, whether its sessions get a demo (`demo`,
    DEV-74: true or false, unset for off), and what it sets for each project group
    there is (in the project file's shape: its settings of scope "role", such as its authentication
    methods and who works on the repo). A model or an effort only where the group's agent takes one."""
    if not isinstance(role, dict):
        raise ValueError("a role must be a JSON object")
    if extra := sorted(set(role) - set(scopes.OWN_KEYS["role"])):
        raise ValueError(f"a role holds only {', '.join(scopes.OWN_KEYS['role'])}, not {', '.join(extra)}:"
                         " everything else is the project's")
    for key in ABOUT:
        if key in role and not isinstance(role[key], str):
            raise ValueError(f".{key} must be a string")
    if role.get("demo") is not None and not isinstance(role["demo"], bool):
        raise ValueError(f"role {name!r}: .demo must be true or false (got: {json.dumps(role['demo'])})")
    check_triggers(role)
    per_group = role.get("groupSettings", {})
    if not isinstance(per_group, dict):
        raise ValueError(".groupSettings must be an object keyed by project group")
    there = groups(env)
    if unknown := [g for g in per_group if g not in there]:
        raise ValueError(f".groupSettings: no project group {', '.join(map(repr, unknown))} (there: {', '.join(there) or 'none'})")
    for group, part in per_group.items():
        at = f'.groupSettings["{group}"]'
        if not isinstance(part, dict):
            raise ValueError(f"{at} must be an object (the project file's shape)")
        if extra := sorted(set(part) & scopes.FILE_KEYS):
            raise ValueError(f"{at} holds settings only, not {', '.join(extra)}")
        try:
            check_config(env, part, "role", roles)
        except (ValueError, Die) as e:
            raise ValueError(f"{at}: {e}") from None
        agent = config.group_agent(env, group)
        takes = config.agent_takes(env, agent)
        for spec in config.taken_settings(catalog.owners(env)):
            if spec["key"] in part and spec["key"] not in takes:
                raise ValueError(f"{at}.{spec['key']}: the {agent} agent, group {group}'s, takes no {spec['key']}: leave it out")


def check_triggers(role: dict) -> None:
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
