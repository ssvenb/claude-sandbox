"""The projects: their files (~/.config/claude-sandbox/projects/<name>.json), their settings checked
against what the sandbox, its agents and its plugins declare.
"""
import json
import os
import re

from domain import errors, state
from infra import paths, storage

from interfaces.driver.host import Die, auth, catalog, scopes, suggest
from interfaces.driver.host import config as project_config
from interfaces.plugin.host.plugins import plugin_root


def projects(directory):
    """The configured projects' names, a file each in `directory`."""
    return project_config.project_names(project_config.projects_dir({"SANDBOX_PROJECTS_DIR": str(directory)}))


def config_file(project):
    return project_config.projects_dir(os.environ) / f"{project}.json"


def _keys_from(spec, directory):
    """A setting with its maps' `keysFrom` ([a JSON file of the plugin's, an object in it]) read
    into `keys`: the keys a map's value may have (token-auth's repository permissions: TOK-65)."""
    if not isinstance(spec, dict):
        return spec
    spec = dict(spec)
    if isinstance(spec.get("items"), dict):
        spec["items"] = _keys_from(spec["items"], directory)
    if isinstance(spec.get("fields"), list):
        spec["fields"] = [_keys_from(f, directory) for f in spec["fields"]]
    if isinstance(spec.get("keysFrom"), list) and len(spec["keysFrom"]) == 2:
        file, key = spec["keysFrom"]
        try:
            spec["keys"] = list(json.loads((directory / file).read_text())[key])
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return spec


def _manifest(found):
    """A manifest (the driver interface's catalog has them) as the page draws it: each setting with
    its scope, one of type "auth" offering the configured authentications."""
    found = dict(found)
    try:
        entries = auth.load(os.environ)
        problem = ""
    except Die as e:
        entries, problem = {}, str(e)
    # Which file each setting is made in (scopes.py): its own scope, else its owner's.
    found["scope"] = found.get("scope") if found.get("scope") in scopes.SCOPES else "project"
    found["settings"] = [{**offered(s, entries, problem),
                          "scope": s.get("scope") if s.get("scope") in scopes.SCOPES else found["scope"]}
                         for s in found.get("settings") or [] if isinstance(s, dict)]
    return found


def offered(spec, entries, problem=""):
    """A setting as the page draws and the server checks it: one of type "auth" becomes the choice
    of the configured authentications of its type(s) — names only, never what they hold."""
    if spec.get("type") == "auth":
        types = [spec.get("auth")] if isinstance(spec.get("auth"), str) else list(spec.get("auth") or [])
        choices = sorted(n for n, e in entries.items() if e.get("type") in types)
        note = problem or ("" if choices else f"None of type {' or '.join(types)} in {auth.auth_file(os.environ)} yet.")
        return {**{k: v for k, v in spec.items() if k not in ("auth", "fills")}, "type": "enum", "choices": choices,
                "authTypes": types,
                "description": " ".join(filter(None, [spec.get("description"), note]))}
    if project_config.kinds_of(spec):  # each kind's variables are run.sh's business; the page needs their names
        spec = {**spec, "kinds": list(project_config.kinds_of(spec))}
    if isinstance(spec.get("items"), dict):
        spec = {**spec, "items": offered(spec["items"], entries, problem)}
    if isinstance(spec.get("fields"), list):
        spec = {**spec, "fields": [offered(f, entries, problem) for f in spec["fields"]]}
    return spec


def plugin_suggestions(plugin, group, value):
    """What the plugin's `suggest` offers its control; one it does not have is a bad request."""
    try:
        return suggest.suggest(plugin, group, value)
    except suggest.SuggestFailed as e:
        raise ValueError(str(e)) from None


def plugin_manifests():
    """Every plugin the sandbox ships, as its manifest says, for the page's configuration dialog:
    the settings it declares, and its section from the example config."""
    try:
        example = json.loads(paths.EXAMPLE.read_text()).get("plugins", {})
    except (OSError, ValueError):
        example = {}
    found = []
    for name, manifest in catalog.plugins():
        meta = _manifest(manifest)
        meta["settings"] = [_keys_from(s, plugin_root(os.environ) / name) for s in meta["settings"]]
        found.append({"name": name, "description": meta.get("description", ""), "scope": meta["scope"],
                      "enabledBy": "settings" if meta.get("enabledBy") == "settings" else "switch",
                      "requiredAgent": meta.get("requiredAgent"), "example": example.get(name),
                      **{k: meta[k] for k in ("title", "section") if isinstance(meta.get(k), str)},
                      **({"suggest": True} if isinstance(meta.get("suggest"), str) else {}),
                      "settings": meta.get("settings", [])})
    return found


def agent_manifests():
    """Every agent the sandbox ships, with the settings it declares."""
    found = []
    for name, manifest in catalog.agents():
        meta = _manifest(manifest)
        found.append({"name": name, "description": meta.get("description", ""),
                      **{k: meta[k] for k in ("title", "section") if isinstance(meta.get(k), str)},
                      "takes": [k for k in meta.get("takes") or [] if isinstance(k, str)],
                      "settings": [suggesting(s, name) for s in meta.get("settings", [])]})
    return found


