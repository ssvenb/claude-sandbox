"""A run, as any driver asks for one: build and launch a coding-agent sandbox container. Runs on
YOUR machine, where the long-lived credentials stay; the container only ever receives what the
agent and the enabled plugins hand it. Configuration is project-specific: `--project <name>` reads
the project's file, ~/.config/claude-sandbox/projects/<name>.json, which names its group and its
repo (see config.py); `--group <name>` is a project group's run, with no repo. One of them (or
PROJECT_CONFIG_FILE) is required: the directory you launch from is never the repo, and never is the
sandbox's own directory.

This is where the layers are put together: the project's configuration (config.py, scopes.py,
auth.py), which agent and plugins run (the agent and plugin interfaces), their host stages
(stage.sh, held by the sandbox service's stage.py), and the image and container (the sandbox
service's too: layer 3, the only one to use layer 2).

A driver uses it in one of two ways:

    run(parse(argv))    the run in this process, on its terminal or pipes (the command line)
    command()           the argv of a process of its own that does the same, taking the same
                        arguments (the web UI: a session outlives the server that started it)

and, without starting anything: describe what a project's plugins have to show (`--web`), do what
one of them offered (`--web-action`), remove a run's container (remove), ask whether Docker
answers (docker_ready), ask whether a run would have a demo (demo).
"""
from __future__ import annotations

import datetime
import json
import os
import secrets
import shutil
import signal
import sys
import tempfile
from pathlib import Path

from interfaces.agent.host.agents import resolve_agent, resolve_version
from interfaces.plugin.host.api import SourceCall, call_action, host_callbacks, load, tokens_of
from interfaces.plugin.host.plugins import discover, gives_demo, plugin_root, resolve, validate, workspace_mirrors
from common.host import SANDBOX, Die, say
from services.poll.host import compose
from services.sandbox.host import sandbox
from services.sandbox.host.stage import Stage, StageFailed, with_python

from . import BRANCH, RUN_ID
from .auth import apply_auth, auth_file
from .config import apply_settings, declared, load_project, check_repo, pin, project_file, read_pinned, without_settings
from .scopes import ROLE_NAME

HERE = Path(__file__).resolve().parent
STAGE_SH = HERE / "stage.sh"  # the host stages: which run, and in which order

USAGE = ("Usage: {} [--project NAME | --group NAME] [--role ROLE] [--resume <RUN_ID> | --run-id <RUN_ID> | --web | --web-action <PLUGIN> <ACTION> <ARG>] "
         "[--branch BRANCH] [--task TEXT] [--chat] [--parent <RUN_ID>] [--set NAME=VALUE]…   (RUN_ID is 6 hex chars)")


class Usage(Exception):
    def __init__(self, message="", code=1):
        super().__init__(message)
        self.code = code


def parse(argv: list[str]) -> dict:
    opts = {"resume": False, "web": None, "action": None, "task": "", "chat": False, "run_id": None, "set": {}, "project": None,
            "group": None, "role": "", "branch": "", "parent": ""}
    i = 0
    while i < len(argv):
        arg = argv[i]
        # --run-id starts a FRESH run under an id the caller picked (the web server does, to know
        # which run a session is before the container says so); --resume re-attaches to one.
        if arg in ("--resume", "--run-id"):
            opts["resume"] = opts["resume"] or arg == "--resume"
            opts["run_id"] = argv[i + 1] if i + 1 < len(argv) else ""
            i += 2
        # Starts nothing: prints, as JSON, what the project's enabled plugins have for the web UI.
        elif arg == "--web":
            opts["web"] = "describe"
            i += 1
        # Starts nothing either: does what an item's `on_delete` names, once the web UI's user
        # said yes to it (closing a deleted session's pull request).
        elif arg == "--web-action":
            if len(argv) - i < 4:
                raise Usage("--web-action needs a plugin, an action and its argument.")
            opts["web"], opts["action"] = "action", argv[i + 1:i + 4]
            i += 4
        # Which project: ~/.config/claude-sandbox/projects/<NAME>.json, its settings and its repo.
        elif arg == "--project":
            opts["project"] = argv[i + 1] if i + 1 < len(argv) else ""
            i += 2
            if not opts["project"]:
                raise Usage("--project needs the project's name.")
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
    if opts["group"] is not None and opts["project"] is not None:
        raise Usage("--group and --project: a run is a project's or a project group's, not both.")
    if opts["group"] is not None and opts["branch"]:
        raise Usage("--group: a project group's run has no repo, so no branch to work on.")
    if opts["task"] and opts["chat"]:
        raise Usage("--chat takes its prompts as commands; it has no --task.")
    if opts["task"] and opts["resume"]:
        raise Usage("--task starts a fresh run; it cannot resume one.")
    if opts["run_id"] is not None and not RUN_ID.fullmatch(opts["run_id"]):
        raise Usage(f"Invalid RUN_ID '{opts['run_id']}' (expected 6 lowercase hex chars).")
    return opts


