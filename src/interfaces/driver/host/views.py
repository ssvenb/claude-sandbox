#!/usr/bin/env python3
"""The projects' views, for a driver: what a project's plugins show beyond its sessions (its pull
requests with their CI, its branches, a run's demo), as the polling service (services/poll) keeps
it, one view per project however many drivers look; and the jobs that service runs, the only place
it meets a plugin (SEC-30).

    v = connect()                       the polling service of this user: its unit's daemon in HOME
                                        (POLL-01; none is ever started here, SVC-08)
    v.get(P), v.refresh(P, …), v.action(P, plugin, name, arg)
    v.provided(P, name, arg)            an operation an enabled plugin's manifest declares (the github
                                        plugin's forge.create-branch, forge.merge: PLG-55, PLG-68), run as
                                        the one enabled provider's action (PLG-58)
    h = v.hold(); h.want(P, …); h.subscribe(P); for push in h: …   (interfaces/service/host/poll.py)
    w = Watch(v, changed, events=…); w.want(projects); w.view(P); w.close()
                                        projects' views as the service pushes them, wanted
                                        and subscribed to on one connection, made again when lost;
                                        `events(P, events)` told each project's events (POLL-40)

    python -I views.py job paths                       this process's settings and projects
                                                       directories, resolved (POLL-22)
    python -I views.py job catalog P                   project P's plugins, sources, filters,
                                                       declarations; the files they were read from
    python -I views.py job worker P PLUGIN NAME        the source's job worker (POLL-10): the plugin
                                                       loaded once, then a call a line on its input,
                                                       each answered by a line (the service interface's
                                                       jobs.Worker); its part of the view, run in this
                                                       process, which the service kills at the call's
                                                       timeout with whatever it started (POLL-11); for a
                                                       source with an events function, what it returned
                                                       too, and after it the events of a call (POLL-40)
    python -I views.py job action P PLUGIN NAME ARG    one action, ARG as data (POLL-25)
    python -I views.py job view-provide P PLUGIN TYPE WHICH   a token of P's configuration without a role
                                                       from PLUGIN's provider (CRED-11), for the
                                                       credentials service
    python -I views.py job mint|provide|gives …        a run's job of the credentials service's, with
                                                       the run's environment (credentials.py)
    python -I views.py job still-there KIND NAME       of the projects and groups on its input, a JSON list of
                                                       [kind, name, file], which there still are (runs.py),
                                                       for the container program: a JSON list of true or false
    python -I views.py job stage RUN PID               the run's job of the sandbox service's: its
                                                       hooks, with the run's environment (stages.py)

A job prints one JSON line, {"ok": …} or {"error": why}. It works on project P's configuration
without a role (POLL-04), from the service's own environment less every setting of the sandbox's
(POLL-21); a catalog's or an action's in a supervised process of its own which is killed, with
whatever it started, at the call's timeout (the plugin interface's in_process: POLL-10, POLL-11).
"""
from __future__ import annotations

import json
import os
import sys
import threading
from pathlib import Path

if __name__ == "__main__":  # a job, as a process of its own: the core's packages, from this checkout
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from common.host import SANDBOX, Die, as_job, say  # noqa: E402
from interfaces.agent.host.agents import resolve_agent  # noqa: E402
from interfaces.driver.host.auth import apply_auth  # noqa: E402
from interfaces.driver.host.scopes import settings_dir  # noqa: E402
from interfaces.driver.host.config import (apply_settings, check_repo, declared, load_project, project_file,  # noqa: E402
                                           project_group, projects_dir, without_settings)
from interfaces.driver.host import credentials, stages  # noqa: E402
from interfaces.driver.host.runs import environ, still_there_job, view_plugin  # noqa: E402
from interfaces.driver.host.scopes import group_file, system_file  # noqa: E402
from interfaces.plugin.host.api import TIMEOUT, _prctl, in_process, load, part, providers_of, view_env  # noqa: E402
from interfaces.plugin.host.plugins import discover, plugin_root, resolve, workspace_mirrors  # noqa: E402
from interfaces.service.host import poll as _client  # noqa: E402
from interfaces.service.host.poll import signature  # noqa: E402

