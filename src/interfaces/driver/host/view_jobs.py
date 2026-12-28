"""The polling service's jobs (jobs.py): a project's plugins and what they registered (catalog), a source's calls
(worker), an action, a status command, a token of a view's (view-provide), each on the project's configuration without a role
(POLL-04), from the stack's executor's environment less every setting of the sandbox's (POLL-21). The plugins' code finds the authentications that the configuration
names in a settings directory of the job's own (AUTH-24), which goes with the job (executor.py's `apart`)."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from common.host import Die
from interfaces.agent.host.agents import resolve_agent
from interfaces.plugin.host.api import TIMEOUT, in_process, load, part, providers_of, view_env
from interfaces.plugin.host.plugins import discover, plugin_root, resolve

from . import auth, config, entered, plan, run_jobs
from .config import apply_settings, check_repo, declared, load_project, project_group, project_there, without_settings
from .runs import environ

# The core's, which a view has none of or takes from the project alone: never the executor's environment's.
CORE = ("REPO_URL", "RUN_BRANCH", "PUSH_PATHS", "PUSH_DENIED_PATHS", "SANDBOX_ROLE", "SANDBOX_GROUP", "PROJECT_CONFIG_FILE",
        "PROJECT_CONFIG_JSON", "RUN_ID", "RUN_DATE", "RESUME", "SANDBOX_DEMO")


def _configuration(env: dict):
    """The project's configuration without a role (POLL-04): the one place it is loaded, for the jobs."""
    return load_project(env, without_role=True)


class Context:
    """Project `name`'s configuration without a role (POLL-04), as its sources and actions see it,
    from `environ_` (this process's) less every setting of the sandbox's (POLL-21)."""

    def __init__(self, name: str, environ_: dict | None = None):
        base = dict(os.environ if environ_ is None else environ_)
        env = without_settings(base, declared(base))
        for core in CORE:
            env.pop(core, None)
        env["PROJECT_CONFIG_FILE"] = project_there(env, name)
        project = _configuration(env)
        env["SANDBOX_ROLE"], env["SANDBOX_GROUP"] = "", project.group
        apply_settings(env, project, {})
        check_repo(name, env.get("REPO_URL", ""))
        self.repo = env["REPO_URL"] = env.get("REPO_URL", "").strip()
        self.agent = resolve_agent(env)
        env["AGENT"] = self.agent.name
        self.root = plugin_root()
        self.enabled = resolve(discover(self.root), env, project, self.agent.name, self.agent.manifest.get("features", ()))
        env["SANDBOX_DEMO"] = "0"
        env["SANDBOX_SETTINGS_DIR"] = str(entered.settings_dir())  # AUTH-24
        self.notes: list[str] = []  # what the view says of the project itself
        owners = [config.Owner(("agents", self.agent.name), self.agent.manifest), *(config.Owner(("plugins", p.name), {"settings": p.settings}) for p in self.enabled)]
        try:
            auth.apply_auth(env, [(p.name, p.settings) for p in self.enabled]
                            + [(f"agents/{self.agent.name}", self.agent.manifest.get("settings") or [])])
        except Die as e:  # a project that cannot start a run yet (no App key, say) still has pull requests to show
            self.notes.append(f"Its authentications: {e}")
        self.names, minted = plan.names(env, project, owners)
        entered.laid_out(env, self.names, minted)
        self.env = environ(env, config=project.config, agent_dir=self.agent.dir,
                           enabled=[p.name for p in self.enabled], resume="0")

    def plugin(self, name: str):
        found = next((p for p in self.enabled if p.name == name), None)
        if found is None:
            raise Die(f"Plugin '{name}' is not enabled for this project.")
        return found

    def loaded(self, name: str):
        """Plugin `name`'s plugin.py loaded; None for a plugin without one."""
        p = self.plugin(name)
        return load(p, self.root) if p.python else None


def read_from(name: str, names=(), environ_: dict | None = None) -> dict:
    """What project `name`'s configuration without a role is made of, with the authentications `names`: the version that each had as it was read, None for one that
    is not there (USR-09, POLL-27)."""
    env = dict(os.environ if environ_ is None else environ_)
    group = project_group(env, name)
    return {one: entered.of(env).version(one) for one in (f"project:{name}", "system", *([f"group:{group}"] if group else []), *(f"auth:{n}" for n in names))}


def cataloged(name: str) -> dict:
    """The catalog's verdict: {"ok": catalog(), its `files` among it} or {"error": why, "files"}: what it was made of, as that was when it was
    read, so that a change since is told of (USR-09)."""
    files = read_from(name)
    try:
        found = in_process(lambda: catalog(name), TIMEOUT)
        return {"ok": {**found, "files": read_from(name, found.pop("authentications"))}}
    except Exception as e:  # noqa: BLE001 - whatever it was, the service says it
        return {"error": str(e) or type(e).__name__, "files": files}


def catalog(name: str, environ_: dict | None = None) -> dict:
    """Project `name`'s enabled plugins in priority order: a plugin.py's registrations (a register
    that raises is a note naming the plugin: PLG-17)."""
    ctx = Context(name, environ_)
    plugins, sources, loaded = [], [], {}
    for p in ctx.enabled:
        entry = {"name": p.name, "declarations": {}, "filters": [], "notes": [], "actions": [], "provides": [],
                 "operations": {}}
        if p.python:
            try:
                api = load(p, ctx.root)
            except Die as e:
                entry["notes"].append(str(e))
            else:
                loaded[p.name] = api
                entry.update(declarations=api.declarations(), filters=api.filters, actions=sorted(api.actions),
                             provides=list(api.provides), operations={n: api.operations[n] for n in api.provides})
                # A source with an events function: the event names its manifest declares for it (POLL-42).
                sources += [{"plugin": p.name, "name": n, "seconds": s.seconds, "timeout": s.timeout,
                             **({"events": list(api.declared_events[n])} if n in api.event_fns else {})}
                            for n, s in api.sources.items()]
        plugins.append(entry)
    return {"agent": ctx.agent.name, "repo": ctx.repo, "plugins": plugins, "sources": sources, "notes": ctx.notes, "authentications": ctx.names,
            # The token providers of the configuration without a role, for the credentials service (CRED-13).
            "providers": providers_of(loaded)}


