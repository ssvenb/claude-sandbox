"""The projects: their files (~/.config/claude-sandbox/projects/<name>.json) and what the sandbox, its agents and its plugins
declare, as the page edits it. The files are read and saved by the user's executor, which checks what is saved (USR-19: the driver
interface's `settings`); this server opens none of them.
"""
import json
import os

from domain import errors, state
from infra import paths

from interfaces.driver.host import Die, auth, offered, scopes, settings, suggest
from interfaces.driver.host import config as project_config


def projects():
    """The configured projects' names."""
    return list(grouped())


def grouped():
    """{each configured project: the group its file names, "" for none}."""
    return settings.projects()


def groups():
    """{each project group this machine's settings define: the agent its runs take}, in their order."""
    return settings.groups()


def known():
    """What a setting may name, for the page to offer: this machine's agent profiles, the authentications' names, or why there are none."""
    try:
        system = settings.read("system") or {}
    except ValueError:
        system = {}
    try:
        entries, problem = settings.read("auth")["config"], ""
    except ValueError as e:
        entries, problem = {}, str(e)
    return offered.Known(str(auth.auth_file(os.environ)), system, entries, problem)


def plugin_suggestions(plugin, group, value):
    """What the plugin's `suggest` offers its control; one it does not have is a bad request."""
    try:
        return suggest.suggest(plugin, group, value)
    except suggest.SuggestFailed as e:
        raise ValueError(str(e)) from None


def _events(value):
    """The event names a manifest declares (PLG-68), by source: {} where it declares none; a source
    whose names are not a list, and a name that is not a non-empty string, left out."""
    if not isinstance(value, dict):
        return {}
    return {k: [n for n in v if isinstance(n, str) and n] for k, v in value.items() if isinstance(k, str) and isinstance(v, list)}


def plugin_manifests(there):
    """Every plugin the sandbox ships, as its manifest says, for the page's configuration dialog:
    the settings it declares (`there`: known()), and its section from the example config."""
    try:
        example = json.loads(paths.EXAMPLE.read_text()).get("plugins", {})
    except (OSError, ValueError):
        example = {}
    return [{"name": name, "description": meta.get("description", ""), "scope": meta["scope"],
             "enabledBy": "settings" if meta.get("enabledBy") == "settings" else "switch",
             "requiredAgent": meta.get("requiredAgent"), "example": example.get(name),
             **{k: meta[k] for k in ("title", "section") if isinstance(meta.get(k), str)},
             **({"suggest": True} if isinstance(meta.get("suggest"), str) else {}),
             "events": _events(meta.get("events")), "settings": meta["settings"]} for name, meta in offered.plugins(there)]


def agent_manifests(there):
    """Every agent the sandbox ships, with the settings it declares."""
    return [{"name": name, "description": meta.get("description", ""),
             **{k: meta[k] for k in ("title", "section") if isinstance(meta.get(k), str)},
             "takes": [k for k in meta.get("takes") or [] if isinstance(k, str)],
             "settings": [suggesting(s, name) for s in meta["settings"]]} for name, meta in offered.agents(there)]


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


def kernel_manifest(there):
    """The settings of the sandbox itself, outside any agent or plugin."""
    meta = offered.kernel(there)
    return {"description": meta.get("description", ""), "sections": meta.get("sections", []), "settings": meta["settings"]}


def declared(what, file):
    """A file of settings (a project's, the roles', the machine's) as the page edits it: what it
    holds now ({} without one), where it is, and what the sandbox, its agents and its plugins declare."""
    config, there = settings.read(what), known()
    return {"file": str(file), "exists": config is not None, "config": config or {}, "kernel": kernel_manifest(there),
            "agents": agent_manifests(there), "plugins": plugin_manifests(there)}


def read_config(project):
    return declared(f"project:{project}", scopes.settings_dir(os.environ) / "projects" / f"{project}.json")


def session_role(role, resumed=False):
    """The role a session takes: `role`, else the first there is; "" for none. Every project can be
    started as every role. A resumed run keeps the one it ran as, whatever the roles are now."""
    if resumed:
        return role or ""
    try:
        return scopes.pick_role(os.environ, all_roles(), role or "")
    except Die as e:
        raise ValueError(str(e)) from None


def all_roles():
    """Every role, by name: {} without the file."""
    return settings.read("roles") or {}


def write_config(project, config):
    settings.save(f"project:{project}", config)


def add_project(name, repo, group):
    """A new project: its file, naming its group and its repo, or none (an empty repo in the container)."""
    if name in projects():
        raise errors.Conflict(f"there is a project '{name}' already")
    try:
        project_config.check_repo(name, repo)
    except Die as e:
        raise ValueError(str(e)) from None
    write_config(name, {"group": group} | ({} if repo is None or (isinstance(repo, str) and not repo.strip())
                                           else {"repo": repo}))  # the sandbox's own (CFG-04); no plugin switched on (WEB-293)


def delete_project(name):
    """A project's file goes; refused while a session of it is listed, which would be left without one."""
    with state.lock:
        if any(s.project == name for s in state.sessions.values()):
            raise errors.Conflict(f"'{name}' still has sessions: delete them first")
    settings.remove(f"project:{name}")
    state.described.pop(name, None)
