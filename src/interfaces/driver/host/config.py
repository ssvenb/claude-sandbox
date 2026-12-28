"""Per-project configuration: a project's file, ~/.config/claude-sandbox/projects/<name>.json
(`run.sh --project <name>`), the one place a project and its plugins are configured.

The file names its project group (required) and the repo the agent works on (its "repo", the
sandbox's own setting, which every stage gets as REPO_URL: a git URL, never cloned on the host) and how it wants
to be sandboxed; the sandbox's own directory contributes nothing, and neither do your shell's
exports nor any .env file. Each setting sits with its owner,
under the key it declares: the sandbox's own at the top, an agent's under "agents", a plugin's
(and whether it is enabled) under "plugins".

    ~/.config/claude-sandbox/projects/my-app.json
    {
      "group": "work",
      "repo": "https://github.com/me/my-app.git",
      "plugins": {
        "<plugin>": { "enabled": true, "<setting>": "..." }
      }
    }

Which agent runs, and with which of its profiles, is the project group's ("agent",
"agentProfile"); a profile (its token, version) is this machine's, in the sandbox's settings under
.agents["<agent>"].profiles. The run's profile is laid into its configuration where each of its
settings is declared, as if it had been set there. The model and the reasoning effort are the
role's, per project group ("model", "effort" at the top of its part), for an agent that takes them
(its manifest's "takes").

A setting the stages read as a variable also declares that variable's name ("env"): run.sh hands
the stages its value under that name, so the plugins' scripts read it there, while nothing
of the kind is taken from your environment. A list of {kind, auth} entries
declares "kinds" instead: one variable per kind, holding the name of the
authentication its entry names, whose fields fill that kind's variables (auth.py), as an "auth"
setting of its own would. `run.sh --set NAME=VALUE`, by those
names, sets one for a single run.

Every key of the file but "group" is optional. Nothing here is passed to the container — a plugin
decides what, if anything, crosses over.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from interfaces.agent.host.agents import agent_root
from interfaces.plugin.host.plugins import host_files, plugin_root
from common.host import Die

from . import kept, scopes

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
    """The project's file, if any, and the role the run takes."""
    config_file: str
    config: dict | None = None             # the run's configuration: the project's file, its group's, the system's, its role's for the group, its agent's profile
    own: bool = False                      # whether there is a project's file
    group: str = ""                        # its project group ("": none)
    role: str = ""                         # the role it runs as ("": none)
    briefing: str = ""                     # that role's briefing
    demo: bool = False                     # whether that role's runs get a demo (its `demo`; off by default)
    agent: str = field(default_factory=lambda: default_agent())  # the agent it runs (its group's)
    profile: str = ""                      # the agent's profile it runs with ("": none, the settings' defaults)
    without_role: bool = False             # the project's configuration without a role (its view's, POLL-04), not a run's

    def takes(self, spec: dict) -> bool:
        """Whether a list setting declaring kinds counts in this configuration (AUTH-18): one marked
        `withoutRole` only without a role, any other only in a run (with
        its role's), so a run never takes the first and a view never the second."""
        return bool(spec.get("withoutRole")) == self.without_role

    def plugin_setting(self, plugin: str, key: str) -> str:
        """One scalar of a plugin's section, "" when unset, as jq's tostring spells it."""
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


