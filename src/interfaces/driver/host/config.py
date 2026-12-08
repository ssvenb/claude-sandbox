"""Per-project configuration: a project's file, ~/.config/claude-sandbox/projects/<name>.json
(`run.sh --project <name>`), the one place a project, its agent and its plugins are configured.

The file names the repo the agent works on (git-workspace's "repo", which every stage gets as
REPO_URL: a git URL, never cloned on the host) and how it wants to be
sandboxed; the sandbox's own directory contributes nothing, and neither do your shell's exports
nor any .env file. Each setting sits with its owner,
under the key it declares: the sandbox's own at the top, an agent's under "agents", a plugin's
(and whether it is enabled) under "plugins".

    ~/.config/claude-sandbox/projects/my-app.json
    {
      "agent": "copilot",
      "agents": { "claude": { "effort": "high" } },
      "plugins": {
        "upstream-proxy": { "routes": [ ... ] },
        "git-workspace": { "repo": "~/code/my-app", "baseBranch": "trunk" }
      }
    }

A setting the stages read as a variable also declares that variable's name ("env"): run.sh hands
the stages its value under that name, so the plugins' scripts read $BASE_BRANCH, while nothing
of the kind is taken from your environment. A list of {kind, auth} entries
declares "kinds" instead (token-auth's tokens): one variable per kind, holding the name of the
authentication its entry names, whose fields fill that kind's variables (auth.py), as an "auth"
setting of its own would. `run.sh --set NAME=VALUE`, by those
names, sets one for a single run.

The file and every key in it are optional. Nothing here is passed to the container — a plugin
decides what, if anything, crosses over.
"""
from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from interfaces.agent.host.agents import agent_root
from interfaces.plugin.host.plugins import plugin_root
from common.host import Die

from . import scopes

KERNEL = Path(__file__).resolve().parent / "kernel.json"  # the sandbox's own settings

def _or(value, default):
    """jq's `value // default`: only null and false fall through."""
    return default if value is None or value is False else value


def tostring(value) -> str:
    """A JSON scalar as jq's tostring spells it, which is how the shell side reads them."""
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e17:
        return str(int(value))
    if isinstance(value, (int, float)):
        return repr(value)
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


@dataclass
class Project:
    """The project's file, if any, its checkout on this machine, and the role the run takes."""
    cwd: str
    config_file: str
    config: dict | None = None             # the run's configuration: the project's file, its group's, the system's, its role's for the group
    own: bool = False                      # whether there is a project's file
    group: str = ""                        # its project group ("": none: a directory run.sh is started in)
    role: str = ""                         # the role it runs as ("": none)
    briefing: str = ""                     # that role's briefing

    def plugin_setting(self, plugin: str, key: str) -> str:
        """One scalar of a plugin's section, "" when unset — as project_plugin_setting reads it."""
        section = _or(_or((self.config or {}).get("plugins"), {}).get(plugin), {})
        if not isinstance(section, dict):
            raise Die(f"Project config '{self.config_file}': .plugins[\"{plugin}\"] must be an object.")
        value = section.get(key)
        return "" if value is None else tostring(value)


def _check_shape(config, where: str) -> None:
    if not isinstance(_or(config.get("plugins"), {}), dict):
        raise Die(f"{where}: .plugins must be an object keyed by plugin name.")
    if not isinstance(_or(config.get("agents"), {}), dict) \
            or not all(isinstance(v, dict) for v in _or(config.get("agents"), {}).values()):
        raise Die(f"{where}: .agents must be an object of objects keyed by agent name.")


def _refuse_misplaced(config: dict, scope: str, where: str, owners) -> None:
    wrong = scopes.misplaced(config, scope, owners)
    if wrong:
        raise Die(f"{where}: " + "; ".join(wrong) + ". Move them there (the web UI's settings do).")


