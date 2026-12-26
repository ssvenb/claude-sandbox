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
(stages.py, in the run's job, which the run's job executor starts for the sandbox service: SBX-01), and the image and container, which
the sandbox service builds, starts and carries (container.py).

A run is worked out by the user's executor, as the sandbox service's job `plan` (plan_job.py), and done by a process of its own (USR-02):

    plan_of(parse(argv), env, …)   the run's plan: all that is read of the user's files for it, and nothing of it started
    command()           the argv of the run's process, which takes the run's arguments; handed a plan (a session's: sessions.py), it does what that
                        says, and reads none of the user's files; without one (the tests') it is the driver itself, and works it out first
    in_the_image(argv)  the same in the run's own container, whose program is the host image's, whichever checkout a driver runs from
    carry_out(plan)     what that process does, on its terminal or pipes: the run, its exit status

and, without starting anything: remove a run's container (remove), ask whether Docker answers
(docker_ready). What a project's plugins show (its
view) is the polling service's, through views.py. Nothing here loads a plugin.py or an agent.py (SVC-83).
"""
from __future__ import annotations

import datetime
import json
import os
import re
import secrets
import shutil
import signal
import socket
import sys
import time
from pathlib import Path

from interfaces.agent.host import agents
from interfaces.agent.host.agents import resolve_agent
from interfaces.plugin.host.plugins import discover, gives_demo, plugin_root, resolve, validate
from common.host import DEBUG_ENV, SANDBOX, Die, debug_on, on_loopback, refuse, say, warning
from interfaces.service.host.client import TOKEN_VARIABLE, Error
from interfaces.service.host.sandbox import ADDRESSES, HANDED, SESSION, RunSandbox

from . import BRANCH, RUN_ID, run_job
from .credentials import RunCredentials, service_run
from . import kept as store
from . import plugin_data, records
from .plugin_data import RunAgent, RunCredentialProxy, RunPluginData
from .delegation import RunDelegation
from .auth import apply_auth
from . import plan, scopes
from .stage import Stage, with_python
from .config import (apply_settings, branch_of, declared, keep_service_run, load_project, check_repo, new_record, own_branch, pin, pinned_of, project_file,
                     project_group, project_names, projects_dir, resumable, without_settings)
from .scopes import ROLE_NAME

HERE = Path(__file__).resolve().parent
COMPONENT = "sandbox"  # what a run's own refusals name (LOG-03): a plugin's or an agent's name their own
IMAGES = ("/opt/venv/bin/python", "/opt/claude-sandbox")  # the host image's Python, and its code (ARCHITECTURE.md, The host image)
CERTIFICATES = ("SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE")
OF_THE_CONTAINER = ("PATH", "HOME", ADDRESSES, *CERTIFICATES)  # what a run's own container has from its image, whatever the run's environment says (USR-16)
PROXIES = ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY")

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
    """The stages' environment: everything resolved so far, for the host stages to read. What
    it says itself is its own alone: whatever `env` held under those names is dropped first, never merged."""
    context = {"PROJECT_CONFIG_JSON": json.dumps(config, separators=(",", ":")) if config is not None else "",
               "AGENT_DIR": str(agent_dir), "ENABLED_PLUGINS": " ".join(enabled), "RESUME": resume,
               "SANDBOX_HOST_NAME": socket.gethostname()}  # as this process, on the host, has it: the run's may have another (USR-10)
    return {**{k: v for k, v in with_python(env).items() if k not in context}, **context}


def command() -> list[str]:
    """The argv of a process that does a run: what a driver starts when the run must not be in its
    own process, followed by the arguments parse() takes."""
    return [sys.executable, str(HERE / "__main__.py")]


def in_the_image(argv: list[str]) -> list[str]:
    """`argv`, what this checkout's command() begins, as the run's own container has it (STK-07); any other as it is."""
    own = [sys.executable, str(HERE / "__main__.py")]
    return [IMAGES[0], f"{IMAGES[1]}/{(HERE / '__main__.py').relative_to(SANDBOX)}", *argv[len(own):]] if argv[:len(own)] == own else argv


def container_name(run_id: str) -> str:
    """The name of a run's container."""
    return f"sandbox-{run_id}"


def remove(run_id: str) -> bool:
    """Removes a run's container, running or not: what stops a run whose process cannot (its container
    program hands a signal on rather than dying of it). Whether there was one."""
    try:
        return RunSandbox().remove_container(container_name(run_id))
    except Error as e:
        raise Die(e.message) from None


def docker_ready() -> bool:
    """Whether the host's Docker answers (after a boot it may take a while)."""
    try:
        return RunSandbox().runtime_ready()
    except Error:
        return False