def load_project(env: dict, role: str | None = None, group: str | None = None, pinned: dict | None = None,
                 chat: bool = True, without_role: bool = False) -> Project:
    """The run's configuration: the project's file (PROJECT_CONFIG_FILE, which `--project` sets),
    if any, with the role it runs as (`role`, else $SANDBOX_ROLE, else the first role) and the
    sandbox's own settings laid beside it (scopes.py). A project's file names its group, one of the
    system's; that group's settings (which agent runs, with which profile; who works on the repo)
    and what the role assigns it (its authentication methods) are the run's, and so is the agent's
    profile, laid in where its settings are declared. `pinned` ({"agent", "profile", "model",
    "effort", "picked"}: a resumed run's) is the agent, profile, model and effort the run started
    with, whatever the group and the role name by then. What was picked in its composer since
    ("picked") wins (lay_pinned); `chat` says whether the run is resumed behind its chat bridge.

    A run of a project group (`group`, which `--group` sets) has no project's file and no repo:
    its configuration is the system's, the group's and what the role assigns the group, nothing
    else (an orchestrator's, which starts sessions on the group's projects).

    `without_role`: the project's configuration without a role (its view's, POLL-04): the system's,
    the group's and the project's settings alone, no role taken, whatever `role` says."""
    project = Project("" if group else env.get("PROJECT_CONFIG_FILE") or "", without_role=without_role)
    owners = declared(env)
    path = Path(project.config_file)
    own = None
    system = scopes.load_system(env)
    where = f"Settings '{scopes.system_file(env)}'"
    _check_shape(system, where)
    _refuse_misplaced(system, "system", where, owners)
    groups = scopes.groups(system, where)
    check_profiles(system, where)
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
    roles = {} if without_role else scopes.load_roles(env)  # without a role, the roles' file is no matter (POLL-04)
    project.role = "" if without_role else scopes.pick_role(env, roles, role or env.get("SANDBOX_ROLE") or "")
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
        if found.get("demo") is not None and not isinstance(found["demo"], bool):
            raise Die(f"{where}: .demo must be true or false (got: {json.dumps(found['demo'])}).")
        project.demo = found.get("demo") is True
        project.briefing = "\n".join(briefing) if isinstance(briefing, list) else str(briefing)
    if own is not None or project.group or parts["role"] or parts["system"]:
        project.config = scopes.merge(parts, owners)
    lay_profile(env, project, system, owners, pinned)
    lay_pinned(env, project, pinned, owners, chat)
    check_agent_takes(env, project, owners)
    return project


def load_group_agent(env: dict, group: str) -> Project:
    """A project group's agent and the profile it runs with, laid into what this machine's settings
    and the group's set: no project, no role. What its runs authenticate with, for listing the
    agent's models (agents.models)."""
    owners = declared(env)
    system = scopes.load_system(env)
    where = f"Settings '{scopes.system_file(env)}'"
    _check_shape(system, where)
    if group not in scopes.groups(system, where):
        raise Die(f"No project group '{group}' in {scopes.system_file(env)}.")
    check_profiles(system, where)
    part = scopes.load_group(env, group)
    _check_shape(part, f"Group '{group}' settings '{scopes.group_file(env, group)}'")
    project = Project("", group=group)
    project.config = scopes.merge({"system": system, "group": part}, owners)
    lay_profile(env, project, system, owners)
    return project


def default_agent() -> str:
    """The agent of a group that names none: the default that the sandbox's own manifest gives its agent setting (SET-48)."""
    return next(s["default"] for s in _read(KERNEL)["settings"] if s.get("key") == "agent")


def group_agent(env: dict, group: str) -> str:
    """The agent a project group's runs take: its settings' "agent", else the sandbox's default (lay_profile's)."""
    try:
        agent = scopes.load_group(env, group).get("agent")
    except Die:
        agent = None
    return agent if isinstance(agent, str) and agent else default_agent()


def agent_takes(env: dict, agent: str) -> list[str]:
    """What of the sandbox's own agent settings (those it declares "agentTakes": model, effort) the
    agent takes, as its manifest's "takes" says: [] for one that says none."""
    found = (_read(agent_root() / agent / "agent.json") or {}).get("takes") if re.fullmatch(r"[\w-]+", agent) else None
    return [k for k in found if isinstance(k, str)] if isinstance(found, list) else []


def taken_settings(owners) -> list[dict]:
    """The sandbox's own settings only an agent that takes them has (model, effort)."""
    sandbox = next((o for o in owners if o.where == ()), None)
    return [s for s in (sandbox.settings if sandbox else []) if s.get("agentTakes") and isinstance(s.get("key"), str)]