def worker(name: str, plugin: str, source_: str) -> int:
    """Project `name`'s plugin's source `source_`'s job worker (POLL-10): its plugin loaded once, in
    this process, then each call a line on its standard input answered by a line on its standard
    output, {"ok": its part of the view} or {"error": why}, after a first line {"ready": true}
    ({"error": why}, and its end, where the plugin or its source could not be had). What the plugin's
    code prints, and what it starts reads and writes, are nothing of the calls': its standard output
    goes to the standard error, its input is /dev/null. What its calls start runs on with it, and ends with it
    (POLL-36: its executor's to end)."""
    calls = os.fdopen(os.dup(0), "rb")
    answers = os.dup(1)
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    os.close(null)
    os.dup2(2, 1)
    sys.stdout = sys.stderr

    def answer(value) -> None:
        try:
            data = json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode() + b"\n"
        except (TypeError, ValueError) as e:
            data = json.dumps({"error": f"returned what is not JSON ({e})"}).encode() + b"\n"
        while data:
            data = data[os.write(answers, data):]

    try:
        ctx = Context(name)
        api = ctx.loaded(plugin)
        if api is None or source_ not in api.sources:
            raise Die(f"Plugin '{plugin}' has no source '{source_}'.")
    except BaseException as e:  # noqa: BLE001 - whatever it was, the service says it
        answer({"error": str(e) or "it failed without saying why"})
        return 0
    answer({"ready": True})
    for line in calls:
        try:
            try:
                request = json.loads(line)
            except ValueError:
                request = {}
            if isinstance(request, dict) and isinstance(request.get("events"), list) and len(request["events"]) == 2:
                # The source's events function (POLL-40): fn(previous, current), what it returns as it is.
                fn = api.event_fns.get(source_)
                if fn is None:
                    raise Die(f"Plugin '{plugin}' attaches no events function to its source '{source_}'.")
                said = {"ok": fn(*request["events"])}
            else:
                view = view_env(api, ctx.env, name)
                result = api.sources[source_].fn(view)
                if result is not None and not isinstance(result, dict):  # no part of a view: failed (POLL-12)
                    raise Die(f"returned {type(result).__name__}, not its part of the view.")
                out = part(plugin, result, f"Plugin '{plugin}': source '{source_}'", api.dir, api.on_status_argv is not None)
                out["notes"] = [*map(str, view.notes), *out["notes"]]
                # What it returned as it did, too, where an events function takes it (POLL-40).
                said = {"ok": {"part": out, "raw": result or {}}} if isinstance(request, dict) and request.get("raw") else {"ok": out}
        except BaseException as e:  # noqa: BLE001 - whatever it was, the service says it
            said = {"error": str(e) or type(e).__name__}
        for stream in (sys.stdout, sys.stderr):
            stream.flush()
        answer(said)
    return 0


def action(name: str, plugin: str, action_: str, arg: str, environ_: dict | None = None):
    """One action of project `name`'s plugin with `arg`, as data (PLG-27): returns where it did
    it, with what the action returned (JSON, None for nothing), raises with what failed (PLG-28)."""
    ctx = Context(name, environ_)
    api = ctx.loaded(plugin)
    fn = api and api.actions.get(action_)
    if fn is None:
        raise Die(f"Plugin '{plugin}' registered no action '{action_}'.")
    done = fn(view_env(api, ctx.env, name), arg)
    return {} if done is None else done


def status(name: str, plugin: str):
    """The plugin's status command (POLL-44), which this process becomes, the change of status on its standard input: the
    one register(api) declared, else the one a source of the plugin's returns, which only its call says."""
    ctx = Context(name)
    api = ctx.loaded(plugin)
    argv = api and api.on_status_argv
    for source in (api.sources.values() if api and not argv else ()):
        said = part(plugin, source.fn(view_env(api, ctx.env, name)), f"Plugin '{plugin}': source '{source.name}'", api.dir)
        argv = (said.get("on_status") or {}).get(plugin)
        if argv:
            break
    if not argv:
        raise Die(f"Plugin '{plugin}' declares no status command.")
    os.chdir(Path.home())
    os.execvp(argv[0], argv)


def view_provide(name: str, plugin: str, kind: str, which: str):
    """A token of project `name`'s configuration without a role from `plugin`'s provider of type
    `kind` (CRED-11): what the credentials service runs for a polling job's token request."""
    ctx = Context(name)
    found = ctx.plugin(plugin)
    if not found.python:
        raise Die(f"Plugin '{plugin}' provides no {kind} tokens.")
    api = load(found, ctx.root)
    fn = next((mint for k, mint, _, _ in api.providers if k == kind), None)
    if fn is None:
        raise Die(f"Plugin '{plugin}' provides no {kind} tokens.")
    env = {k: v for k, v in ctx.env.items() if k not in ("RUN_ID", "RUN_DATE", "RESUME")}
    return run_jobs.provided(fn(run_jobs.request(plugin, ctx.root / plugin, kind, which, env, without_role=True)))