def environ(env: dict, *, config, agent_dir, enabled, resume) -> dict:
    """The stages' environment: everything resolved so far, for the host.sh scripts to read. The
    ones run.sh never exported are unexported again by the stage (stage.sh). What it says itself is
    its own alone: whatever `env` held under those names (a shell's WORKSPACE_MIRRORS) is dropped
    first, never merged (MIR-06)."""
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
    return sandbox.container_name(run_id)


def remove(run_id: str) -> bool:
    """Removes a run's container, running or not: what stops a run whose process cannot (the
    docker client forwards a signal rather than dying of it). Whether there was one."""
    return sandbox.remove(run_id)


def docker_ready() -> bool:
    """Whether the host's Docker answers (after a boot it may take a while)."""
    return sandbox.ready()


def demo(project: str = "", role: str = "", group: str = "", run_id: str = "", resume: bool = False,
         sets: dict | None = None, env: dict | None = None) -> tuple[bool, str]:
    """Whether the run would have a demo (DEV-74), and the role it would take, worked out from its
    configuration as run() does, starting nothing: what a driver asks before it starts the run as
    a session, which then holds its branch's demo lock (sessions.py, DEV-80). A configuration that
    cannot be read gives no demo: the run itself refuses it then, saying why."""
    env = without_settings(dict(os.environ if env is None else env), declared(os.environ if env is None else env))
    for name in ("REPO_URL", "PUSH_PATHS", "SANDBOX_ROLE"):
        env.pop(name, None)
    try:
        if project:
            env["PROJECT_CONFIG_FILE"] = str(project_file(env, project))
        elif not group and not Path(env.get("PROJECT_CONFIG_FILE") or "/nonexistent").is_file():
            return False, role
        configured = load_project(env, role, group or None, read_pinned(env, run_id) if resume and run_id else None)
        apply_settings(env, configured, sets or {})
        enabled = resolve(discover(plugin_root(env)), env, configured, resolve_agent(env).name)
    except Die:
        return False, role
    return configured.demo and gives_demo(enabled, configured), configured.role


def describe(enabled: list, root: Path, env: dict) -> dict:
    """What the enabled plugins have for the page (`--web`): every source of theirs called once (a
    plugin.py's each in a process of its own, at once; a bash one's web.sh in a shell of its own),
    then composed in priority order with their tie and map filters (the polling service's
    compose.py), whichever the language. A register(api) that raises is a note naming the plugin,
    and the others' parts still show (PLG-17); so is a web.sh that fails. A source's view.token is
    answered by the enabled plugins' token providers, in the project's configuration without a
    role (PLG-34)."""
    parts, calls, loaded = [], {}, {}
    for p in enabled:
        if not p.python:
            continue
        try:
            loaded[p.name] = load(p, root)
        except Die as e:
            calls[p.name] = (None, {"notes": [str(e)]}, [])
    tokens = tokens_of(loaded, root, env, without_role=True)
    for name, api in loaded.items():
        calls[name] = ([SourceCall(api, source, env, tokens) for source in api.sources], api.declarations(), api.filters)
    for p in enabled:
        if p.python:
            started, declared, filters = calls[p.name]
            views = [c.part() for c in started or []]
            parts.append({"owner": p.name, "view": compose.merge([declared, *views]), "filters": filters})
        elif (root / p.name / "web.sh").is_file():
            view = web_source(p.name, env)
            parts.append({"owner": p.name, "view": view, "filters": view.pop("filters", None) or []})
    # Where a run's /workspace is on this machine (its mirror, if it has one), `{run_id}` standing
    # for the run: a session's checkout, where web_command runs.
    checkout = f"{env['WORKSPACE_MIRRORS']}/*-{{run_id}}"
    return compose.compose(parts, base={"checkout": checkout})