def lay_pinned(env: dict, project: Project, pinned: dict | None, owners, chat: bool = True) -> None:
    """A resumed run's model and effort as it last ran with them (SET-75): those it started with
    (none: the agent's default), over what the role sets by now (one the orchestrator started at an
    effort gets that effort again from plan_job.py). What was picked in its composer since wins.

    Behind the chat bridge the model it last ran with (picked, else started on: last_model) reaches
    the agent as a command (plan_job.py), which warns of a model no longer offered and leaves the
    agent on the one it started on — so a chat starts on the role's current model here, else the
    agent's default. On a terminal (not `chat`) there is no such command: a pick the agent
    `takes` is laid here, one that is no value of the setting left out."""
    if not pinned:
        return
    config = project.config = dict(project.config or {})
    picked = pinned.get("picked") if isinstance(pinned.get("picked"), dict) else {}
    for spec in taken_settings(owners):
        key = spec["key"]
        last = picked.get(key) if isinstance(picked.get(key), str) and picked[key] else None
        if chat and key == "model" and last_model(pinned):
            continue
        if last and not chat and key in agent_takes(env, project.agent) and fits(spec, last):
            config[key] = last
            continue
        started = pinned.get(key)
        if isinstance(started, str) and started:
            config[key] = started
        else:
            config.pop(key, None)


def last_model(pinned: dict | None) -> str | None:
    """The model a resumed run last ran with, to tell its chat bridge (SET-75): the one last
    picked in its composer, else the one it started on; None for the agent's default (or none kept)."""
    picked = (pinned or {}).get("picked")
    for model in ((picked or {}).get("model") if isinstance(picked, dict) else None, (pinned or {}).get("model")):
        if isinstance(model, str) and model and _fair("model", model):
            return model
    return None


def fits(spec: dict, value) -> bool:
    """Whether `value` is of the setting's kind: one of its choices, matching its pattern."""
    choices = spec.get("choices")
    if isinstance(choices, list) and value not in choices:
        return False
    return not spec.get("pattern") or (isinstance(value, str) and bool(re.fullmatch(spec["pattern"], value)))


def check_agent_takes(env: dict, project: Project, owners) -> None:
    """Refuses the role's model or effort for an agent that takes none, or one that is not of the
    setting's kind (an effort not one of the levels), naming the setting and what it may be."""
    config = project.config or {}
    takes = agent_takes(env, project.agent)
    where = f"Role '{project.role}' in {scopes.roles_file(env)}, .groupSettings[\"{project.group}\"]"
    for spec in taken_settings(owners):
        key = spec["key"]
        if key not in config:
            continue
        value = config[key]
        if key not in takes:
            raise Die(f"{where}: .{key} is set, but the {project.agent} agent takes no {key}"
                      f" (it takes: {', '.join(takes) or 'neither model nor effort'}): take it out there.")
        choices = spec.get("choices")
        if isinstance(choices, list) and value not in choices:
            raise Die(f"{where}: .{key} must be one of: {', '.join(map(str, choices))} (got: {tostring(value)}).")
        if spec.get("pattern") and not (isinstance(value, str) and re.fullmatch(spec["pattern"], value)):
            raise Die(f"{where}: .{key} is not a {key} name (got: {tostring(value)}).")


# A run's record (kept.run) keeps the agent, the profile, the model and the effort it started with ({"agent",
# "profile", "model", "effort"}, "" for none), the day it was created ("created", yyyymmdd), its own branch's
# name ("branch", SET-78), and the model and effort last picked in its composer ("picked": {"model"?, "effort"?}),
# for its resumption to take them again: until the run is gone for good (agents.forget_run). DELETING marks that
# of a run being deleted for good: no resume takes it (SVC-70).
DELETING = "deleting"


def resumable(run_id: str, rec: dict | None) -> dict:
    """The record `rec` of a run as its resume takes it, {} for none; refused where the run is being deleted for good."""
    not_deleting(run_id, rec or {})
    return rec or {}


def not_deleting(run_id: str, rec: dict) -> None:
    """SVC-70: a run whose deletion for good has begun is not resumed: some service may have removed its part already."""
    if rec.get(DELETING):
        raise Die(f"Run {run_id} is being deleted for good and cannot be resumed: start a new run instead.")


def pinned_of(rec: dict) -> dict | None:
    """The agent, profile, model and effort a run started with, and what was picked since, as its record has them; None for
    one that kept none."""
    return rec if isinstance(rec.get("agent"), str) and isinstance(rec.get("profile"), str) else None


