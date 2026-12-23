"""A run, as any driver asks for one: build and launch a coding-agent sandbox container. Runs on
YOUR machine, where the long-lived credentials stay; the container only ever receives what the
agent and the enabled plugins hand it. Configuration is project-specific: `--project <name>` reads
the project's file, ~/.config/claude-sandbox/projects/<name>.json, which names its group and its
repo (see config.py); `--group <name>` is a project group's run, with no repo, or, with `--project`,
on that project's repo and with its settings (ORC-231). One of them (or
PROJECT_CONFIG_FILE) is required: the directory you launch from is never the repo, and never is the
sandbox's own directory.

This is where the layers are put together: the project's configuration (config.py, scopes.py,
auth.py), which agent and plugins run (the agent and plugin interfaces), their host stages
(stages.py, in the run's job of the sandbox service: SBX-01), and the image and container (the
container program of the sandbox service's, which this process runs: container.py).

A driver uses it in one of two ways:

    run(parse(argv))    the run in this process, on its terminal or pipes (the command line)
    command()           the argv of a process of its own that does the same, taking the same
                        arguments (the web UI: a session outlives the server that started it)

and, without starting anything: remove a run's container (remove), ask whether Docker answers
(docker_ready), ask whether a run would have a demo (demo). What a project's plugins show (its
view) is the polling service's, through views.py, which loads a plugin.py with view_plugin.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import secrets
import shutil
import signal
import sys
import tempfile
import time
from pathlib import Path

from interfaces.agent.host import agents
from interfaces.agent.host.agents import resolve_agent, resolve_version
from interfaces.plugin.host.api import load
from interfaces.plugin.host.plugins import discover, gives_demo, plugin_root, resolve, validate, workspace_mirrors
from common.host import SANDBOX, Die, refuse, say
from interfaces.service.host.client import Error
from interfaces.service.host.sandbox import RunSandbox

from . import BRANCH, RUN_ID, stages
from .container import Container
from .credentials import RunCredentials, service_run
from . import plugin_data, records
from .plugin_data import RunAgent, RunCredentialProxy, RunPluginData
from .delegation import RunDelegation
from .auth import apply_auth
from . import scopes
from .stage import ENDING, Stage, with_python
from .config import (apply_settings, declared, keep_service_run, kept_branch, load_project, check_repo, own_branch, pin, project_file, project_group,
                     project_names, projects_dir, read_pinned, without_settings)
from .scopes import ROLE_NAME

HERE = Path(__file__).resolve().parent
COMPONENT = "sandbox"  # what a run's own refusals name (LOG-03): a plugin's or an agent's name their own

USAGE = ("Usage: {} [--project NAME | --group NAME] [--role ROLE] [--resume <RUN_ID> | --run-id <RUN_ID>] "
         "[--branch BRANCH | --base BRANCH] [--target BRANCH] [--task TEXT] [--chat] [--parent <RUN_ID>] [--set NAME=VALUE]…   (RUN_ID is 6 hex chars)")


class Usage(Exception):
    def __init__(self, message="", code=1):
        super().__init__(message)
        self.code = code


def parse(argv: list[str]) -> dict:
    opts = {"resume": False, "task": "", "chat": False, "run_id": None, "set": {}, "project": None,
            "group": None, "role": "", "branch": "", "base": "", "target": "", "parent": ""}
    i = 0
    while i < len(argv):
        arg = argv[i]
        # --run-id starts a FRESH run under an id the caller picked (the web server does, to know
        # which run a session is before the container says so); --resume re-attaches to one.
        if arg in ("--resume", "--run-id"):
            opts["resume"] = opts["resume"] or arg == "--resume"
            opts["run_id"] = argv[i + 1] if i + 1 < len(argv) else ""
            i += 2
        # Which project: ~/.config/claude-sandbox/projects/<NAME>.json, its settings and its repo.
        elif arg == "--project":
            if i + 1 >= len(argv):
                raise Usage("--project needs the project's name.")
            opts["project"] = argv[i + 1]  # an empty one is no project's: run() says which file it lacks (CFG-21)
            i += 2
        # Or a project group's run: no project, no repo, the group's settings and the role's for it
        # (an orchestrator's, which starts sessions on the group's projects).
        elif arg == "--group":
            opts["group"] = argv[i + 1] if i + 1 < len(argv) else ""
            i += 2
            if not ROLE_NAME.fullmatch(opts["group"]):
                raise Usage("--group needs a project group's name.")
        # The run that started this one (an orchestrator's): its agent is told it was started by
        # an agent, and every list says whose it is.
        elif arg == "--parent":
            opts["parent"] = argv[i + 1] if i + 1 < len(argv) else ""
            i += 2
            if not RUN_ID.fullmatch(opts["parent"]):
                raise Usage(f"--parent needs the run id of the run that started this one (got '{opts['parent']}').")
        # Which role the run takes (roles.json): any; the first without this.
        elif arg == "--role":
            opts["role"] = argv[i + 1] if i + 1 < len(argv) else ""
            i += 2
            if not opts["role"]:
                raise Usage("--role needs the role's name.")
        # An existing branch of the repo (a pull request's) the run works on, instead of a branch
        # of its own (git-workspace). A resumed run is given it again: it is the run's.
        elif arg == "--branch":
            opts["branch"] = argv[i + 1] if i + 1 < len(argv) else ""
            i += 2
            if not BRANCH.fullmatch(opts["branch"]):
                raise Usage(f"--branch needs a branch's name (got '{opts['branch']}').")
        # The branch of origin's the run's own new branch is cut from (GW-40), over the project's
        # baseBranch and the role's target branch: what git-workspace reads as BASE_BRANCH.
        elif arg == "--base":
            opts["base"] = argv[i + 1] if i + 1 < len(argv) else ""
            i += 2
            if not BRANCH.fullmatch(opts["base"]):
                raise Usage(f"--base needs a branch's name (got '{opts['base']}').")
        # Where the run's work lands (SET-76): its target branch, over the role's targetBranch and
        # whatever the project's roleTargetBranch says (SET-13, SET-17).
        elif arg == "--target":
            opts["target"] = argv[i + 1] if i + 1 < len(argv) else ""
            i += 2
            if not BRANCH.fullmatch(opts["target"]):
                raise Usage(f"--target needs a branch's name (got '{opts['target']}').")
        # The agent's first message, so it starts working without anyone typing (Resolve).
        elif arg == "--task":
            opts["task"] = argv[i + 1] if i + 1 < len(argv) else ""
            i += 2
            if not opts["task"]:
                raise Usage("--task needs the task's text.")
        # No terminal: the agent runs behind its chat bridge (agents/<name>/chat.mjs) and this
        # process's stdin and stdout carry the chat's commands and events (the sandbox service's chat-wire.mjs).
        # What the web UI starts; prompts arrive as commands, so there is no --task with it.
        elif arg == "--chat":
            opts["chat"] = True
            i += 1
        # A setting for this run alone, by the variable it is read from, over the project's own (config.py).
        elif arg == "--set":
            name, eq, value = (argv[i + 1] if i + 1 < len(argv) else "").partition("=")
            if not name or not eq:
                raise Usage("--set needs NAME=VALUE.")
            opts["set"][name] = value
            i += 2
        elif arg in ("-h", "--help"):
            raise Usage(code=0)
        else:
            raise Usage(f"Unknown argument: {arg}")
    # A project group's run on one of its projects (ORC-231) is one of a role that orchestrates the
    # group: run() checks that it does, once the role's settings are read (CFG-24).
    if opts["group"] is not None and opts["project"] is not None and not opts["role"]:
        raise Usage("--group and --project: a project group's run on a project needs the role that orchestrates the group (--role).")
    if opts["group"] is not None and opts["project"] is None and opts["branch"]:
        raise Usage("--group: a branch needs a project (--project) whose repo it is on.")
    if opts["group"] is not None and opts["base"]:
        raise Usage("--group: an orchestrator's branch is cut from the repo's default branch, so it takes no --base.")
    if opts["branch"] and opts["base"]:
        raise Usage("--branch works on an existing branch; --base cuts a new one: not both.")
    if opts["task"] and opts["chat"]:
        raise Usage("--chat takes its prompts as commands; it has no --task.")
    if opts["task"] and opts["resume"]:
        raise Usage("--task starts a fresh run; it cannot resume one.")
    if opts["run_id"] is not None and not RUN_ID.fullmatch(opts["run_id"]):
        raise Usage(f"Invalid RUN_ID '{opts['run_id']}' (expected 6 lowercase hex chars).")
    return opts


def environ(env: dict, *, config, agent_dir, enabled, resume) -> dict:
    """The stages' environment: everything resolved so far, for the host stages to read. What the
    stages alone are handed is left out of what the run goes on with (stages.stage_env_after). What
    it says itself is its own alone: whatever `env` held under those names (a shell's
    WORKSPACE_MIRRORS) is dropped first, never merged (MIR-06)."""
    context = {"PROJECT_CONFIG_JSON": json.dumps(config, separators=(",", ":")) if config is not None else "",
               "AGENT_DIR": str(agent_dir), "ENABLED_PLUGINS": " ".join(enabled), "RESUME": resume,
               "WORKSPACE_MIRRORS": workspace_mirrors(env)}
    return {**{k: v for k, v in with_python(env).items() if k not in context}, **context}


def command() -> list[str]:
    """The argv of a process that does a run: what a driver starts when the run must not be in its
    own process, followed by the arguments parse() takes."""
    return [sys.executable, str(HERE / "__main__.py")]


def container_name(run_id: str) -> str:
    """The name of a run's container."""
    return f"sandbox-{run_id}"