def web_source(plugin: str, env: dict) -> dict:
    """A bash plugin's web.sh, alone in a stage of its own: its part of the view. One that fails is
    a note saying why, as its `die` said it (POLL-12): what it says is said on stderr too, but the
    page has only the note."""
    try:
        return web_stage(env, "web", plugin).report.json("web.json") or {}
    except Die as e:
        return {"notes": [f"Plugin '{plugin}': its web.sh failed: {e}"]}


def web_stage(env: dict, *args: str) -> Stage:
    """stage.sh's `args` (`web PLUGIN`, `web-action PLUGIN NAME ARG`), alone in a stage of its own:
    the finished stage. Die with why where it failed, as its `die` said it (its last line), which is
    said on stderr too."""
    with tempfile.TemporaryFile() as said:
        try:
            stage = Stage(STAGE_SH, *args, env=env, stdout=sys.stderr, stderr=said)
            stage.finish()
            return stage
        except StageFailed as e:
            said.seek(0)
            lines = [line.strip() for line in said.read().decode("utf-8", "replace").splitlines() if line.strip()]
            raise Die(lines[-1].removeprefix("❌").strip() if lines else f"exit status {e.code}") from None
        finally:
            said.seek(0)
            sys.stderr.write(said.read().decode("utf-8", "replace"))
            sys.stderr.flush()


def view_plugin(enabled: list, root: Path, env: dict, plugin):
    """A plugin.py of the project's view loaded (its register(api); what fails raises), and the
    view's token interface (PLG-34): the token providers of the enabled plugin.py ones, in the
    configuration without a role (`env`). One whose register fails provides none: a token it would
    have given is none. What `--web-action` and the polling service's jobs (views.py) call one with."""
    loaded = {}
    for other in enabled:
        if other is plugin:
            loaded[other.name] = load(other, root)
        elif other.python:
            try:
                loaded[other.name] = load(other, root)
            except Die:
                continue
    return loaded[plugin.name], tokens_of(loaded, root, env, without_role=True)


def web_action(enabled: list, root: Path, env: dict, plugin: str, name: str, arg: str) -> None:
    """What an item's `on_delete` names, once the page's user said yes (`--web-action`): the listing
    plugin's action with the item's argument, as data (PLG-27). Die with what failed (PLG-28). The
    enabled plugins' token providers answer its view.token, as for a source."""
    p = next((p for p in enabled if p.name == plugin), None)
    if p is not None and p.python:
        api, tokens = view_plugin(enabled, root, env, p)
        call_action(api, name, env, arg, tokens)
        return
    Stage(STAGE_SH, "web-action", plugin, name, arg, env=env, stdout=sys.stderr).finish()