def starters(environ_: dict) -> dict:
    """`environ_`, the environment of who starts a run, but none of the sandbox's settings: those come from the project's file
    alone. What a run's own is made from, and, as it is, what a session the run's agent starts runs with (the delegation service's
    delegation_serve hands it over)."""
    env = without_settings(dict(environ_), declared(environ_))
    env.pop("REPO_URL", None)  # the core's: a project's settings, never your shell's
    env.pop("PUSH_PATHS", None)  # the core's: what the run's push credentials allow, never your shell's
    env.pop("PUSH_DENIED_PATHS", None)  # the core's: what they deny, never your shell's
    env.pop("SANDBOX_PROJECT", None)  # the core's: the project a group's run was started on (ORC-231), never your shell's
    for name in ("AGENT_UI", "AGENT_TASK", "ROLE_BRIEFING", TOKEN_VARIABLE, HANDED, SESSION):  # the core's, for the containers
        env.pop(name, None)
    return env


def check_proxies(env: dict) -> None:
    """USR-15: a proxy on this machine's loopback, which no container reaches."""
    for name in (n for proxy in PROXIES for n in (proxy, proxy.lower())):
        url = env.get(name) or ""
        address = url.rpartition("@")[2] if "@" in url else url.partition("://")[2] or url
        if on_loopback(f"http://{address}"):
            raise Die(f"{name} names a proxy at {address.partition('/')[0]}, on this machine's loopback, which the run's containers do not reach: have that proxy "
                      "listen on an address of Docker's bridge too, and name it as host.docker.internal.")


def plan_of(opts: dict, environ_: dict, directory: str = "", record: dict | None = None, files=(), said: list | None = None) -> dict:
    """The plan of the run `opts` (parse's) asks for, started in `directory` with the environment `environ_`: its environment, its agent, its
    plugins, the files it needs (plan.py), and what else carry_out() does with it. No service is asked: `record` is the run's own, None for none, and `files` the
    projects' files that the runs' records name (records.project_files). Die where there can be none, nothing started; `said` then has what
    the run's user was to be told of it that far."""
    began = time.monotonic()  # the run's start, which the container's start says the length of (LOG-26)
    env = starters(environ_)
    starter = dict(env)
    check_proxies(env)
    said = [] if said is None else said  # what the run's user is told of it, by its process
    say = said.append
    # A resumed run whose record keeps a role runs as that role and with the parent run it keeps,
    # whatever the resume is given (SET-84); one whose record keeps none, as given (SET-85).
    rec = resumable(opts["run_id"], record) if opts["resume"] else {}
    if opts["resume"]:
        opts = {**opts, **kept_role(rec)}
        # Resumed with neither --project nor --group nor a project's file (a kept run's resume,
        # SVC-66): the project or the project group its record keeps.
        if opts["project"] is None and opts["group"] is None and not env.get("PROJECT_CONFIG_FILE"):
            opts = {**opts, **kept_where(rec)}
    # A project group's run started on a project is resumed on that project and its branch, as kept
    # with the run, whatever --project and --branch say now (ORC-235).
    if opts["group"] and opts["resume"]:
        kept = started_on(rec)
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
    key = f"@{opts['group']}" if opts["group"] else (opts["project"] or directory)
    # One id and date key the run; --resume and --run-id bring their own. 6 lowercase hex chars,
    # DNS-safe. Both are core, so any plugin's host stage can name its per-run artifacts the same way.
    env["RUN_ID"] = opts["run_id"] or secrets.token_hex(3)
    env["RUN_DATE"] = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d")

    # The project's file, the sandbox's own and the role's authentication methods are applied
    # before anything reads a setting, so even AGENT and the plugin mix are the project's.
    env.pop("SANDBOX_ROLE", None)  # only --role says which
    # A resumed run takes the agent and the profile it started with, whatever its group names now.
    before = pinned_of(rec)
    # A group's run on a project is configured as its role's run on that project is (ORC-231).
    project = load_project(env, opts["role"], None if on is not None else opts["group"], before, chat=bool(opts["chat"]))
    # The day the run was created, a resumed one's as it kept it (its own branch's: GW-04), for a
    # host stage that names something of the run by it (an orchestrator's integration branch, ORC-180).
    created = (before or {}).get("created")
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
        own = branch_of(rec)
        if not own:
            raise not_resumable(env["RUN_ID"])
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

    kept = None
    if not opts["resume"]:
        # Its record: its project, the branch it works on, its role, its parent (SET-82, SET-83), its
        # target branch (SET-88), when started (SET-87). A resume keeps the record's target as it is.
        mine = on if on is not None else "" if opts["group"] else opts["project"] or Path(project.config_file).stem
        kept = new_record(env, project, own, on={"project": on, "branch": opts["branch"]} if on is not None else None,
                          record={"project": mine, "group": opts["group"] or "", "works_on": env["RUN_BRANCH"], "role": project.role, "parent": opts["parent"],
                              **records.target_keys(env.get("TARGET_BRANCH", ""), env["RUN_BRANCH"]), "started": records.now()})
    # The core's for the container, the sandbox service's to hand it: a chat has no terminal to attach, its stdio is the bridge's wire, which a pty
    # would mangle; the role's briefing, which the agent's briefing opens with (agent-stage.sh): a run another agent started (an
    # orchestrator's) is told so first, as what it is sent is that agent's.
    briefing = "\n\n".join(filter(None, [started_by(opts["parent"]), project.briefing]))
    stage_env.update({name: value for name, value in (("AGENT_UI", "chat" if opts["chat"] else ""), ("AGENT_TASK", opts["task"]),
                                                       ("ROLE_BRIEFING", briefing)) if value})
    # A project's file may be anywhere (PROJECT_CONFIG_FILE): the record of a run on one elsewhere names it, for the drivers that know nothing
    # else of it to say whether it is still there, which its image goes by (INST-138).
    file = os.path.normpath(env.get("PROJECT_CONFIG_FILE") or "")
    if kept is not None and project.own and os.path.dirname(file) != os.path.normpath(projects_dir(env)):
        kept["file"] = file
    elsewhere = {*files, *([kept["file"]] if "file" in (kept or {}) else [])}
    held, left, told, notes = plan.gathered(stage_env, agent, enabled, project)
    notes += [f"{name} of your environment does not count for the run's host side (USR-18): its hooks, mints and the credential proxy check servers against this "
              "machine's store of certificates, as ./install.sh last found it" for name in CERTIFICATES if starter.get(name)]
    stage_env.update(left)
    return {"run": {"env": stage_env, "agent": agent.name, "plugins": names, "record": kept, "began": began, "id": service_run(env["RUN_ID"], key),
                    "resume": opts["resume"], "chat": bool(opts["chat"]), "known": plan.known(env, elsewhere), "starter": starter,
                    "said": [*(("out", line) for line in (*said, *told)), *(("err", warning(COMPONENT, note)) for note in notes)]}, **held}