Failed, Refused = _client.Failed, _client.Refused
JOB = [sys.executable, "-I", str(Path(__file__).resolve()), "job"]
# The core's, which a view has none of or takes from the project alone: never the service's environment's.
CORE = ("REPO_URL", "RUN_BRANCH", "PUSH_PATHS", "PUSH_DENIED_PATHS", "WORKSPACE_MIRRORS", "SANDBOX_ROLE", "SANDBOX_GROUP", "PROJECT_CONFIG_FILE",
        "PROJECT_CONFIG_JSON", "RUN_ID", "RUN_DATE", "RESUME", "SANDBOX_STARTER_ENV", "SANDBOX_DEMO")


def identity(env=None) -> dict:
    """Which settings and projects a process means: its settings directory (SANDBOX_SETTINGS_DIR),
    which the polling service holds a client to (POLL-22), and its projects directory, resolved."""
    env = os.environ if env is None else env
    return {"settings_dir": str(settings_dir(env).resolve()), "projects_dir": str(projects_dir(env).resolve())}


class NotProvided(Refused):
    """No plugin enabled for the project provides the operation asked for (PLG-59), or more than one
    does (PLG-60): nothing was run."""


class NoProvider(NotProvided):
    """No plugin enabled for the project provides the operation asked for (PLG-59): nothing was run."""


class ProviderFailed(Failed):
    """The provider of an operation failed: it raised, said it failed, was killed at its timeout
    (PLG-62), or answered what is not of the operation's declared shape (PLG-61)."""


class Views(_client.Client):
    """The polling service, as a driver asks it."""
    Failed, Refused = Failed, Refused
    NotProvided, NoProvider, ProviderFailed = NotProvided, NoProvider, ProviderFailed

    def provided(self, project: str, name: str, arg):
        """The operation `name` on `project`, with `arg` (data): the fields its provider's manifest
        declares it answers (PLG-55, PLG-68), of the answer of the one plugin enabled for the project
        that provides it, which the polling service runs as its action (PLG-58). NotProvided where none
        or more than one provides it (PLG-59, PLG-60), ProviderFailed where it failed (PLG-61, PLG-62)."""
        view = self.get(project)
        if not isinstance(view, dict) or not isinstance(view.get("provides"), dict):
            view = self.refresh(project)  # its catalog not in yet: waited for (POLL-17)
        provides = view.get("provides") if isinstance(view, dict) else None
        if not isinstance(provides, dict):
            raise Failed(f"what project '{project}'s plugins provide is not known yet: " + "; ".join(map(str, view.get("notes") or [])))
        found = [p for p, ops in provides.items() if isinstance(ops, list) and name in ops]
        if not found:
            raise NoProvider(f"No plugin enabled for project '{project}' provides {name}.")
        if len(found) > 1:
            raise NotProvided(f"A configuration error: more than one plugin enabled for project '{project}' provides "
                              f"{name} ({', '.join(sorted(found))}): switch all but one off.")
        plugin = found[0]
        done = self.action(project, plugin, name, json.dumps(arg, separators=(",", ":")))
        if not isinstance(done, dict) or not done.get("done"):
            message = done.get("message") if isinstance(done, dict) else None
            raise ProviderFailed(" ".join(f"Plugin '{plugin}' failed {name}: {message or 'it said nothing'}".split()))
        declared = ((view.get("operations") or {}).get(plugin) or {}).get(name) or {}
        return answer_of(plugin, name, done.get("result"), declared.get("answers") or {})


def of_type(value, kind: str) -> bool:
    """Whether `value` is of the JSON type `kind` (a manifest's name of it: PLG-68)."""
    if kind == "boolean":
        return isinstance(value, bool)
    if isinstance(value, bool):
        return False
    return {"string": isinstance(value, str), "integer": isinstance(value, int),
            "number": isinstance(value, (int, float)), "object": isinstance(value, dict),
            "array": isinstance(value, list)}.get(kind, False)


def answer_of(plugin: str, name: str, result, answers: dict) -> dict:
    """The fields of a provider's answer to the operation `name` that its manifest declares it answers
    (`answers`: {field: JSON type}, PLG-68), each of its type; ProviderFailed naming the plugin, the
    operation and the field otherwise (PLG-61)."""
    if not isinstance(result, dict):
        raise ProviderFailed(f"Plugin '{plugin}' failed {name}: it answered {type(result).__name__}, not an object"
                             f" with {', '.join(answers)}.")
    for field, kind in answers.items():
        if field not in result or not of_type(result[field], kind):
            said = "lacks" if field not in result else f"has a {type(result[field]).__name__} as"
            raise ProviderFailed(f"Plugin '{plugin}' failed {name}: its answer {said} {field} (a {kind}).")
    return {field: result[field] for field in answers}