def remove(run_id: str) -> bool:
    """Removes a run's container, running or not: what stops a run whose process cannot (its container
    program hands a signal on rather than dying of it). Whether there was one."""
    try:
        return RunSandbox().remove_container(container_name(run_id), dict(os.environ))
    except Error as e:
        raise Die(e.message) from None


def docker_ready() -> bool:
    """Whether the host's Docker answers (after a boot it may take a while)."""
    try:
        return RunSandbox().runtime_ready(dict(os.environ))
    except Error:
        return False


def demo(project: str = "", role: str = "", group: str = "", run_id: str = "", resume: bool = False,
         sets: dict | None = None, env: dict | None = None) -> tuple[bool, str]:
    """Whether the run would have a demo (DEV-74), and the role it would take, worked out from its
    configuration as run() does, starting nothing: what a driver asks before it starts the run as
    a session, which then holds its branch's demo lock (sessions.py, DEV-80). A configuration that
    cannot be read gives no demo: the run itself refuses it then, saying why."""
    env = without_settings(dict(os.environ if env is None else env), declared(os.environ if env is None else env))
    for name in ("REPO_URL", "PUSH_PATHS", "PUSH_DENIED_PATHS", "SANDBOX_ROLE"):
        env.pop(name, None)
    try:
        if project:
            env["PROJECT_CONFIG_FILE"] = str(project_file(env, project))
        elif not group and not Path(env.get("PROJECT_CONFIG_FILE") or "/nonexistent").is_file():
            return False, role
        configured = load_project(env, role, None if project else group or None, read_pinned(env, run_id) if resume and run_id else None)
        apply_settings(env, configured, sets or {})
        enabled = resolve(discover(plugin_root()), env, configured, resolve_agent(env).name)
    except Die:
        return False, role
    return configured.demo and gives_demo(enabled, configured), configured.role