def run(opts: dict) -> int:
    # Your environment, but none of the sandbox's settings: those come from the project's file alone.
    env = without_settings(dict(os.environ), declared(os.environ))
    env.pop("REPO_URL", None)  # the core's: a project's settings, never your shell's
    env.pop("PUSH_PATHS", None)  # the core's: what the run's push credentials allow, never your shell's
    env.pop("WORKSPACE_MIRRORS", None)  # the core's: no setting (MIR-06), never your shell's
    # That, before anything of this run is added, is its starter's environment: what a session this
    # run's agent starts runs with (the delegation service's delegation_serve hands it over).
    starter = dict(env)
    # A run is a project's or a project group's: the directory it was started in is nothing to it.
    if not (opts["project"] or opts["group"] or env.get("PROJECT_CONFIG_FILE")):
        raise Die("Name the project (--project NAME) or the project group (--group NAME) to run.")
    if not (opts["project"] or opts["group"]) and not Path(env["PROJECT_CONFIG_FILE"]).is_file():
        raise Die(f"No project file {env['PROJECT_CONFIG_FILE']} (PROJECT_CONFIG_FILE).")
    web = opts["web"]
    # --web answers with one JSON document on stdout, so everything else said on the way goes to stderr.
    out = sys.stderr if web else sys.stdout
    if opts["project"]:
        env["PROJECT_CONFIG_FILE"] = str(project_file(env, opts["project"]))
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
    # What a project's plugins show (--web, --web-action) is the project's configuration without a
    # role (POLL-04): no role's settings, its tokens neither (TOK-55).
    project = load_project(env, opts["role"], opts["group"], pinned, chat=bool(opts["chat"]), without_role=bool(web))
    env["SANDBOX_ROLE"] = project.role
    # The run's project group, for every stage: the project's, or the one --group names.
    env["SANDBOX_GROUP"] = project.group
    if project.own:
        say(f"📄 Project config: {project.config_file}", file=out)
    elif opts["group"]:
        say(f"🗂️  Project group: {project.group}", file=out)
    say(f"🎭 Role: {project.role or '<none>'}", file=out)
    say(f"👤 Agent profile: {project.agent} {project.profile or '<none: the defaults>'}", file=out)
    applied = apply_settings(env, project, opts["set"])
    if applied:
        say(f"⚙️  Project settings: {' '.join(applied)}", file=out)
    # The repo, for every stage (the core's, not a plugin's to work out for another): REPO_URL as the
    # project's settings left it (git-workspace's "repo"), a git URL or none; a group's run has none.
    check_repo(opts["project"] or Path(project.config_file).stem, env.get("REPO_URL", ""))
    env["REPO_URL"] = "" if opts["group"] else env.get("REPO_URL", "").strip()

    # Agent first: plugins declaring a different requiredAgent are dropped from the run.
    agent = resolve_agent(env)
    env["AGENT"] = agent.name
    everything = discover(plugin_root(env))
    enabled = resolve(everything, env, project, agent.name)
    names = [p.name for p in enabled]
    # Whether the run has a demo (DEV-74): its role's `demo`, and a plugin's settings for one, as
    # they are now, resumed or not (DEV-77). Every stage may read it; dev-server starts the demo by it.
    env["SANDBOX_DEMO"] = "1" if project.demo and gives_demo(enabled, project) else "0"
    env["SANDBOX_AUTH_FILE"] = str(auth_file(env))  # for a plugin that reads entries itself (upstream-proxy)
    try:
        used = apply_auth(env, [(p.name, p.settings) for p in enabled]
                          + [(f"agents/{agent.name}", agent.manifest.get("settings") or [])])
    except Die:
        if not web:  # the page still has pull requests to show for a project that cannot start yet
            raise
        used = []
    if used:
        say(f"🔐 Authentication: {' '.join(used)}", file=out)
    if not shutil.which("jq"):
        raise Die("jq is required on the host: the plugins' stages read their settings with it.")
    stage_env = environ(env, config=project.config, agent_dir=agent.dir, enabled=names,
                        resume="1" if opts["resume"] else "0")

    if web == "action":
        web_action(enabled, plugin_root(env), stage_env, *opts["action"])
        print("{}", flush=True)
        return 0
    if web:
        # Resolved exactly as a run would be, but not validated: a project that cannot start yet
        # (no App key, say) still has pull requests to show.
        print(json.dumps({**describe(enabled, plugin_root(env), stage_env), "agent": agent.name, "plugins": names,
                          "repo": env["REPO_URL"]}, separators=(",", ":"), ensure_ascii=False), flush=True)
        return 0

    if opts["chat"] and not (agent.dir / "chat.mjs").is_file():
        raise Die(f"The {agent.name} agent has no chat bridge (agents/{agent.name}/chat.mjs): start it without --chat.")
    validate(enabled, env)
    # Each plugin.py's register(api), before anything of the run is done: one that fails stops it.
    loaded = {p.name: load(p, plugin_root(env)) for p in enabled if p.python}

    # The agent's host stage comes last, so a plugin bringing credentials of its own
    # (the agent service's agent_auth_provide) is already accounted for.
    if not opts["resume"]:
        pin(env, env["RUN_ID"], project)
    stage_env["SANDBOX_STARTER_ENV"] = starter_file(starter)
    try:
        # The host stages, in one bash; a plugin.py's hooks in this process, which the stage asks.
        stage = Stage(STAGE_SH, "host", env=stage_env, callbacks=host_callbacks(loaded, plugin_root(env), stage_env))
    except BaseException:  # a refusing stage: nothing of the run is left behind
        Path(stage_env["SANDBOX_STARTER_ENV"]).unlink(missing_ok=True)
        raise
    try:
        env = stage.report.env
        # The host's Docker: install-host.sh's broker where there is one, this user's own otherwise.
        host = sandbox.Host(env)
        say(f"🐳 Docker: {host.describe()}")
        say(f"🤖 Agent: {agent.name}")
        say(f"🔌 Plugins: {' '.join(names) or '<none>'}")

        # Agent, plugin mix and CLI version are all build args, so the image rebuilds exactly when
        # one of them changes and is fully cached otherwise. Each variant has a tag of its own.
        version = resolve_version(agent, env)
        build_args = ["--build-arg", f"AGENT={agent.name}", "--build-arg", f"AGENT_VERSION={version}",
                      "--build-arg", f"ENABLED_PLUGINS={' '.join(names)}", *stage.report.build]
        core = {"RUN_ID": env["RUN_ID"], "RUN_DATE": env["RUN_DATE"], "RESUME": "1" if opts["resume"] else "0",
                "AGENT": agent.name,
                # Whose the host's mounts are (Claude's ~/.claude): the agent's user takes that uid.
                "HOST_UID": str(os.getuid()), "ENABLED_PLUGINS": " ".join(names)}
        # A chat has no terminal to attach: its stdio is the bridge's wire, which a pty would mangle.
        if opts["chat"]:
            core["AGENT_UI"] = "chat"
        if opts["task"]:
            core["AGENT_TASK"] = opts["task"]
        if opts["branch"]:
            core["RUN_BRANCH"] = opts["branch"]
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
        # The image and the container are the sandbox service's: built unless it is up to date,
        # then run with what the plugins handed it (the stage's spec) over the core's own.
        # One image per agent and project (a group's run its own): a rebuild replaces that project's
        # image, never another's.
        owner = f"group-{project.group}" if opts["group"] else opts["project"] or Path(project.config_file).stem
        return host.run(env["RUN_ID"], variant=f"{agent.name}-{owner}", build_args=build_args, spec=stage.report.spec,
                        env=core, tty=not opts["chat"])
    finally:
        stage.finish()
        Path(stage_env["SANDBOX_STARTER_ENV"]).unlink(missing_ok=True)


def starter_file(starter: dict) -> str:
    """The run's starter's environment in a file of its own, yours alone, for as long as the run is:
    its path. A file rather than a variable: the stages and what they start would all carry it."""
    fd, path = tempfile.mkstemp(prefix="claude-sandbox-starter-", suffix=".json")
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


def main(argv=None, prog="run.sh") -> int:
    """A run as a process: its arguments parsed, its refusals said, its exit status. `prog` is
    what the usage names."""
    try:
        opts = parse(sys.argv[1:] if argv is None else argv)
    except Usage as e:
        if str(e):
            print(str(e), file=sys.stderr)
        print(USAGE.format(prog), file=sys.stderr)
        return e.code
    # Cleanup (the stage's exit hooks) on the way out however this ends:
    # the web UI stops a session with a SIGHUP to its process group.
    for sig in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(sig, _terminate)
    try:
        return run(opts)
    except StageFailed as e:
        return e.code  # the stage said why
    except Die as e:
        print(f"❌ {e}", file=sys.stderr, flush=True)
        return 1
    except KeyboardInterrupt:
        return 130