def connect(folder=None, env=None) -> Views:
    """The polling service of this user, its socket in $HOME/.local/state/claude-sandbox/poll (of
    `env`'s HOME, or `folder`), greeted with this process's settings directory (or `env`'s: POLL-22).
    No client starts one: its systemd user unit's answers (POLL-01, SVC-08)."""
    return Views(folder, job=JOB, hello=identity(env), env=env)


def kept(last, view):
    """Which of a project's views to keep, `view` having come after `last`: `view`, unless it says
    the project is not described yet (POLL-15: a service started anew, or a catalog run again)
    where `last` was described, and a source of it was not called yet: one whose sources were all
    called and failed says why (POLL-39), and is kept. Its pull requests and their CI, its servers and status commands
    stay what they were until the sources answer again."""
    if isinstance(view, dict) and view.get("described") is False and isinstance(last, dict) \
            and last.get("described") is not False \
            and (not view.get("sources") or any(s.get("last_call") == "not yet" for s in view["sources"])):
        return last
    return view


class Watch:
    """Projects' views as the polling service pushes them (POLL-16), for a driver that reads them
    while it runs: each project `want()` is given is wanted, naming no interval (POLL-06), and
    subscribed to, on one connection held open, which lasts until `close()`. A connection lost
    (the service left, or was replaced by a newer one) is made again at the next `want()`, every
    project wanted and subscribed to anew; meanwhile each view is as it last came, and so it stays
    until a described one comes, or one whose sources all failed (kept()): a new service has none yet
    (POLL-20). What kept it from the service is `error`. `changed(project, view)` is told each view as it is kept (None: the
    project's file is gone), in the order they were kept, from a thread of the connection's own;
    `views` is what it starts from (a driver's, kept from an earlier Watch). `events(project, events)`
    is told the events of a project as the service sends them (POLL-40), from that thread too."""

    def __init__(self, client: Views, changed=None, views: dict | None = None, events=None):
        self.client, self.changed, self.events = client, changed, events
        self.lock = threading.Lock()     # over what follows
        self.asking = threading.Lock()   # one want() at a time
        self.telling = threading.Lock()  # one tell at a time, each the view kept then: none older after a newer
        self.views: dict = dict(views or {})  # project: its view, as it was kept
        self.held = None                 # the connection, while there is one
        self.asked: set = set()          # the projects wanted and subscribed to on it
        self.pushes: dict = {}           # project: how many of its views were pushed (an answer older than one is dropped)
        self.error: str | None = None
        self.closed = False

    def view(self, project: str):
        with self.lock:
            return self.views.get(project)

    def want(self, projects) -> None:
        """Each of `projects` wanted and subscribed to, those not yet on the connection there is, or
        all of them on one made now. A project the service refuses (its file went meanwhile) is
        left out; a service that cannot be reached is `error`, its connection made again next time."""
        with self.asking:
            for project in sorted(set(projects)):
                with self.lock:
                    if self.closed:
                        return
                    held = self.held
                    if held is not None and project in self.asked:
                        continue
                try:
                    if held is None:
                        held = self._open()
                    with self.lock:
                        before = self.pushes.get(project, 0)
                    held.want(project)
                    view = held.subscribe(project)
                except ValueError:  # not a project of its directory (any more): nothing to watch
                    continue
                except (Failed, Refused, OSError) as e:
                    self._lost(held, str(e) or type(e).__name__)
                    return
                with self.lock:
                    if self.held is not held:
                        return  # lost meanwhile: made again next time
                    self.asked.add(project)
                    self.error = None
                    if self.pushes.get(project, 0) != before:
                        continue  # a newer view came first
                    self.views[project] = kept(self.views.get(project), view)
                self._tell(project)

    def _open(self):
        held = self.client.hold()
        with self.lock:
            if self.closed:
                held.close()
                raise Failed("closed")
            self.held, self.asked = held, set()
        threading.Thread(target=self._read, args=(held,), daemon=True).start()
        return held

    def _read(self, held):
        for push in held:
            project = push.get("project")
            if isinstance(project, str) and isinstance(push.get("events"), list):
                with self.lock:
                    if self.held is not held:
                        return
                if self.events is not None:
                    self.events(project, push["events"])  # a project's events (POLL-40): no view of it
                continue
            if not isinstance(project, str) or not ("view" in push or push.get("gone")):
                continue
            with self.lock:
                if self.held is not held:
                    return
                self.pushes[project] = self.pushes.get(project, 0) + 1
                view = None if push.get("gone") else push.get("view")
                if view is None:
                    self.views.pop(project, None)
                    self.asked.discard(project)
                else:
                    self.views[project] = kept(self.views.get(project), view)
            self._tell(project)
        self._lost(held, "the polling service hung up")

    def _lost(self, held, why: str) -> None:
        with self.lock:
            if held is not None and self.held is not held:
                return
            self.held, self.asked = None, set()
            if not self.closed:
                self.error = why
        if held is not None:
            held.close()

    def _tell(self, project):
        """The driver told the project's view as it is kept now: whichever thread tells last tells
        the newest, so the driver's copy is never left older than this one's."""
        if self.changed is None:
            return
        with self.telling:
            with self.lock:
                view = self.views.get(project)
            self.changed(project, view)

    def close(self) -> None:
        """Its wants and subscriptions end (POLL-07)."""
        with self.lock:
            self.closed = True
            held, self.held = self.held, None
        if held is not None:
            held.close()