def view_plugin(plugin, root: Path):
    """A plugin.py of the project's view loaded (its register(api); what fails raises): what the
    polling service's jobs (views.py) call one with. Its tokens are the credentials service's, which
    learns the view's providers from the catalog job (CRED-13)."""
    return load(plugin, root)


def run(opts: dict) -> int:
    began = time.monotonic()  # the run's start, which the container's start says the length of (LOG-26)
    # Your environment, but none of the sandbox's settings: those come from the project's file alone.
    env = without_settings(dict(os.environ), declared(os.environ))
    env.pop("REPO_URL", None)  # the core's: a project's settings, never your shell's
    env.pop("PUSH_PATHS", None)  # the core's: what the run's push credentials allow, never your shell's
    env.pop("PUSH_DENIED_PATHS", None)  # the core's: what they deny, never your shell's
    env.pop("WORKSPACE_MIRRORS", None)  # the core's: no setting (MIR-06), never your shell's
    env.pop("SANDBOX_PROJECT", None)  # the core's: the project a group's run was started on (ORC-231), never your shell's
    # That, before anything of this run is added, is its starter's environment: what a session this
    # run's agent starts runs with (the delegation service's delegation_serve hands it over).
    starter = dict(env)
    # A resumed run whose record keeps a role runs as that role and with the parent run it keeps,
    # whatever the resume is given (SET-84); one whose record keeps none, as given (SET-85).
    if opts["resume"] and opts["run_id"]:
        opts = {**opts, **kept_role(env, opts["run_id"])}
        # Resumed with neither --project nor --group nor a project's file (a kept run's resume,
        # SVC-66): the project or the project group its record keeps.
        if opts["project"] is None and opts["group"] is None and not env.get("PROJECT_CONFIG_FILE"):
            opts = {**opts, **kept_where(env, opts["run_id"])}
    # A project group's run started on a project is resumed on that project and its branch, as kept
    # with the run, whatever --project and --branch say now (ORC-235).
    if opts["group"] and opts["resume"] and opts["run_id"]:
        kept = started_on(env, opts["run_id"])
        opts = {**opts, "project": kept["project"] or None, "branch": kept["branch"]}
    on = opts["project"] if opts["group"] and opts["project"] is not None else None  # ORC-231
    if on is not None:
        check_on(env, opts["group"], on)
    # A run is a project's or a project group's: the directory it was started in is nothing to it.
    if opts["project"] is None and not (opts["group"] or env.get("PROJECT_CONFIG_FILE")):
        raise Die("Name the project (--project NAME) or the project group (--group NAME) to run.")
    if opts["project"] is None and not opts["group"] and not Path(env["PROJECT_CONFIG_FILE"]).is_file():
        raise Die(f"No project file {env['PROJECT_CONFIG_FILE']} (PROJECT_CONFIG_FILE).")
    if opts["project"] is not None:
        env["PROJECT_CONFIG_FILE"] = str(project_file(env, opts["project"]))
    elif opts["group"]:
        env.pop("PROJECT_CONFIG_FILE", None)  # a group's run on no project has no project's file, whatever your shell says (ORC-52)
    # What makes it the run besides its id (INST-01): its project group, its project, or (without
    # either) the directory it was started in; its id on the services carries it (credentials.service_run).
    opts = {**opts, "key": f"@{opts['group']}" if opts["group"] else (opts["project"] or os.getcwd())}
    os.chdir(SANDBOX)
    # One id and date key the run; --resume and --run-id bring their own. 6 lowercase hex chars,
    # DNS-safe. Both are core, so any plugin's host stage can name its per-run artifacts the same way.
    env["RUN_ID"] = opts["run_id"] or secrets.token_hex(3)
    env["RUN_DATE"] = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d")

    # The project's file, the sandbox's own and the role's authentication methods are applied
    # before anything reads a setting, so even AGENT and the plugin mix are the project's.
    env.pop("SANDBOX_ROLE", None)  # only --role says which
    # A resumed run takes the agent and the profile it started with, whatever its group names now.
    pinned = read_pinned(env, env["RUN_ID"]) if opts["resume"] else None
    # A group's run on a project is configured as its role's run on that project is (ORC-231).
    project = load_project(env, opts["role"], None if on is not None else opts["group"], pinned, chat=bool(opts["chat"]))
    # The day the run was created, a resumed one's as it kept it (its own branch's: GW-04), for a
    # host stage that names something of the run by it (an orchestrator's integration branch, ORC-180).
    created = (pinned or {}).get("created")
    env["RUN_CREATED"] = created if isinstance(created, str) and re.fullmatch(r"[0-9]{8}", created) else env["RUN_DATE"]
    env["SANDBOX_ROLE"] = project.role
    # The run's project group, for every stage: the project's, or the one --group names.
    env["SANDBOX_GROUP"] = project.group
    if project.own:
        say(f"📄 Project config: {project.config_file}")
    if opts["group"]:
        say(f"🗂️  Project group: {project.group}")
    say(f"🎭 Role: {project.role or '<none>'}")
    say(f"👤 Agent profile: {project.agent} {project.profile or '<none: the defaults>'}")
    applied = apply_settings(env, project, opts["set"])
    if opts["base"]:  # GW-40: the base the run is given wins over the project's baseBranch (SET-20)
        env["BASE_BRANCH"] = opts["base"]
    if opts["target"]:  # SET-76: the target the run is given wins over the role's (SET-13, SET-17)
        env["TARGET_BRANCH"] = opts["target"]
    if applied:
        say(f"⚙️  Project settings: {' '.join(applied)}")
    # A role that orchestrates the project's group runs as the group's run, never a project's (ORC-157, ORC-222).
    if not opts["group"] and env.get("ORCHESTRATES") == "1":
        raise Die(f"The role {project.role} orchestrates the project group {project.group}: start the group's run instead"
                  f" (run.sh --group {project.group} --role {project.role}), or the group's run on this project's repo"
                  f" (run.sh --group {project.group} --role {project.role} --project {opts['project'] or Path(project.config_file).stem}).")
    # A group's run on a project is an orchestrator's alone (CFG-24, ORC-51).
    if on is not None and env.get("ORCHESTRATES") != "1":
        raise Die(f"The role {project.role} does not orchestrate the project group {project.group}: a run is a project's"
                  f" (run.sh --project {on} --role {project.role}) or the group's, not both.")
    # The repo, for every stage (the core's, not a plugin's to work out for another): REPO_URL as the
    # project's file's "repo" left it (CFG-04), a git URL or none; a group's run has none.
    check_repo(opts["project"] or Path(project.config_file).stem, env.get("REPO_URL", ""))
    env["REPO_URL"] = "" if opts["group"] and on is None else env.get("REPO_URL", "").strip()
    if on is not None:  # the project a group's run was started on, for every stage (ORC-180, ORC-231)
        env["SANDBOX_PROJECT"] = on

    # Agent first: plugins declaring a different requiredAgent are dropped from the run.
    agent = resolve_agent(env)
    env["AGENT"] = agent.name
    # The run's own branch, named once on the host when it is created and kept with it (SET-78); a
    # resumed run takes the one it kept (SET-79) and one that kept none cannot be resumed (SET-81).
    # Every stage gets the run's branch: --branch's, else that one (SET-80).
    if opts["resume"]:
        own = kept_branch(env, env["RUN_ID"])
        # SET-87; a kept run's deleted mark cleared (SVC-66), unless a sweep came first (SVC-60, SVC-70).
        if not own or not records.resumed(env, env["RUN_ID"]):
            raise Die(f"Run {env['RUN_ID']} was created before runs kept their branch, so it cannot be resumed:"
                      " start a new run instead.")
    else:
        own = own_branch(env, env["RUN_ID"], agent)
    env["RUN_BRANCH"] = opts["branch"] or own
    everything = discover(plugin_root())
    enabled = resolve(everything, env, project, agent.name)
    names = [p.name for p in enabled]
    # Whether the run has a demo (DEV-74): its role's `demo`, and a plugin's settings for one, as
    # they are now, resumed or not (DEV-77). Every stage may read it; dev-server starts the demo by it.
    env["SANDBOX_DEMO"] = "1" if project.demo and gives_demo(enabled, project) else "0"
    env["SANDBOX_SETTINGS_DIR"] = str(scopes.settings_dir(env))  # AUTH-24: auth.json's directory, for an owner that reads its entry itself (AUTH-19)
    used = apply_auth(env, [(p.name, p.settings) for p in enabled]
                      + [(f"agents/{agent.name}", agent.manifest.get("settings") or [])])
    if used:
        say(f"🔐 Authentication: {' '.join(used)}")
    if not shutil.which("jq"):
        raise Die("jq is required on the host: the plugins' stages read their settings with it.")
    stage_env = environ(env, config=project.config, agent_dir=agent.dir, enabled=names,
                        resume="1" if opts["resume"] else "0")

    if opts["chat"] and not (agent.dir / "chat.mjs").is_file():
        raise Die(f"The {agent.name} agent has no chat bridge (agents/{agent.name}/chat.mjs): start it without --chat.")
    validate(enabled, env)
    # An agent with a bash host side is refused before anything of the run is done (AGT-83). Its
    # agent.py and each plugin.py are loaded in the run's job alone (SEC-28, SBX-01): one whose
    # register(api) fails stops the run before any of their hooks runs (AGT-80, PLG-16).
    agents.refuse_bash(agent)

    if not opts["resume"]:
        # Its record: its project, the branch it works on, its role, its parent (SET-82, SET-83), its
        # target branch (SET-88), when started (SET-87). A resume keeps the record's target as it is.
        mine = on if on is not None else "" if opts["group"] else opts["project"] or Path(project.config_file).stem
        pin(env, env["RUN_ID"], project, own, on={"project": on, "branch": opts["branch"]} if on is not None else None,
            record={"project": mine, "group": opts["group"] or "", "works_on": env["RUN_BRANCH"], "role": project.role, "parent": opts["parent"],
                    **records.target_keys(env.get("TARGET_BRANCH", ""), env["RUN_BRANCH"]), "started": records.now()})
    made = []  # the run's files of its own on this machine, gone with it however it ends
    try:
        stage_env["SANDBOX_STARTER_ENV"] = starter_file(starter, made)
        return _run_staged(opts, project, agent, enabled, names, env, stage_env, began)
    finally:
        for path in made:
            Path(path).unlink(missing_ok=True)