def read_picked(env: dict, run_id: str) -> dict:
    """picked_of() a run's record."""
    return picked_of(resumable(run_id, kept.run(env, run_id)))


def picked_of(rec: dict) -> dict:
    """The model and the effort last picked in a run's composer ({"model"?, "effort"?}): {} for none;
    one that is no name (the file edited by hand) left out."""
    found = rec.get("picked")
    return {k: v for k, v in found.items() if _fair(k, v)} if isinstance(found, dict) else {}


def _fair(key, value) -> bool:
    try:
        check_pick(key, value)
    except ValueError:
        return False
    return True


PICKS = ("model", "effort")  # what a composer picks for its session alone


def check_pick(key: str, value) -> None:
    """Refuses (ValueError) what is no model's id or effort's name as the session daemon takes them
    when the run is resumed."""
    from interfaces.service.host.sandbox import EFFORT, MODEL
    if key not in PICKS or not isinstance(value, str) or not (MODEL if key == "model" else EFFORT).fullmatch(value):
        raise ValueError(f"a pick is a model's id or an effort's name (got: {key} {value!r})")


def pick(env: dict, run_id: str, key: str, value: str) -> None:
    """Keeps a model or an effort picked in the run's composer, for its resumption (SET-75): beside
    what it started with, never in roles.json."""
    check_pick(key, value)

    def change(rec):
        rec = rec or {}
        return {**rec, "picked": {**(rec["picked"] if isinstance(rec.get("picked"), dict) else {}), key: value}}
    kept.change_run(env, run_id, change)


def own_branch(env: dict, run_id: str, agent) -> str:
    """A new run's own branch name (SET-78): `<prefix>/<yyyymmdd>-<RUN_ID>`, the day its RUN_DATE
    (UTC), the prefix its group's branchPrefix (BRANCH_PREFIX), else the agent manifest's, else the
    agent's directory name (SET-23)."""
    prefix = env.get("BRANCH_PREFIX") or str((agent.manifest.get("git") or {}).get("branchPrefix") or "") or agent.name
    return f"{prefix}/{env['RUN_DATE']}-{run_id}"


def kept_branch(env: dict, run_id: str) -> str:
    """branch_of() a run's record."""
    return branch_of(resumable(run_id, kept.run(env, run_id)))


def branch_of(rec: dict) -> str:
    """The own branch name a run kept when it was created (SET-79): "" for one that kept none."""
    return rec["branch"] if isinstance(rec.get("branch"), str) else ""


def new_record(env: dict, project: Project, branch: str = "", on: dict | None = None, record: dict | None = None) -> dict:
    """What a new run's record keeps (pin): the agent, the profile, the model and the effort it starts with,
    the day it is created (its RUN_DATE), its own branch's name (`branch`, SET-78), the project and
    the branch a project group's run was started on (`on`), and `record`: the run's project, the branch it works on, its role, its
    parent run (SET-82, SET-83) and when it was started (SET-87)."""
    config = project.config or {}
    taken = {s["key"]: tostring(config[s["key"]]) if s["key"] in config else "" for s in taken_settings(declared(env))}
    return {"agent": project.agent, "profile": project.profile, **taken,
            **({"created": env["RUN_DATE"]} if env.get("RUN_DATE") else {}),
            **({"branch": branch} if branch else {}), **({"on": on} if on else {}), **(record or {})}


def pin(env: dict, run_id: str, kept_: dict) -> None:
    """A new run's record: what new_record() said, with what its composer picked meanwhile and the ids it has on the services, if any."""
    def change(rec):
        found, services = picked_of(rec or {}), _services(rec or {})
        return {**({"picked": found} if found else {}), **({"services": services} if services else {}), **kept_}
    kept.change_run(env, run_id, change)


def service_runs(env: dict, run_id: str) -> list[str]:
    """The ids on the services (its RUN_ID and its key's digest: credentials.service_run) a run of
    this RUN_ID was opened with there (keep_service_run): [] for none."""
    return _services(kept.run(env, run_id) or {})


def _services(rec: dict) -> list[str]:
    found = rec.get("services")
    return [s for s in found if isinstance(s, str)] if isinstance(found, list) else []