# --- the jobs ------------------------------------------------------------------------------------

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
        self.file = project_file(env, name)
        env["PROJECT_CONFIG_FILE"] = str(self.file)
        # What the configuration is read from, as it is before it is read: a change after is seen (POLL-05).
        group = project_group(env, name)
        self.files = {str(f): signature(str(f)) for f in (self.file, system_file(env), *([group_file(env, group)] if group else []))}
        project = _configuration(env)
        env["SANDBOX_ROLE"], env["SANDBOX_GROUP"] = "", project.group
        apply_settings(env, project, {})
        check_repo(name, env.get("REPO_URL", ""))
        self.repo = env["REPO_URL"] = env.get("REPO_URL", "").strip()
        self.agent = resolve_agent(env)
        env["AGENT"] = self.agent.name
        self.root = plugin_root()
        self.enabled = resolve(discover(self.root), env, project, self.agent.name)
        env["SANDBOX_DEMO"] = "0"
        env["SANDBOX_SETTINGS_DIR"] = str(settings_dir(env))  # AUTH-24
        self.notes: list[str] = []  # what the view says of the project itself
        try:
            apply_auth(env, [(p.name, p.settings) for p in self.enabled]
                       + [(f"agents/{self.agent.name}", self.agent.manifest.get("settings") or [])])
        except Die as e:  # a project that cannot start a run yet (no App key, say) still has pull requests to show
            self.notes.append(f"Its authentications: {e}")
        self.env = environ(env, config=project.config, agent_dir=self.agent.dir,
                           enabled=[p.name for p in self.enabled], resume="0")

    def plugin(self, name: str):
        found = next((p for p in self.enabled if p.name == name), None)
        if found is None:
            raise Die(f"Plugin '{name}' is not enabled for this project.")
        return found

    def loaded(self, name: str):
        """Plugin `name`'s plugin.py loaded (runs.view_plugin); None for a plugin without one."""
        p = self.plugin(name)
        return view_plugin(p, self.root) if p.python else None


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
    return {"agent": ctx.agent.name, "repo": ctx.repo, "plugins": plugins, "sources": sources, "files": ctx.files, "notes": ctx.notes,
            # The token providers of the configuration without a role, for the credentials service (CRED-13).
            "providers": providers_of(loaded),
            # Where a run's /workspace is on this machine (its mirror), `{run_id}` standing for the run.
            "checkout": f"{workspace_mirrors(ctx.env)}/*-{{run_id}}"}