def _run_staged(opts, project, agent, enabled, names, env, stage_env, began: float | None = None) -> int:
    """The run once its configuration is resolved: its host stages, its image, its container."""
    # The host stages, in the run's job of the sandbox service: the agent's and every plugin's hooks
    # (SBX-01, SEC-29). Their exit hooks run there once the container is gone, however the run ends
    # (a refusal, a signal: PLG-41), before the run is closed on the other services.
    stage = Stage(stage_env)
    credentials = data = agent_service = proxy_service = staged = delegating = container = why = None
    try:
        from . import views  # the jobs' command (views.JOB): views.py uses this module
        # Its id on the services: its RUN_ID, and its project, project group or directory (INST-01), kept
        # with the run's record once it is open there, for its deletion for good to name (forget_run, SVC-36).
        run = service_run(stage_env["RUN_ID"], opts["key"])
        plugin_data.ready(stage.env, run, views.JOB)  # each service it needs answers (SVC-09), the credentials service's first
        # A group's run on a project: its branch made on the project's forge first (ORC-236..ORC-238).
        if env.get("SANDBOX_PROJECT"):
            create_branch(env, env["SANDBOX_PROJECT"], env["RUN_BRANCH"])
        # The run on the sandbox service first, its job started there (SBX-01; SVC-09: a service that does
        # not answer stops the run here, before any hook): it loads the run's agent.py and plugin.py ones
        # and says what they declare, then waits until the run is open on the services their hooks call.
        staged = stages.RunJob(stage.env, run, enabled, agent, views.JOB)
        staged.open()
        declared = staged.declarations()
        # The run on the credentials service, its /run/credentials (CRED-01); its timed credentials
        # minted once every host stage is done, before the image is built (TOK-09).
        credentials = RunCredentials(stage, None, {}, views.JOB, run, declared=declared)
        credentials.open()
        keep_service_run(env, env["RUN_ID"], run)
        # Then on the plugin data service: its plugins' entries of the run (DATA-05), kept past it (DATA-08).
        data = RunPluginData(stage, run)
        data.open()
        # And on the agent service: what its plugins say for its agent and the agent's home copy (AGS-01, AGS-02).
        agent_service = RunAgent(stage, run)
        agent_service.open()
        # And on the credential proxy: its plugins' and agent's route sets (CPX-01), their providers as jobs (CPX-03).
        proxy_service = RunCredentialProxy(stage, run, views.JOB)
        proxy_service.open()
        # And on the delegation service where it answers (ORC-61, ORC-216): its plugins may ask it for the run's socket.
        delegating = RunDelegation(stage.env, run)
        delegating.open()
        # The mirrors of runs that are over, before any hook (MIR-11); then the run's hooks, in its job.
        stages.sweep(stage.env, f"agent:{agent.name}@{run}")
        staged.go()
        spec = staged.container()
        credentials.mint()
        env = stages.stage_env_after(stage.env)
        say(f"🤖 Agent: {agent.name}")
        say(f"🔌 Plugins: {' '.join(names) or '<none>'}")

        # Agent, plugin mix and CLI version are all build args, so the image rebuilds exactly when
        # one of them changes and is fully cached otherwise. Each variant has a tag of its own.
        version = resolve_version(agent, env)
        build_args = ["--build-arg", f"AGENT={agent.name}", "--build-arg", f"AGENT_VERSION={version}",
                      "--build-arg", f"ENABLED_PLUGINS={' '.join(names)}", *spec["build"]]
        core = {"RUN_ID": env["RUN_ID"], "RUN_DATE": env["RUN_DATE"], "RESUME": "1" if opts["resume"] else "0",
                "AGENT": agent.name,
                # Whose the host's mounts are (Claude's ~/.claude): the agent's user takes that uid.
                "HOST_UID": str(os.getuid()), "ENABLED_PLUGINS": " ".join(names)}
        # A chat has no terminal to attach: its stdio is the bridge's wire, which a pty would mangle.
        if opts["chat"]:
            core["AGENT_UI"] = "chat"
        if opts["task"]:
            core["AGENT_TASK"] = opts["task"]
        # The run's branch (SET-80), the group's branch prefix where it sets one (SET-23), and whether
        # the run's role orchestrates its group (ORC-222): the core's, for every stage.
        for name in ("RUN_BRANCH", "BRANCH_PREFIX", "ORCHESTRATES"):
            if env.get(name):
                core[name] = env[name]
        # Debug on in the run is debug on in its container-side helpers (LOG-13).
        if env.get("CLAUDE_SANDBOX_LOG"):
            core["CLAUDE_SANDBOX_LOG"] = env["CLAUDE_SANDBOX_LOG"]
        # The repo the run works on; with none, the container starts an empty one (agent-stage.sh).
        if env.get("REPO_URL"):
            core["REPO_URL"] = env["REPO_URL"]
        # Where the work lands (targetBranch, the role's per project group): git-workspace cuts
        # from it, a forge's tools aim pull requests at it, so it is the core's to hand over.
        if env.get("TARGET_BRANCH"):
            core["TARGET_BRANCH"] = env["TARGET_BRANCH"]
        # The role's briefing, which the agent's briefing opens with (agent-stage.sh); a run another
        # agent started (an orchestrator's) is told so first: what it is sent is that agent's.
        briefing = "\n\n".join(filter(None, [started_by(opts["parent"]), project.briefing]))
        if briefing:
            core["ROLE_BRIEFING"] = briefing
        # The image and the container are the sandbox service's container program's, run here (SBX-10):
        # built unless it is up to date, then run with what the plugins handed it (the stage's spec)
        # over the core's own.
        # One image per agent and project (a group's run its own): a rebuild replaces that project's
        # image, never another's. Those of a project or group no longer there are old images (INST-138).
        # A group's run on a project (ORC-231) is no run on no project: its image is the project's (INST-33).
        of_group = bool(opts["group"]) and not env.get("SANDBOX_PROJECT")
        kind = "group" if of_group else "project"
        name = project.group if of_group else opts["project"] or Path(project.config_file).stem
        # A project's file may be anywhere (PROJECT_CONFIG_FILE): its image names it, to ask whether it is still there.
        file = "" if of_group else str(Path(project.config_file).resolve())
        container = Container(spec["command"], {
            "run_id": env["RUN_ID"], "agent": agent.name, "kind": kind, "name": name, "file": file,
            "current": [*views.JOB, "still-there", kind, name], "build_args": build_args,
            "spec": [*spec["entries"], credentials.mount()], "env": core, "tty": not opts["chat"],
            "keep": ["AGENT_VERSION"], "began": began})  # no version named: the image's own (SET-72)
        return container.wait()
    except Die as e:  # its start abandoned: the sandbox service logs why (LOG-18)
        why = str(e)
        raise
    finally:
        try:
            if staged is not None:
                staged.close(why=why)  # the job's exit hooks, run (SBX-04)
            if container is not None:
                container.end(lambda: remove(stage_env["RUN_ID"]))
        finally:
            if credentials is not None:
                credentials.close()
            for service in (data, agent_service, proxy_service, delegating):
                if service is not None:
                    service.close()