def keep_service_run(env: dict, run_id: str, service_run: str) -> None:
    """Keeps the run's id on the services beside what it started with (its record), once it opened
    there, for the drivers' delete path to tell each service the run is deleted for good with that
    very id (forget_run, SVC-36): two runs of one RUN_ID from two directories are two runs there.
    The one opened last is the last of them."""
    def change(rec):
        ids = _services(rec or {})
        return None if ids[-1:] == [service_run] else {**(rec or {}), "services": [*(i for i in ids if i != service_run), service_run]}
    kept.change_run(env, run_id, change)


PROFILE_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")
# What a profile once held and a role sets now: still in a profile, ignored (SET-62).
LEFT_IN_PROFILES = ("model", "effort")


def profiles_of(system: dict, agent: str) -> list:
    """An agent's profiles, as the system's settings list them: [] without any."""
    found = _or((_or(system.get("agents"), {}).get(agent) or {}).get("profiles"), [])
    return found if isinstance(found, list) else []


def check_profiles(system: dict, where: str) -> None:
    """Refuses the agents' profiles unless each is an object named 1 to 64 letters, digits, '-' or
    '_', the name once per agent."""
    for agent, section in _or(system.get("agents"), {}).items():
        found = section.get("profiles") if isinstance(section, dict) else None
        if found is None:
            continue
        at = f'{where}: .agents["{agent}"].profiles'
        if not isinstance(found, list) or not all(isinstance(p, dict) for p in found):
            raise Die(f"{at} must be a list of profiles, each an object.")
        seen = set()
        for i, profile in enumerate(found):
            name = profile.get("name")
            if not isinstance(name, str) or not PROFILE_NAME.fullmatch(name):
                raise Die(f"{at}[{i}].name must be 1 to 64 letters, digits, '-' or '_' (got: {name!r}).")
            if name in seen:
                raise Die(f"{at}: a second profile named '{name}'; a name is once per agent.")
            seen.add(name)


def lay_profile(env: dict, project: Project, system: dict, owners, pinned: dict | None = None) -> None:
    """Picks the run's agent (the group's "agent", else the default) and its profile (the group's
    "agentProfile"; none where it names none), or the `pinned` ones, and lays the
    profile's settings into the run's configuration where each is declared: the sandbox's own
    (agentVersion) at the top, the agent's in its section. A model or an effort a profile still
    holds (profiles once set them) is ignored, without a word."""
    config = project.config or {}
    if pinned:
        agent, wanted = pinned.get("agent") or default_agent(), pinned.get("profile") or ""
    else:
        agent, wanted = config.get("agent") or default_agent(), config.get("agentProfile") or ""
    if not isinstance(agent, str) or not isinstance(wanted, str):
        raise Die(f"Group '{project.group}': .agent and .agentProfile must be names.")
    profiles = profiles_of(system, agent)
    names = [p["name"] for p in profiles]
    if wanted and wanted not in names:
        whose = "The run was started with" if pinned else f"Group '{project.group}' names"
        raise Die(f"{whose} the profile '{wanted}' of the {agent} agent, which has none of that name"
                  f" in {scopes.system_file(env)} (its profiles: {', '.join(names) or 'none'}).")
    profile = next((p for p in profiles if p["name"] == wanted), {})
    project.agent, project.profile = agent, profile.get("name", "")
    if not profile and not pinned:
        return
    config = project.config = {**config, **({"agent": agent} if pinned else {})}
    by = {o.where: o for o in owners}
    for key, value in profile.items():
        if key in ("name", *LEFT_IN_PROFILES):
            continue
        for where in ((), ("agents", agent)):
            owner = by.get(where)
            if owner and scopes.scope_of(owner, key) == "profile" and any(s.get("key") == key for s in owner.settings):
                section = config
                for k in where:
                    section = section.setdefault(k, {})
                section[key] = value
                break
        else:
            raise Die(f'{scopes.system_file(env)}: the {agent} agent\'s profile \'{profile["name"]}\' holds {key},'
                      " which is no setting of a profile (they are: its token, its version).")