def not_resumable(run_id: str) -> Die:
    return Die(f"Run {run_id} was created before runs kept their branch, so it cannot be resumed: start a new run instead.")


def of_the_container(env: dict) -> dict:
    """The run's environment `env` as its own containers have it (USR-16): this process's, in the run's, is the image's and the sandbox service's."""
    mine = {name: os.environ[name] for name in OF_THE_CONTAINER if name in os.environ}
    return {**{k: v for k, v in env.items() if k not in OF_THE_CONTAINER}, **mine, "AGENT_DIR": str(resolve_agent(env).dir)}


def carry_out(planned: dict) -> int:
    """The run that `planned` (plan_of's) says, in this process: its record, its host stages, its image, its container. Its exit status."""
    mine = planned["run"]
    os.chdir(SANDBOX)
    if debug_on(mine["env"]):  # LOG-13
        os.environ[DEBUG_ENV] = mine["env"][DEBUG_ENV]
    for which, line in mine["said"]:
        say(line, file=sys.stdout if which == "out" else sys.stderr)
    env = dict(mine["env"]) if "files" in planned else of_the_container(mine["env"])
    found = {p.name: p for p in discover(plugin_root())}
    return _run_staged(planned, resolve_agent(env), [found[name] for name in mine["plugins"] if name in found], env)