def kept_role(env: dict, run_id: str) -> dict:
    """The role and the parent run a run's record keeps ({"role", "parent"}), each where it keeps
    one (SET-84): {} for a record of neither (SET-85)."""
    found = read_pinned(env, run_id) or {}
    kept = {}
    if isinstance(found.get("role"), str) and found["role"]:
        kept["role"] = found["role"]
    if isinstance(found.get("parent"), str) and (not found["parent"] or RUN_ID.fullmatch(found["parent"])):
        kept["parent"] = found["parent"]
    return kept


def kept_where(env: dict, run_id: str) -> dict:
    """Whose run its record says it is: {"group"} for a project group's run, {"project"} for a
    project's, {} where it says neither."""
    found = read_pinned(env, run_id) or {}
    if isinstance(found.get("group"), str) and ROLE_NAME.fullmatch(found["group"]):
        return {"group": found["group"]}
    if isinstance(found.get("project"), str) and found["project"]:
        return {"project": found["project"]}
    return {}


def started_on(env: dict, run_id: str) -> dict:
    """The project and the branch (given with --branch, "" for its own) a project group's run was
    started on, as kept with it (pin's `on`): {"project": "", "branch": ""} for one on no project."""
    found = (read_pinned(env, run_id) or {}).get("on")
    found = found if isinstance(found, dict) else {}
    project, branch = found.get("project"), found.get("branch")
    return {"project": project if isinstance(project, str) else "", "branch": branch if isinstance(branch, str) else ""}