def projects_dir(env: dict) -> Path:
    """Where the projects' files are: a <name>.json each, projects/ in the settings directory (CFG-01)."""
    return scopes.settings_dir(env) / "projects"


def project_names(directory) -> list[str]:
    """The configured projects: every <name>.json in the directory."""
    return sorted(p.stem for p in Path(directory).glob("*.json") if not p.name.startswith(".") and p.is_file())


def project_file(env: dict, name: str) -> Path:
    path = projects_dir(env) / f"{name}.json"
    if not name or "/" in name or name.startswith("."):  # CFG-21: never a file of another directory, nor a hidden one
        raise Die(f"No project '{name}': there is no {path} (a project's name is that of a file in {projects_dir(env)},"
                  " without .json, neither empty nor holding '/' nor starting with '.')")
    if not path.is_file():
        raise Die(f"No project '{name}': there is no {path}" + (f" but a link that leads to no file here: {scopes.SEEN}" if path.is_symlink() else ""))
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


def lenient_kind_entries(spec: dict, value, where: str) -> dict:
    """kind_entries of the entries that are well formed, skipping the others."""
    found = {}
    for i, item in enumerate(value if isinstance(value, list) else []):
        try:
            one = kind_entries(spec, [item], f"{where}[{i}]")
        except ValueError:
            continue
        for kind, name in one.items():
            found.setdefault(kind, name)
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
    agents = [p.parent.name for p in sorted(agent_root().glob("*/agent.json")) if _read(p) is not None]
    settings = [{**s, "choices": agents} if isinstance(s, dict) and s.get("key") == "agent" else s
                for s in manifest.get("settings") or []]
    return {**manifest, "settings": settings} if "settings" in manifest else manifest


def with_profiles(manifest: dict, sandbox: dict) -> dict:
    """An agent's manifest with its "profiles" setting (of this machine's settings): a list of
    profiles, each a name and what the sandbox (`sandbox`, its manifest) and the agent declare of
    scope "profile", which the run's group picks one of."""
    fields = [s for m in (sandbox, manifest) for s in m.get("settings") or []
              if isinstance(s, dict) and s.get("scope") == "profile"]
    name = {"key": "name", "type": "string", "required": True, "pattern": PROFILE_NAME.pattern, "label": "Name",
            "description": "What a project group picks it by: 1 to 64 letters, digits, '-' or '_'."}
    profiles = {"key": "profiles", "scope": "system", "type": "list", "label": "Profiles",
                "description": "What the agent runs with, a profile each: the token, the version."
                               " A project group picks one by name; one that names none runs without a profile, on the"
                               " defaults and this machine's login.",
                "items": {"type": "object", "title": "name", "fields": [name, *fields]}}
    return {**manifest, "settings": [*(manifest.get("settings") or []), profiles]}


def declared(env: dict) -> list[Owner]:
    """The sandbox, every agent and every plugin, with what each declares. A manifest that cannot
    be read declares nothing here; discovering the plugins says what is wrong with it."""
    sandbox = kernel(env)
    return ([Owner((), sandbox)]
            + [Owner(("agents", p.parent.name), with_profiles(_read(p) or {}, sandbox)) for p in sorted(agent_root().glob("*/agent.json"))]
            + [Owner(("plugins", p.parent.name), _read(p) or {}) for p in sorted(plugin_root().glob("*/plugin.json"))])


def host_files_of(types=None) -> list[dict]:
    """The host files the core declares (kernel.json) for authentications of these types (USR-11; none given: of any), each {env, default, kind,
    authType}."""
    return [f for f in host_files((_read(KERNEL) or {}).get("hostFiles")) if types is None or f.get("authType") in types]


def user_files(env: dict, manifest: dict) -> list[dict]:
    """USR-17: what the manifest of a run's agent declares in `userFiles`, as this run has it: [{path, kind, writes}], each path as it is written, with no
    link on its way followed, since the agent's code names it so too. ValueError where it is not of that shape."""
    found = []
    for declared in manifest.get("userFiles") or []:
        if not isinstance(declared, dict) or declared.get("kind") not in ("file", "directory") or not isinstance(declared.get("writes", []), list):
            raise ValueError
        path = env.get(declared.get("env") or "") or declared.get("default")
        if path:
            found.append({"path": str(expanded(env, path)), "kind": declared["kind"], "writes": list(declared.get("writes", []))})
    return found