def suggesting(spec, agent):
    """A setting of an agent's with, where it (an item, a field) takes suggestions (`suggest`: a key
    of what the agent's `suggest` command prints), the page's way to them (`suggestFrom`)."""
    if isinstance(spec.get("suggest"), str):
        spec = {**spec, "suggestFrom": f"/api/agents/{agent}/suggestions"}
    if isinstance(spec.get("items"), dict):
        spec = {**spec, "items": suggesting(spec["items"], agent)}
    if isinstance(spec.get("fields"), list):
        spec = {**spec, "fields": [suggesting(f, agent) if isinstance(f, dict) else f for f in spec["fields"]]}
    return spec


def kernel_manifest():
    """The settings of the sandbox itself, outside any agent or plugin: a group's agent profile the
    choice of its agent's profiles (`choicesBy` that agent, which `choicesOf` names)."""
    meta = _manifest(catalog.kernel())
    by = agent_profiles()
    settings = [{**s, "choicesBy": by, "choices": sorted({n for names in by.values() for n in names})}
                if s.get("choicesOf") else s for s in meta.get("settings", [])]
    return {"description": meta.get("description", ""), "sections": meta.get("sections", []), "settings": settings}


def agent_profiles():
    """Each agent's profiles, by name, in their order (this machine's settings): {agent: [name, ...]}."""
    try:
        system = read_json(scopes.system_file(os.environ))
    except ValueError:
        system = {}
    return {name: [p["name"] for p in project_config.profiles_of(system, name) if isinstance(p, dict) and isinstance(p.get("name"), str)]
            for name, _ in catalog.agents()}


def manifest_owners():
    """The sandbox, its agents and its plugins as scopes.py takes them: what each declares."""
    return catalog.owners()


def declared(config, file):
    """A file of settings (a project's, the roles', the machine's) as the page edits it: what it
    holds, where it is, and what the sandbox, its agents and its plugins declare."""
    return {"file": str(file), "exists": file.exists(), "config": config, "kernel": kernel_manifest(),
            "agents": agent_manifests(), "plugins": plugin_manifests()}


def read_json(path):
    """A file of settings: the object it holds, {} without one."""
    try:
        found = json.loads(path.read_text())
    except FileNotFoundError:
        return {}
    except ValueError as e:
        raise ValueError(f"{path} is not valid JSON ({e}): fix it by hand first")
    if not isinstance(found, dict):
        raise ValueError(f"{path} must hold a JSON object: fix it by hand first")
    return found


def read_config(project):
    """A project's file: what it holds now ({} without one), and where it is."""
    path = config_file(project)
    return declared(read_json(path), path)


def group_of(project):
    """The group a project's file names; "" when it cannot be read or names none."""
    return project_config.project_group(os.environ, project)


def groups():
    """The project groups this machine's settings define."""
    try:
        return scopes.groups(read_json(scopes.system_file(os.environ)), str(scopes.system_file(os.environ)))
    except Die as e:
        raise ValueError(str(e)) from None


def session_role(role, resumed=False):
    """The role a session takes: `role`, else the first there is; "" for none. Every project can be
    started as every role. A resumed run keeps the one it ran as, whatever the roles are now."""
    if resumed:
        return role or ""
    try:
        return scopes.pick_role(os.environ, scopes.load_roles(os.environ), role or "")
    except Die as e:
        raise ValueError(str(e)) from None


def _roles():
    try:
        return scopes.load_roles(os.environ)
    except Die as e:
        raise ValueError(str(e)) from None


def check_config(config, scope="project"):
    """What run.sh would refuse, refused before it lands in the file (it reads the rest itself):
    `config` is a file of `scope` (scopes.py), a project's or the machine's."""
    if not isinstance(config, dict):
        raise ValueError("the configuration must be a JSON object")
    if scope == "project" and (group := config.get("group")) not in (there := groups()):
        raise ValueError(f".group must name one of the project groups ({', '.join(there) or 'none yet'}:"
                         f" made in the sandbox's settings), not {group!r}")
    if scope == "system":
        try:
            scopes.groups(config, "the sandbox's settings")
            project_config.check_profiles(config, "the sandbox's settings")
        except Die as e:
            raise ValueError(str(e)) from None
    plugins = config.get("plugins", {})
    by_settings = {p["name"] for p in plugin_manifests() if p["enabledBy"] == "settings"}
    if not isinstance(plugins, dict):
        raise ValueError(".plugins must be an object keyed by plugin name")
    for name, section in plugins.items():
        if not isinstance(section, dict):
            raise ValueError(f".plugins[\"{name}\"] must be an object")
        if section.get("enabled", True) not in (True, False, 0, 1):
            raise ValueError(f".plugins[\"{name}\"].enabled must be true or false")
        if "enabled" in section and name in by_settings:
            raise ValueError(f".plugins[\"{name}\"].enabled: {name} has no switch; it runs once any of its settings is set")
    agents = config.get("agents", {})
    if not isinstance(agents, dict) or not all(isinstance(v, dict) for v in agents.values()):
        raise ValueError(".agents must be an object of objects keyed by agent name")
    if wrong := scopes.misplaced(config, scope, manifest_owners()):
        raise ValueError("; ".join(wrong))
    # What the kernel, the agents and the plugins declare is checked against its declared type;
    # anything else is left to run.sh and the plugins.
    owners = [((), config, kernel_manifest()["settings"])]
    owners += [(("agents", a["name"]), agents.get(a["name"], {}), a["settings"]) for a in agent_manifests()]
    owners += [(("plugins", p["name"]), plugins.get(p["name"], {}), p["settings"]) for p in plugin_manifests()]
    for where, section, settings in owners:
        for spec in settings:
            if spec.get("choicesOf"):  # one of the choices its sibling's value has (a group's agent's profiles)
                of = next((s for s in settings if s.get("key") == spec["choicesOf"]), {})
                spec = {**spec, "choices": spec["choicesBy"].get(section.get(spec["choicesOf"], of.get("default")), [])}
            if "key" in spec and spec["key"] in section:
                path = (f'.{where[0]}["{where[1]}"]' if where else "") + f'.{spec["key"]}'
                check_setting(spec, section[spec["key"]], path)