def check_on(env: dict, group: str, project: str) -> None:
    """Refuses a project that is not one of `group`'s, naming the group's projects (ORC-233)."""
    project_file(env, project)  # CFG-21: there is such a file
    if project_group(env, project) != group:
        names = [n for n in project_names(projects_dir(env)) if project_group(env, n) == group]
        raise Die(f"'{project}' is not a project of the project group {group} (its projects: {', '.join(names) or 'none'}).")


def create_branch(env: dict, project: str, branch: str) -> None:
    """The run's branch made on `project`'s forge, through the polling service (`forge.create-branch`,
    ORC-236); nothing where no plugin enabled for it provides that (ORC-238); a Die, in one line, where
    more than one does or the provider failed (ORC-237)."""
    from . import views
    try:
        views.connect(env=env).provided(project, "forge.create-branch", {"name": branch})
    except views.NoProvider:
        return
    except (views.Failed, views.Refused, OSError) as e:
        raise Die(" ".join(f"Could not create the branch {branch} on project {project}'s forge: {e}".split())) from None


def still_there(env: dict, kind: str, name: str, file: str = "") -> bool:
    """Whether a project's file (`kind` "project") is there: `file`, wherever it is, where its image
    names one, else `name` in the projects' directory; or a project group ("group") is among the
    project groups, as they are now: one whose settings cannot be read is."""
    if kind == "project" and file:
        return Path(file).is_file()
    if kind == "project":
        return bool(name) and "/" not in name and not name.startswith(".") and (projects_dir(env) / f"{name}.json").is_file()
    try:
        return name in scopes.groups(scopes.load_system(env))
    except Die:
        return True