def host_file(env: dict, declared: dict) -> Path:
    """Where a declared host file is (USR-03): its variable's value, else its default, a `~` that begins it HOME."""
    return expanded(env, env.get(declared["env"]) or declared.get("default") or "")


DIRECTORY = re.compile(r"\$\{([A-Z_]+):-([^}]*)\}")  # what a declared place may begin with: a variable's directory, else the one named
GCLOUD = "${CLOUDSDK_CONFIG:-~/.config/gcloud}"  # gcloud's


def gcloud_dir(env: dict) -> Path:
    return expanded(env, GCLOUD)


def expanded(env: dict, path: str) -> Path:
    """A path as it is written: a directory's variable (DIRECTORY) that begins it that one's, then a `~` that does HOME."""
    path = DIRECTORY.sub(lambda m: env.get(m[1]) or m[2], path) if DIRECTORY.match(path) else path
    return Path(env.get("HOME") or Path.home(), path[2:]) if path.startswith("~/") else Path(path)


def owned_names(owners: list[Owner]) -> set[str]:
    """Every variable the stages read a setting from: the declared ones, what an authentication
    fills, what a plugin requires."""
    names = set()
    for o in owners:
        names.update(o.manifest.get("requiredEnv") or [])
        for spec in expand_kinds(o.settings):
            names.update(filter(None, [spec.get("env"), *(spec.get("fills") or {}).values()]))
    return names


def filled_names(owners: list[Owner]) -> set[str]:
    """Every variable an authentication fills (an "auth" setting's or a kind's `fills`)."""
    return {var for o in owners for spec in expand_kinds(o.settings) for var in (spec.get("fills") or {}).values() if var}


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
    from, then this run's --set ones, before the agent and the plugins are resolved. A list of
    {kind, auth} entries fills its kinds' variables only in the configuration it is for
    (Project.takes: a role's in a run, one `withoutRole` in the view). Where each came
    from, sorted."""
    owners = declared(env)
    config = project.config or {}
    applied = []
    for owner in owners:
        section = owner.section(config)
        for spec in owner.settings:
            if spec.get("env") and spec.get("key") in section:
                env[spec["env"]] = env_value(spec, section[spec["key"]])
                applied.append(".".join([*owner.where, spec["key"]]))
            elif kinds_of(spec) and spec.get("key") in section and project.takes(spec):
                where = ".".join([*owner.where, spec["key"]])
                try:
                    entries = kind_entries(spec, section[spec["key"]], "." + where)
                except ValueError as e:
                    if project.without_role:  # the view takes the well-formed entries; the plugin notes the rest
                        entries = lenient_kind_entries(spec, section[spec["key"]], "." + where)
                    else:
                        raise Die(f"Project config '{project.config_file}': {e}") from None
                for kind, name in entries.items():
                    env[kinds_of(spec)[kind]["env"]] = name
                applied.append(where)
    env["AGENT"] = env.get("AGENT") or project.agent  # the default where the group names none (SET-48)
    # A project of the group with no such flow keeps its repo's default branch (roleTargetBranch off).
    if env.get("ROLE_TARGET_BRANCH") == "0":
        env.pop("TARGET_BRANCH", None)
    # Handed only where set: the group's branch prefix (SET-23), and whether the role orchestrates.
    if not env.get("BRANCH_PREFIX", "").strip():
        env.pop("BRANCH_PREFIX", None)
    if env.get("ORCHESTRATES") != "1":
        env.pop("ORCHESTRATES", None)
    owned = owned_names(owners)
    filled = filled_names(owners)
    for key, value in (sets or {}).items():
        if key in filled:  # AUTH-23, AUTH-26: set from the entry alone
            raise Die(f"--set {key}: an authentication fills it; set the authentication setting that names the entry instead.")
        if key not in owned:
            raise Die(f"--set {key}: not a sandbox setting.")
        env[key] = value
        applied.append(key)
    return sorted(applied)