def load_project(env: dict, role: str | None = None, group: str | None = None) -> Project:
    """The run's configuration: the project's file (PROJECT_CONFIG_FILE, which `--project` sets),
    if any, for the checkout at $HOST_CWD, with the role it runs as (`role`, else $SANDBOX_ROLE,
    else the first role) and the sandbox's own settings laid beside it (scopes.py). A project's
    file names its group, one of the system's; that group's settings (who works on the repo) and
    what the role assigns it (its authentication methods) are the run's.

    A run of a project group (`group`, which `--group` sets) has no project's file and no repo:
    its configuration is the system's, the group's and what the role assigns the group, nothing
    else (an orchestrator's, which starts sessions on the group's projects)."""
    project = Project(env.get("HOST_CWD") or ".", "" if group else env.get("PROJECT_CONFIG_FILE") or "")
    owners = declared(env)
    path = Path(project.config_file)
    own = None
    system = scopes.load_system(env)
    where = f"Settings '{scopes.system_file(env)}'"
    _check_shape(system, where)
    _refuse_misplaced(system, "system", where, owners)
    groups = scopes.groups(system, where)
    if project.config_file and path.is_file():
        where = f"Project config '{project.config_file}'"
        try:
            own = json.loads(path.read_text())
        except (ValueError, UnicodeDecodeError):
            own = None
        if not isinstance(own, dict):
            raise Die(f"{where} must be a JSON object.")
        _check_shape(own, where)
        _refuse_misplaced(own, "project", where, owners)
        if own.get("group") not in groups:
            raise Die(f"{where}: .group must name one of the project groups in {scopes.system_file(env)}"
                      f" (there: {', '.join(groups) or 'none'}).")
        project.own = True
        project.group = own["group"]
    elif group:
        if group not in groups:
            raise Die(f"No project group '{group}' in {scopes.system_file(env)} (there: {', '.join(groups) or 'none'}).")
        project.group = group
    roles = scopes.load_roles(env)
    project.role = scopes.pick_role(env, roles, role or env.get("SANDBOX_ROLE") or "")
    parts = {"project": own or {}, "group": {}, "role": {}, "system": system}
    if project.group:
        parts["group"] = scopes.load_group(env, project.group)
        at = f"Group '{project.group}' settings '{scopes.group_file(env, project.group)}'"
        _check_shape(parts["group"], at)
        _refuse_misplaced(parts["group"], "group", at, owners)
    if project.role:
        found = roles[project.role]
        where = f"Role '{project.role}' in {scopes.roles_file(env)}"
        if project.group:
            parts["role"] = scopes.role_part(found, project.group, where)
            at = f'{where}, .groupSettings["{project.group}"]'
            _check_shape(parts["role"], at)
            _refuse_misplaced(parts["role"], "role", at, owners)
        briefing = found.get("briefing") or ""
        project.briefing = "\n".join(briefing) if isinstance(briefing, list) else str(briefing)
    if own is not None or project.group or parts["role"] or parts["system"]:
        project.config = scopes.merge(parts, owners)
    return project


def projects_dir(env: dict) -> Path:
    """Where the projects' files are: a <name>.json each."""
    return Path(env.get("SANDBOX_PROJECTS_DIR") or Path(env.get("HOME") or Path.home()) / ".config/claude-sandbox/projects")


def project_names(directory) -> list[str]:
    """The configured projects: every <name>.json in the directory."""
    return sorted(p.stem for p in Path(directory).glob("*.json") if not p.name.startswith(".") and p.is_file())


def project_file(env: dict, name: str) -> Path:
    if not name or "/" in name or name.startswith("."):
        raise Die(f"'{name}' is not a project name: one is the name of a file in {projects_dir(env)}, without .json")
    path = projects_dir(env) / f"{name}.json"
    if not path.is_file():
        raise Die(f"No project '{name}': there is no {path}")
    return path


def project_group(env: dict, name: str) -> str:
    """The project group a project's file names: "" for one that names none, or cannot be read."""
    try:
        own = json.loads((projects_dir(env) / f"{name}.json").read_text())
    except (OSError, ValueError, UnicodeDecodeError):
        return ""
    group = own.get("group") if isinstance(own, dict) else None
    return group if isinstance(group, str) else ""


_URL = re.compile(r"[a-z][a-z0-9+.-]*://|[\w.-]+@[\w.-]+:")  # https://…, ssh://…, git@github.com:…


def check_repo(name: str, repo) -> None:
    """Refuses a project's repo that is not a git URL (nothing is cloned on the host: a plugin may
    clone the URL in the container); none (empty) is fine."""
    if repo is None or (isinstance(repo, str) and not repo.strip()):
        return
    if not isinstance(repo, str) or not _URL.match(repo.strip()):
        raise Die(f"Project '{name}': its repo must be a git URL (https://…, ssh://…, git@host:…), or empty for none.")