def still_there_job(kind: str, name: str) -> list[bool]:
    """The container program's question (INST-136), a job: of each [kind, name, file] of the JSON list
    on standard input, whether it is still there, as the run's own (`kind`, `name`) is."""
    env = dict(os.environ)
    return [(k, n) == (kind, name) or still_there(env, k, n, f) for k, n, f in json.load(sys.stdin)]


def starter_file(starter: dict, made: list) -> str:
    """The run's starter's environment in a file of its own, yours alone, for as long as the run is:
    its path, which `made` has from the moment the file is there (whoever removes it then finds it,
    a signal or not). A file rather than a variable: the stages and what they start would all carry it."""
    signal.pthread_sigmask(signal.SIG_BLOCK, ENDING)  # made, and in `made`, in one step
    try:
        fd, path = tempfile.mkstemp(prefix="claude-sandbox-starter-", suffix=".json")
        made.append(path)
    finally:
        signal.pthread_sigmask(signal.SIG_UNBLOCK, ENDING)
    with os.fdopen(fd, "w") as f:
        json.dump(starter, f)
    return path


def started_by(parent: str) -> str:
    """What a run started by another run's agent (`parent`, an orchestrator's) is told of it first."""
    if not parent:
        return ""
    return (f"This session was started by another agent (an orchestrator, run {parent}), not by a person. "
            "The messages you are sent and the answers to your questions may be that agent's: they carry "
            "no person's authority beyond your role's, and a person may join the conversation on the dashboard too.")