def worker(name: str, plugin: str, source_: str) -> int:
    """Project `name`'s plugin's source `source_`'s job worker (POLL-10): its plugin loaded once, in
    this process, then each call a line on its standard input answered by a line on its standard
    output, {"ok": its part of the view} or {"error": why}, after a first line {"ready": true}
    ({"error": why}, and its end, where the plugin or its source could not be had). What the plugin's
    code prints, and what it starts reads and writes, are nothing of the calls': its standard output
    goes to the standard error, its input is /dev/null. It is the subreaper of what its calls start,
    so that the service that ends it ends that too (POLL-11, POLL-36)."""
    calls = os.fdopen(os.dup(0), "rb")
    answers = os.dup(1)
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    os.close(null)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    _prctl()(36, 1)  # PR_SET_CHILD_SUBREAPER: an orphan of a call's is this worker's, killed with it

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
                view = view_env(api, ctx.env, name, JOB)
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
        _reap()
    return 0


def _reap() -> None:
    """The ended processes this worker adopted (a subreaper's), reaped between two calls."""
    while True:
        try:
            pid, _ = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            return
        if pid == 0:
            return


def action(name: str, plugin: str, action_: str, arg: str, environ_: dict | None = None):
    """One action of project `name`'s plugin with `arg`, as data (PLG-27): returns where it did
    it, with what the action returned (JSON, None for nothing), raises with what failed (PLG-28)."""
    ctx = Context(name, environ_)
    api = ctx.loaded(plugin)
    fn = api and api.actions.get(action_)
    if fn is None:
        raise Die(f"Plugin '{plugin}' registered no action '{action_}'.")
    return fn(view_env(api, ctx.env, name, JOB), arg)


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
    return credentials.provided(fn(credentials.request(plugin, ctx.root / plugin, kind, which, env, without_role=True)))


def job(argv: list[str]) -> dict:
    """What a job answers: {"ok": …} or {"error": why}. Whatever reads a project's configuration
    or runs a plugin's code runs supervised, under the call's timeout."""
    kind, args = (argv[0], argv[1:]) if argv else ("", [])
    try:
        if kind in ("catalog", "action"):  # a plugin's code reads os.environ too (POLL-21)
            bare = without_settings(dict(os.environ), declared(os.environ))
            os.environ.clear()
            os.environ.update(bare)
        if kind == "paths" and not args:
            return {"ok": identity()}
        if kind == "catalog" and len(args) == 1:
            return {"ok": in_process(lambda: catalog(args[0]), TIMEOUT)}
        if kind == "action" and len(args) == 4:
            done = in_process(lambda: action(*args), TIMEOUT)
            return {"ok": {} if done is None else done}
        return {"error": f"no such job: {kind!r} with {len(args)} arguments"}
    except Exception as e:  # noqa: BLE001 - whatever it was, the service says it
        return {"error": str(e) or type(e).__name__}


def main(argv: list[str]) -> int:
    if not argv or argv[0] != "job":
        say("usage: views.py job paths | catalog P | worker P PLUGIN NAME | action P PLUGIN NAME ARG",
            file=sys.stderr)
        return 2
    as_job()  # LOG-16: no info or debug line on its standard error
    os.chdir(SANDBOX)
    if argv[1:2] and argv[1] in credentials.RUN_JOBS:  # a run's job: the run's environment, as it is
        return credentials.run_job(argv[1:])
    if argv[1:2] == ["stage"]:  # the run's job of the sandbox service (SBX-01): its hooks, with the run's environment
        return stages.job(argv[2:])
    if argv[1:2] == ["still-there"] and len(argv) == 4:  # the container program's question (INST-136), in the run's process's environment
        return credentials.answer_job(lambda: still_there_job(*argv[2:]))
    if argv[1:2] == ["worker"] and len(argv) == 5:  # a source's job worker (POLL-10), the service's environment less the sandbox's settings (POLL-21)
        bare = without_settings(dict(os.environ), declared(os.environ))
        os.environ.clear()
        os.environ.update(bare)
        return worker(*argv[2:])
    if argv[1:2] == ["view-provide"] and len(argv) == 6:  # the configuration without a role (POLL-21)
        bare = without_settings(dict(os.environ), declared(os.environ))
        os.environ.clear()
        os.environ.update(bare)
        return credentials.answer_job(lambda: view_provide(*argv[2:]))
    sys.stdout.write(json.dumps(job(argv[1:]), separators=(",", ":"), ensure_ascii=False) + "\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