def _run_staged(planned: dict, agent, enabled: list, env: dict) -> int:
    """The run once its plan is there: its host stages, its image, its container."""
    mine, names = planned["run"], planned["run"]["plugins"]
    # The host stages, in the run's job of the sandbox service: the agent's and every plugin's hooks
    # (SBX-01, SEC-29). Their exit hooks run there once the container is gone, however the run ends
    # (a refusal, a signal: PLG-41), before the run is closed on the other services.
    stage = Stage(env)
    credentials = data = agent_service = proxy_service = staged = delegating = container = why = None
    try:
        # Its id on the services: its RUN_ID, and its project, project group or directory (INST-01), kept
        # with the run's record once it is open there, for its deletion for good to name (forget_run, SVC-36).
        run = mine["id"]
        # The run on the sandbox service first, its job started there (SBX-01; SVC-09: a service that does
        # not answer stops the run here, before any hook): it loads the run's agent.py and plugin.py ones
        # and says what they declare, then waits until the run is open on the services their hooks call. It refuses a run whose run id
        # another run's container has (INST-147): nothing of the run's, its record or its branch, is made before.
        staged = run_job.RunJob(stage.env, run, enabled, agent, planned)
        stage.env = staged.env  # where the run's jobs find its plan's files
        staged.open()
        if mine["resume"]:
            # SET-87; a kept run's deleted mark cleared (SVC-66), unless a sweep came first (SVC-60, SVC-70).
            if not records.resumed(env, env["RUN_ID"]):
                raise not_resumable(env["RUN_ID"])
        else:
            pin(env, env["RUN_ID"], mine["record"])
        plugin_data.ready(stage.env, run)  # each other service it needs answers (SVC-09), the credentials service's first
        # A group's run on a project: its branch made on the project's forge before its hooks run (ORC-236..ORC-238).
        if env.get("SANDBOX_PROJECT"):
            # The polling service is named the settings directory the plan was read from, never the plan's (POLL-22).
            create_branch({**env, "SANDBOX_SETTINGS_DIR": planned["user"]["settings_dir"]}, env["SANDBOX_PROJECT"], env["RUN_BRANCH"])
        declared = staged.declarations()
        # The run on the credentials service, its /run/credentials (CRED-01); its timed credentials
        # minted once every host stage is done, before the image is built (TOK-09).
        credentials = RunCredentials(stage, None, {}, run, declared=declared)
        credentials.open()
        keep_service_run(env, env["RUN_ID"], run)
        # Then on the plugin data service: its plugins' entries of the run (DATA-05), kept past it (DATA-08).
        data = RunPluginData(stage, run)
        data.open()
        # And on the agent service: what its plugins say for its agent and the agent's home copy (AGS-01, AGS-02).
        agent_service = RunAgent(stage, run, planned["user"]["agent_files"])
        agent_service.open()
        # And on the credential proxy: its plugins' and agent's route sets (CPX-01), their providers as jobs (CPX-03).
        proxy_service = RunCredentialProxy(stage, run, {k: v for k, v in planned["user"].items() if k != "agent_files"})
        proxy_service.open()
        # And on the delegation service where it answers (ORC-61, ORC-216): its plugins may ask it to take the run's requests.
        delegating = RunDelegation(stage.env, run, mine["starter"])
        delegating.open()
        staged.go()  # its hooks, in its job
        staged.stages()
        credentials.mint()
        say(f"🤖 Agent: {agent.name}")
        say(f"🔌 Plugins: {' '.join(names) or '<none>'}")
        # The image and the container are the sandbox service's (SBX-03): built unless it is up to date, with what the plugins handed it, then
        # run with what they handed it (the run's spec) over the core's own.
        container = staged.container(not mine["chat"], mine["known"], mine["began"])
        return container.wait()
    except Die as e:  # its start abandoned: the sandbox service logs why (LOG-18)
        why = str(e)
        raise
    finally:
        try:
            if staged is not None:
                staged.close(why=why)  # the job's exit hooks, run (SBX-04)
            if container is not None:
                container.end()
        finally:
            if credentials is not None:
                credentials.close()
            for service in (data, agent_service, proxy_service, delegating):
                if service is not None:
                    service.close()


def kept_role(rec: dict) -> dict:
    """The role and the parent run a run's record keeps ({"role", "parent"}), each where it keeps
    one (SET-84): {} for a record of neither (SET-85)."""
    found = pinned_of(rec) or {}
    kept = {}
    if isinstance(found.get("role"), str) and found["role"]:
        kept["role"] = found["role"]
    if isinstance(found.get("parent"), str) and (not found["parent"] or RUN_ID.fullmatch(found["parent"])):
        kept["parent"] = found["parent"]
    return kept


def kept_where(rec: dict) -> dict:
    """Whose run its record says it is: {"group"} for a project group's run, {"project"} for a
    project's, {} where it says neither."""
    found = pinned_of(rec) or {}
    if isinstance(found.get("group"), str) and ROLE_NAME.fullmatch(found["group"]):
        return {"group": found["group"]}
    if isinstance(found.get("project"), str) and found["project"]:
        return {"project": found["project"]}
    return {}


def started_on(rec: dict) -> dict:
    """The project and the branch (given with --branch, "" for its own) a project group's run was
    started on, as kept with it (pin's `on`): {"project": "", "branch": ""} for one on no project."""
    found = (pinned_of(rec) or {}).get("on")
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


def run(opts: dict) -> int:
    """The run's process: what the plan it was handed says, whatever `opts` (its command line) would come to by now; without one, `opts`' own."""
    if (handed := plan.handed()) is not None:
        return carry_out(handed)
    said: list = []
    env = dict(os.environ)
    try:
        planned = plan_of(opts, env, os.getcwd(), store.run(env, opts["run_id"]) if opts["resume"] else None, records.project_files(records.records(env).values()), said)
    except Die:
        for line in said:
            say(line)
        raise
    return carry_out(planned)