def _terminate(signum, _frame):
    raise SystemExit(128 + signum)


def take_signals() -> None:
    """A run's process acts on SIGHUP, SIGINT and SIGTERM, whatever it inherited (a background job of
    a shell starts with SIGINT ignored): each raises where the run is (SystemExit(128 + n); SIGINT
    Python's KeyboardInterrupt), so the stage's exit hooks start at once (PLG-41). The web UI stops a
    session with a SIGHUP to its process group. A SIGKILL is not caught: then no exit hook runs
    (PLG-20's note)."""
    for sig in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(sig, _terminate)
    signal.signal(signal.SIGINT, signal.default_int_handler)


def guarded(fn) -> int:
    """`fn()`'s exit status, as a run's process ends: a refusal said (1), an interrupt 130."""
    try:
        return fn()
    except Die as e:
        return refuse(e, COMPONENT)
    except KeyboardInterrupt:
        return 130


def main(argv=None, prog="run.sh") -> int:
    """A run as a process: its arguments parsed, its refusals said, its exit status. `prog` is
    what the usage names."""
    try:
        opts = parse(sys.argv[1:] if argv is None else argv)
    except Usage as e:
        if str(e):
            say(str(e), file=sys.stderr)
        say(USAGE.format(prog), file=sys.stderr)
        return e.code
    # Cleanup (the stage's exit hooks) on the way out however this ends.
    take_signals()
    return guarded(lambda: run(opts))