def repo_url(cwd: str, url: str = "") -> str:
    """REPO_URL, which every stage gets: the git URL the run's repo is cloned from. A checkout on this
    machine's (`cwd`) is its origin, "" while it has none (or `cwd` is no git repository); without a
    checkout, the project's URL (`url`), or "" for a project with no repo."""
    if not cwd:
        return url or ""
    try:
        done = subprocess.run(["git", "-C", cwd, "remote", "get-url", "origin"], capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout.strip() if done.returncode == 0 else ""


ON = {"1", "true", "yes", "on"}


def kinds_of(spec: dict) -> dict:
    """What a list setting of {kind, auth} entries declares for each kind: {kind: {env, fills}}."""
    kinds = spec.get("kinds")
    return kinds if isinstance(kinds, dict) else {}


def expand_kinds(settings: list) -> list:
    """The settings, and after each one that declares kinds an "auth" setting per kind: an entry of
    that type alone, named by the kind's variable, filling the kind's variables."""
    out = []
    for spec in settings:
        out.append(spec)
        for kind, declared in kinds_of(spec).items():
            out.append({"type": "auth", "auth": kind, "env": declared.get("env"), "fills": declared.get("fills") or {},
                        "label": f"{spec.get('label') or spec.get('key')} ({kind})"})
    return out


def kind_entries(spec: dict, value, where: str) -> dict:
    """A kinds setting's value, checked: {kind: authentication name}, one entry per kind at most.
    ValueError says what is wrong."""
    kinds = kinds_of(spec)
    if not isinstance(value, list):
        raise ValueError(f"{where} must be a list of {{kind, auth}} entries")
    found = {}
    for i, item in enumerate(value):
        at = f"{where}[{i}]"
        if not isinstance(item, dict):
            raise ValueError(f"{at} must be an object with a kind and an auth")
        kind, name = item.get("kind"), item.get("auth")
        if kind not in kinds:
            raise ValueError(f"{at}.kind must be one of: {', '.join(kinds)} (got: {kind!r})")
        if not isinstance(name, str) or not name:
            raise ValueError(f"{at}.auth must name one of your {kind} authentications")
        if kind in found:
            raise ValueError(f"{at}: a second {kind} entry; there is one of each kind at most")
        found[kind] = name
    return found


@dataclass
class Owner:
    """The sandbox itself, an agent or a plugin: where its settings sit in a project's file, and
    what it declares."""
    where: tuple            # () for the sandbox's own, ("agents", name), ("plugins", name)
    manifest: dict

    @property
    def settings(self) -> list:
        return [s for s in self.manifest.get("settings") or [] if isinstance(s, dict)]

    def section(self, config: dict) -> dict:
        """Its settings in `config`, {} while it has none."""
        for key in self.where:
            config = config.get(key) if isinstance(config, dict) else None
        return config if isinstance(config, dict) else {}


def _read(path) -> dict | None:
    """A manifest, None when it cannot be read."""
    try:
        found = json.loads(Path(path).read_text())
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    return found if isinstance(found, dict) else None


def kernel(env: dict) -> dict:
    """The sandbox's own manifest (kernel.json), its agent setting's choices the agents shipped:
    every one under the agent root whose manifest can be read."""
    manifest = _read(KERNEL) or {}
    agents = [p.parent.name for p in sorted(agent_root(env).glob("*/agent.json")) if _read(p) is not None]
    settings = [{**s, "choices": agents} if isinstance(s, dict) and s.get("key") == "agent" else s
                for s in manifest.get("settings") or []]
    return {**manifest, "settings": settings} if "settings" in manifest else manifest


def declared(env: dict) -> list[Owner]:
    """The sandbox, every agent and every plugin, with what each declares. A manifest that cannot
    be read declares nothing here; discovering the plugins says what is wrong with it."""
    return ([Owner((), kernel(env))]
            + [Owner(("agents", p.parent.name), _read(p) or {}) for p in sorted(agent_root(env).glob("*/agent.json"))]
            + [Owner(("plugins", p.parent.name), _read(p) or {}) for p in sorted(plugin_root(env).glob("*/plugin.json"))])


def owned_names(owners: list[Owner]) -> set[str]:
    """Every variable the stages read a setting from: the declared ones, what an authentication
    fills, what a plugin requires."""
    names = set()
    for o in owners:
        names.update(o.manifest.get("requiredEnv") or [])
        for spec in expand_kinds(o.settings):
            names.update(filter(None, [spec.get("env"), *(spec.get("fills") or {}).values()]))
    return names


def without_settings(environ: dict, owners: list[Owner]) -> dict:
    """Your environment, less every name a setting is read from: the project's file is the only
    place they are set."""
    owned = owned_names(owners)
    return {k: v for k, v in environ.items() if k not in owned}


def env_value(spec: dict, value) -> str:
    """A setting's value as its variable holds it: a switch as 1 or 0."""
    if spec.get("type") == "boolean":
        return "1" if value is True or tostring(value).lower() in ON else "0"
    return tostring(value)


def apply_settings(env: dict, project: Project, sets: dict | None = None) -> list[str]:
    """Lays the project's settings over `env`, in place, as the variables the stages read them
    from, then this run's --set ones, before the agent and the plugins are resolved. Where each
    came from, sorted."""
    owners = declared(env)
    config = project.config or {}
    applied = []
    for owner in owners:
        section = owner.section(config)
        for spec in owner.settings:
            if spec.get("env") and spec.get("key") in section:
                env[spec["env"]] = env_value(spec, section[spec["key"]])
                applied.append(".".join([*owner.where, spec["key"]]))
            elif kinds_of(spec) and spec.get("key") in section:
                where = ".".join([*owner.where, spec["key"]])
                try:
                    entries = kind_entries(spec, section[spec["key"]], "." + where)
                except ValueError as e:
                    raise Die(f"Project config '{project.config_file}': {e}") from None
                for kind, name in entries.items():
                    env[kinds_of(spec)[kind]["env"]] = name
                applied.append(where)
    # A project of the group with no such flow keeps its repo's default branch (roleTargetBranch off).
    if env.get("ROLE_TARGET_BRANCH") == "0":
        env.pop("TARGET_BRANCH", None)
    owned = owned_names(owners)
    for key, value in (sets or {}).items():
        if key not in owned:
            raise Die(f"--set {key}: not a sandbox setting.")
        env[key] = value
        applied.append(key)
    return sorted(applied)