def check_setting(spec, value, where, listed=False):
    """One value against the type its owner declared for it (see ARCHITECTURE.md, "Declaring settings");
    `listed`: it is an item of a list."""
    kind = spec.get("type", "string")
    if value is None:
        raise ValueError(f"{where} must not be null: leave it out instead")
    if spec.get("authTypes") and value not in spec.get("choices", []):  # an authentication (offered())
        raise ValueError(f"{where}: no {' or '.join(spec['authTypes'])} called '{value}' in "
                         f"{auth.auth_file(os.environ)} (there: {', '.join(spec['choices']) or 'none'})")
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
            check_setting(spec.get("items", {"type": "string"}), item, f"{where}[{i}]", listed=True)
        if spec.get("kinds"):  # {kind, auth} entries (token-auth's tokens): one per kind, of its type
            kinds = {k: {} for k in spec["kinds"]}
            project_config.kind_entries({"kinds": kinds}, value, where)
            entries = auth.load(os.environ)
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
    elif kind == "role":  # a role's name: one roles.json holds (WEB-185); in a list, whether there is one the run that names it checks
        ok = isinstance(value, str) and bool(scopes.ROLE_NAME.fullmatch(value))
        if ok and not listed and value not in (there := list(_roles())):
            raise ValueError(f"{where}: no role '{value}' in {scopes.roles_file(os.environ)}"
                             f" (there: {', '.join(there) or 'none'})")
    elif kind == "object":
        if not isinstance(value, dict):
            raise ValueError(f"{where} must be an object")
        for field in spec.get("fields", []):
            if not shown(field, value, spec["fields"]):
                continue
            key = field["key"]
            if key in value:
                check_setting(field, value[key], f"{where}.{key}")
            elif field.get("required"):
                raise ValueError(f"{where}.{key} is required")
        return
    else:  # json: anything JSON holds
        ok = True
    if not ok:
        raise ValueError(f"{where} is not a valid {kind}" + (
            f" (one of {', '.join(map(str, spec['choices']))})" if kind == "enum" else
            f" (each value one of {', '.join(map(str, spec['choices']))})" if kind == "map" and spec.get("choices") else ""))


def shown(field, siblings, fields):
    """Whether a field applies, given the object it sits in: its `when` names the values a sibling
    must have, that sibling's declared default while it is unset."""
    for key, allowed in field.get("when", {}).items():
        default = next((f.get("default") for f in fields if f.get("key") == key), None)
        if siblings.get(key, default) not in allowed:
            return False
    return True


def write_config(project, config):
    """Replaces the project's file in one step, so run.sh never reads half a file."""
    check_config(config)
    storage.write_json(config_file(project), config)


def add_project(name, repo, group):
    """A new project: its file, naming its group and its repo, or none (an empty repo in the container)."""
    if not isinstance(name, str) or not re.fullmatch(r"\w[\w.-]*", name):
        raise ValueError("a project's name is letters, digits, '.', '-' and '_', not starting with '.' or '-'")
    if config_file(name).exists():
        raise errors.Conflict(f"there is a project '{name}' already")
    try:
        project_config.check_repo(name, repo)
    except Die as e:
        raise ValueError(str(e)) from None
    config = {"group": group} | ({} if repo is None or (isinstance(repo, str) and not repo.strip())
                                 else {"plugins": {"git-workspace": {"repo": repo}}})
    check_config(config)
    storage.write_json(config_file(name), config)


def delete_project(name):
    """A project's file goes; refused while a session of it is listed, which would be left without one."""
    with state.lock:
        if any(s.project == name for s in state.sessions.values()):
            raise errors.Conflict(f"'{name}' still has sessions: delete them first")
    config_file(name).unlink()
    state.described.pop(name, None)
