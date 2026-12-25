#!/usr/bin/env python3
"""Layer 3, the polling service, host side: one daemon per user, in a container of its own (POLL-01),
on the service interface (src/services/interface), which runs the sources of the enabled plugins of
every project its clients ask about, and keeps each project's view, in its memory alone (POLL-20).
It knows no plugin and runs nothing of one itself (SEC-30, SEC-81): every catalog, source call,
action, status command and suggestion is a job it names by its kind, which the user's job executor runs
(POLL-31, SVC-41) with its own environment less the sandbox's settings (POLL-21), and a plugin's as that
plugin (`plugin:<name>`, POLL-32):

    paths                      {projects_dir, settings_dir}: this service's, resolved, asked as it starts; it serves
                               meanwhile, and holds the requests that need them (POLL-46, POLL-47). A client's
                               settings directory must be its (POLL-22)
    catalog P                  a job of its own (POLL-10): {agent, repo, checkout, notes, plugins: [{name,
                               declarations, filters, notes, actions}], sources: [{plugin, name, seconds,
                               timeout}], files: {path: version}}: the user's files it was read from, which the user's
                               executor then watches for this service (USR-05, USR-09), which opens none of them (USR-01); the
                               versions are the executor's, null for one that is not there: the project's own is gone (POLL-27)
    worker P PLUGIN SOURCE     the source's job worker (POLL-10, POLL-33): one long-lived process that
                               loaded the plugin once and runs its calls one at a time, each a line on
                               its input answered by a line (jobs.Worker); killed with what it started
                               at a call's timeout (POLL-11), once its call has returned after the
                               catalog was made anew (POLL-34), once no want names its source and it
                               runs no call (POLL-37), once its project's file is gone or this daemon
                               ends (POLL-38)
    action P PLUGIN NAME ARG   a job of its own (POLL-10)
    status P PLUGIN            the plugin's status command, a session's change of status on its input (POLL-44)
    suggest PLUGIN GROUP       the plugin's `suggest`, a setting's value on its input (POLL-45)

Its ops, each the driver's alone (POLL-01; the service interface's wire, hello first):

    hello {settings_dir?, projects_dir?}  the service's hello; a client of another settings directory
                                        than this service's is refused, both paths named, and its
                                        connection ended (POLL-22)
    get {project}                       the view as last composed, without waiting (POLL-14)
    subscribe {project}                 (a stream) the view; then an event {project, view} each time it
                                        changes (POLL-16), {project, gone: true} once its file is gone,
                                        and {project, events: [{name, branch, fields}]} each time a
                                        source's events function returns some (POLL-40), sent once
    want {project, plugin?, source?, seconds?}
                                        {}; the project's sources (the plugin's, those of the name)
                                        run at least every `seconds` (2..3600: POLL-08) while the
                                        connection is open (POLL-06, POLL-07)
    refresh {project, plugin?, source?} the view once each source called has answered or been killed
                                        (POLL-17) and it has them; REBUILD s later, as it is, with a note
    action {project, plugin, name, arg?} {done, message, result}: `result` what the action returned
                                        where it was done; then that plugin's sources are called
                                        (POLL-18); refused for a plugin not enabled, or an action it
                                        did not register (POLL-19)
    status {project, run_id, session, url, status?, before?}
                                        {}; a session's status changed: each status command of the project's
                                        view run once with it (POLL-44)
    suggest {plugin, group, value}      the JSON object the plugin's `suggest` prints (POLL-45); `value` JSON text

A project is polled from its first ask until its file is gone or the service leaves (POLL-03). A view
is what compose.py makes of the sources' last results, in the catalog's order, with the catalog's
agent, plugins and repo, `described`: whether a source of the project has answered yet (POLL-15),
and `sources`: how each source's last call went (POLL-39), [{plugin, source, last_call: "succeeded" |
"failed" | "not yet", error?}], so that a client never takes a failed source's kept result for a fresh one.
"""
from __future__ import annotations

import json
import os
import queue
import re
import sys
import threading
import time
from pathlib import Path

if __name__ == "__main__":  # as its container runs it: the core's packages, from this checkout
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from common.host import Repeated, failed_command, get_logger  # noqa: E402
from services.interface.server import CALLERS, Ending, Error, Service  # noqa: E402
from services.interface.server.jobs import UNHEARD, USERS, UserFiles, Worker  # noqa: E402
from services.poll.host import compose  # noqa: E402

SECONDS = (2, 3600)  # a want's interval, clamped to these (POLL-08)
TIMEOUT = 30         # seconds an action, and a catalog, may take (POLL-11)
SIXTY = 60           # seconds a status command and a suggestion may take (POLL-44, POLL-45)
READY = 30           # seconds a source's job worker may take to load its plugin
RETRY = 60           # seconds before a catalog that failed is run again (sooner where its files change)
TICK = 1.0           # seconds between looks at the projects when nothing is due sooner
ARG = 1 << 16        # the longest action argument taken
LOG = get_logger("polling service")  # its diagnostics (LOG-08): the service's own
BACKLOG = 1000       # pushes a subscriber may be behind: past it, its stream ends
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")  # a plugin's, a source's, an action's
NOT_DESCRIBED = "Not described yet: no source of the project has answered."
STILL_COMPOSING = "Still being composed: this is the view as it was."
REBUILD = 15         # seconds a refresh waits for the view to have its calls' results


def clamp(seconds) -> float:
    """A want's interval, within SECONDS (POLL-08). ValueError for what is no number."""
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or seconds != seconds:
        raise ValueError(f"an interval is a number of seconds, not {seconds!r}")
    return float(min(max(seconds, SECONDS[0]), SECONDS[1]))


def shapeless(events) -> str | None:
    """Why what an events function returned is not a list of events of PLG-69's shape ({name, branch,
    fields}: name and branch non-empty strings, fields an object with `head` a string), None where it is."""
    if not isinstance(events, list):
        return f"it returned {type(events).__name__}, not a list of events"
    for k, e in enumerate(events):
        if not isinstance(e, dict):
            return f"its event {k} is {type(e).__name__}, not an object"
        for key in ("name", "branch"):
            if not isinstance(e.get(key), str) or not e[key]:
                return f"its event {k} has no {key} (a non-empty string)"
        if not isinstance(e.get("fields"), dict):
            return f"its event {k} has no fields (an object)"
        if not isinstance(e["fields"].get("head"), str) or not e["fields"]["head"]:
            return f"its event {k}'s fields have no head (a non-empty string)"
    return None


# --- what it keeps --------------------------------------------------------------------------------

class Source:
    """A source of a project, its last result (POLL-12) and its job worker (POLL-10)."""

    def __init__(self, plugin: str, name: str, seconds: float, timeout: float):
        self.plugin, self.name, self.seconds, self.timeout = plugin, name, seconds, timeout
        self.result: dict | None = None  # its last answer
        self.note: str | None = None     # why its last call failed, as the view's notes say it
        self.why: str | None = None      # why its last call failed, as the view's sources say it (POLL-39)
        self.running = False
        self.again = False               # a refresh or an action asked for a call
        self.last: float | None = None   # when its last call started
        self.ended: float | None = None  # when the last call that ended started
        self.worker: Worker | None = None
        self.generation = -1             # of the catalog its worker was made from
        self.failing: Repeated | None = None  # its poll, a repeated operation (LOG-34..LOG-37)
        self.events: list | None = None  # the event names its manifest declares, where it has an events function (POLL-42)
        self.previous: dict | None = None  # what its last call that answered returned, kept across catalogs made anew (POLL-41)
        self.events_note: str | None = None  # why its events function's last call failed (POLL-43)

    def interval(self, wants) -> float:
        """The shortest of its own interval (the catalog's) and the open wants' for it (POLL-06)."""
        shortest = self.seconds
        for w in wants:
            if w.seconds is not None and w.matches(self):
                shortest = min(shortest, w.seconds)
        return shortest


class Want:
    def __init__(self, plugin, source, seconds):
        self.plugin, self.source, self.seconds = plugin, source, seconds

    def matches(self, s: Source) -> bool:
        return (self.plugin is None or self.plugin == s.plugin) and (self.source is None or self.source == s.name)


class Project:
    def __init__(self, name: str):
        self.name = name
        self.catalog: dict | None = None
        self.generation = 0                # how many catalogs it took: a worker of an older one is ended (POLL-34)
        self.error: str | None = None      # why its last catalog failed
        self.failing = Repeated(LOG, f"project {name}: its catalog")  # a repeated operation (POLL-26, LOG-34..LOG-36)
        self.file = ""                     # its file's path
        self.files: list = []              # the paths of what the catalog was read from
        self.mark = 0                      # UserFiles.mark() before it was
        self.cataloging = False
        self.retry = 0.0                   # when a failed catalog runs again
        self.sources: dict[tuple, Source] = {}
        self.wants: list[Want] = []
        self.subscribers: set = set()      # each subscriber's queue of pushes
        self.view: dict = {}
        self.good: dict | None = None      # the last view composed without a failure
        self.dirty = False                 # to be composed anew
        self.composing = False
        self.clean = True                  # its last build had no failure: an unchanged answer needs none
        self.gone = False


def bad(fn):
    """An op whose ValueError is the request's fault: answered with the kind bad_request (POLL-19)."""
    def op(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except ValueError as e:
            raise Error("bad_request", str(e)) from None
    op.__name__ = fn.__name__
    return op


# --- the service ----------------------------------------------------------------------------------

class Poll(Service):
    """The polling service: its ops on the service interface, its projects, and their jobs and job workers."""

    def __init__(self):
        super().__init__("poll", log=LOG, has_jobs=True)
        self.projects_dir = self.settings_dir = ""
        self.asking, self.unknown = False, None  # whether they are being asked for; why the last try failed
        self.learning = Repeated(LOG, "learning its projects and settings directories")
        self.runner = compose.Runner()  # its composers' jq
        self.files = UserFiles(self.jobs, self._told)
        self.plock = threading.RLock()
        self.changed = threading.Condition(self.plock)  # a project's state changed: whoever waits looks again
        self.projects: dict[str, Project] = {}
        self.workers: set = set()  # every job worker it started that runs
        self.closing = threading.Event()
        optional = ("string", False)
        self.op("hello", args={"settings_dir": optional, "projects_dir": optional}, callers=CALLERS)(self._hello)
        self.op("get", args={"project": "string"})(bad(self.get))
        self.op("subscribe", args={"project": "string"}, stream=True)(self.subscribe)
        self.op("want", args={"project": "string", "plugin": optional, "source": optional,
                              "seconds": ("number", False)})(bad(self.want))
        self.op("refresh", args={"project": "string", "plugin": optional, "source": optional})(bad(self.refresh))
        self.op("action", args={"project": "string", "plugin": "string", "name": "string", "arg": optional})(bad(self.action))
        self.op("status", args={"project": "string", "run_id": "string", "session": "string", "url": "string", "status": optional,
                                "before": optional})(bad(self.status))
        self.op("suggest", args={"plugin": "string", "group": "string", "value": "string"})(bad(self.suggest))

    # --- starting and stopping ---------------------------------------------------------------------

    def serve(self) -> None:
        threading.Thread(target=self._schedule, daemon=True, name="schedule").start()
        self._ask_paths()
        super().serve()

    def _ask_paths(self) -> None:
        """Its directories asked for (POLL-46), unless they are known, or being asked for."""
        with self.plock:
            if self.settings_dir or self.asking:
                return
            self.asking, self.unknown = True, None

        def ask():
            why = None
            try:
                paths = self._job("paths", [], None)
                found = str(paths["projects_dir"]), str(paths["settings_dir"])
                self.learning.succeeded("they are known")
            except (Error, KeyError, TypeError) as e:
                why = e if isinstance(e, Error) else Error("failed", f"the job answered no paths: {e}")
                self.learning.failed(why.message, "it asks again with the next request that needs them, or once an executor connects")
            with self.plock:
                self.asking, self.unknown = False, why
                if why is None:
                    self.projects_dir, self.settings_dir = found
                self.changed.notify_all()
        threading.Thread(target=ask, daemon=True, name="paths").start()

    def connected(self, identity: str) -> None:
        self._ask_paths()  # POLL-47
        if identity == USERS:
            self.files.connected()

    def _told(self, path: str, version) -> None:
        """One of the files the catalogs were read from changed (POLL-05), or is there no more: a project's own is the project's end (POLL-27)."""
        with self.plock:
            for p in list(self.projects.values()):
                if version is None and p.file == path:
                    self._drop(p)
            self.changed.notify_all()

    def stale(self, p: "Project") -> bool:
        """Whether a file the project's catalog was read from changed since (POLL-05)."""
        return not self.files.fresh(p.files, p.mark)

    def held(self, call) -> None:
        """A request that needs the service's directories, held until it knows them (POLL-46), or failed with why it does
        not (POLL-47); refused, and its connection ended, where its client's settings directory is another (POLL-22)."""
        self._ask_paths()
        with self.plock:
            self.changed.wait_for(lambda: self.settings_dir or not self.asking or self.closing.is_set())
            if not self.settings_dir:
                raise Error("failed", "the polling service does not know its projects and settings directories: "
                                      f"{self.unknown.message if self.unknown else 'it is leaving'}")
        self.same_settings(call.client.get("settings_dir"))

    def same_settings(self, theirs) -> None:
        if theirs is not None and theirs != self.settings_dir:
            raise Ending("refused", f"Refused: this client's settings directory is {theirs}, the polling "
                                    f"service's {self.settings_dir} (SANDBOX_SETTINGS_DIR)")

    def op(self, name, args=None, callers=("driver",), stream=False):
        """As the service interface's, but that a request which names a project, or whose client named a settings
        directory, is held for the service's own."""
        def register(fn):
            if name in ("hello", "ping", "jobs", "job"):
                return declare(fn)

            def hold(call, given):
                if "project" in given or "settings_dir" in call.client:
                    self.held(call)

            def streamed(call, **given):
                hold(call, given)
                yield from fn(call, **given)

            def asked(call, **given):
                hold(call, given)
                return fn(call, **given)
            return declare(streamed if stream else asked)
        declare = super().op(name, args, callers, stream)
        return register

    def stop(self, why: str = "asked to") -> None:
        """No more requests; every job worker ended with what it started (POLL-38), every stream
        ended. What it knew is gone with it (POLL-20)."""
        with self.plock:
            self.closing.set()
            workers = list(self.workers)
            self.workers.clear()
            for p in self.projects.values():
                for q in p.subscribers:
                    q.put(None)
            self.changed.notify_all()
        for w in workers:
            w.stop()
        self.runner.stop()  # the composers' jq, killed and reaped: before the socket goes, which ends the process
        super().stop(why)

    # --- jobs ------------------------------------------------------------------------------------

    def _job(self, kind: str, args: list[str], plugin: str | None):
        """A job of its own (a catalog, an action, the paths), held to TIMEOUT and run as the plugin `plugin`
        (POLL-32, SVC-45): what it answered; Error where it failed."""
        said = self.jobs.run(kind, args, caller=plugin and f"plugin:{plugin}", timeout=TIMEOUT)
        if not isinstance(said, dict) or not ("ok" in said or "error" in said):
            raise Error("failed", "the job answered no verdict")
        if "error" in said:
            e = Error("failed", str(said["error"]))
            e.files = said.get("files")  # a catalog's: what it was read from all the same
            raise e
        return said["ok"]

    def _worker(self, p: Project, s: Source) -> Worker:
        """The source's job worker: the one there, made from the project's catalog as it is now, or
        one started now (POLL-33). Error where none could be started."""
        with self.plock:
            w, generation = s.worker, p.generation
            if w is not None and w.alive and s.generation == generation:
                return w
            s.worker = None
        if w is not None:
            self._retire(w)
        w = Worker(self.jobs, "worker", [p.name, s.plugin, s.name], f"plugin:{s.plugin}", READY)
        with self.plock:
            if self.closing.is_set():
                w.stop()
                raise Error("failed", "the polling service is leaving")
            self.workers.add(w)
            s.worker, s.generation = w, generation
        return w

    def _retire(self, w: Worker) -> None:
        """A job worker ended, with every process it started (POLL-34, POLL-37, POLL-38)."""
        with self.plock:
            self.workers.discard(w)
        w.stop()

    # --- the ops -----------------------------------------------------------------------------------

    def _hello(self, call, settings_dir=None, projects_dir=None):
        if settings_dir is not None:
            call.client["settings_dir"] = settings_dir
            if self.settings_dir:
                self.same_settings(settings_dir)
        return self.hello()

    def ask(self, name) -> Project:
        """Project `name` of the projects directory, polled from now on (POLL-03). ValueError for
        a name that is none of its files (POLL-25): the user's executor says whether it is there, of one not polled yet (POLL-48)."""
        if not isinstance(name, str) or not name or "/" in name or "\0" in name or name.startswith(".") or len(name) > 200:
            raise ValueError(f"not a project's name: {name!r}")
        with self.plock:
            if name in self.projects:
                return self.projects[name]
        file = os.path.join(self.projects_dir, f"{name}.json")
        if self.files.look(file) is None:
            raise ValueError(f"no project '{name}' in {self.projects_dir}")
        with self.plock:
            p = self.projects.get(name)
            if p is None:
                p = self.projects[name] = Project(name)
                p.file = file
                self._compose(p)
                self.changed.notify_all()
            return p

    def get(self, call, project):
        p = self.ask(project)
        with self.plock:
            return p.view

    def subscribe(self, call, project):
        """The view, then each change of it (POLL-16), until the client goes (SVC-21), the project's
        file is gone (POLL-27) or the service leaves."""
        try:
            p = self.ask(project)
        except ValueError as e:
            raise Error("bad_request", str(e)) from None
        pushes: queue.Queue = queue.Queue()
        with self.plock:
            p.subscribers.add(pushes)
            first = p.view
        try:
            yield first
            while not call.closed.is_set():
                try:
                    push = pushes.get(timeout=0.5)
                except queue.Empty:
                    continue
                if push is None:
                    return
                yield push
                if push.get("gone"):
                    return
        finally:
            with self.plock:
                p.subscribers.discard(pushes)

    def want(self, call, project, plugin=None, source=None, seconds=None):
        p = self.ask(project)
        plugin, source = self._names(plugin, source)
        seconds = None if seconds is None else clamp(seconds)
        if plugin is not None or source is not None:
            self._sources(p, plugin, source)  # refused where the catalog lists none such (POLL-25)
        want = Want(plugin, source, seconds)

        def gone():  # POLL-07: it lasts while the client's connection is open
            with self.plock:
                if want in p.wants:
                    p.wants.remove(want)
                self.changed.notify_all()
        with self.plock:
            p.wants.append(want)
            self.changed.notify_all()
        call.closing.append(gone)
        return {}

    def refresh(self, call, project, plugin=None, source=None):
        asked = time.monotonic()
        p = self.ask(project)
        plugin, source = self._names(plugin, source)
        return self._refresh(p, self._sources(p, plugin, source), asked)

    def action(self, call, project, plugin, name, arg=""):
        p = self.ask(project)
        for what, value in (("plugin", plugin), ("action", name)):
            if not NAME.fullmatch(value):
                raise ValueError(f"not a {what}'s name: {value!r}")
        if len(arg) > ARG:
            raise ValueError("an action's argument is a string of at most 64 KiB")
        catalog = self._catalog(p)
        entry = next((e for e in catalog["plugins"] if e["name"] == plugin), None)
        if entry is None:
            raise ValueError(f"Plugin '{plugin}' is not enabled for project '{p.name}'.")
        if name not in (entry.get("actions") or []):
            raise ValueError(f"Plugin '{plugin}' registered no action '{name}'.")
        try:
            said, ok = self._job("action", [p.name, plugin, name, arg], plugin), True
        except Error as e:
            said, ok = e.message, False
        with self.plock:  # then that plugin's sources, at once (POLL-18)
            for s in p.sources.values():
                if s.plugin == plugin:
                    s.again = True
            self.changed.notify_all()
        return {"done": ok, "message": "" if ok else str(said), "result": said if ok else None}

    def status(self, call, project, run_id, session, url, status=None, before=None):
        """POLL-44: each status command of the project's view run once, side by side, with the change on its input; one
        that fails logged."""
        p = self.ask(project)
        self._catalog(p)
        change = json.dumps({"project": project, "run_id": run_id, "session": session, "url": url, "status": status, "before": before})
        with self.plock:
            told = [e["name"] for e in p.catalog["plugins"] if (e.get("declarations") or {}).get("on_status")
                    or any(s.plugin == e["name"] and (s.result or {}).get("on_status") for s in p.sources.values())]

        def tell(plugin):
            try:
                self.jobs.run("status", [p.name, plugin], caller=f"plugin:{plugin}", timeout=SIXTY, input=change, answers=False)
            except Error as e:
                LOG.warning(f"project {p.name}: plugin {plugin}: its status command failed: {e.message}")
        telling = [threading.Thread(target=tell, args=(plugin,), daemon=True) for plugin in told]
        for t in telling:
            t.start()
        for t in telling:
            t.join()
        return {}

    def suggest(self, call, plugin, group, value):
        """POLL-45."""
        for what, name in (("plugin", plugin), ("project group", group)):
            if not NAME.fullmatch(name):
                raise ValueError(f"not a {what}'s name: {name!r}")
        said = self.jobs.run("suggest", [plugin, group], caller=f"plugin:{plugin}", timeout=SIXTY, input=value)
        if not isinstance(said, dict):
            raise Error("failed", f"plugin '{plugin}' suggested what is no object: {json.dumps(said)[:200]}")
        return said

    @staticmethod
    def _names(plugin, source) -> tuple:
        for what, value in (("plugin", plugin), ("source", source)):
            if value is not None and not NAME.fullmatch(value):
                raise ValueError(f"not a {what}'s name: {value!r}")
        return plugin, source

    def _catalog(self, p: Project) -> dict:
        """The project's catalog as its files are now, waiting for it where it is being made or
        they changed (POLL-05): ValueError where none can be had."""
        deadline = time.monotonic() + TIMEOUT + 10
        with self.plock:
            while (p.catalog is None and not p.error or p.cataloging or self.stale(p)) \
                    and not p.gone and not self.closing.is_set() and time.monotonic() < deadline:
                self.changed.wait(1.0)
            if p.catalog is None:
                raise ValueError(p.error or f"project '{p.name}' is " + ("gone" if p.gone else "not described yet"))
            return p.catalog

    def _sources(self, p: Project, plugin, source) -> list[Source]:
        """The project's sources a request names: all, a plugin's, those of a name. ValueError for
        a plugin not enabled for the project, or a source none of them registered (POLL-25)."""
        catalog = self._catalog(p)
        if plugin is not None and plugin not in [e["name"] for e in catalog["plugins"]]:
            raise ValueError(f"Plugin '{plugin}' is not enabled for project '{p.name}'.")
        with self.plock:
            found = [s for s in p.sources.values() if Want(plugin, source, None).matches(s)]
        if source is not None and not found:
            raise ValueError(f"No source '{source}'" + (f" of plugin '{plugin}'" if plugin else "") + f" in project '{p.name}'.")
        return found

    def _refresh(self, p: Project, sources: list[Source], asked: float) -> dict:
        """Has each of `sources` called at once, unless a call that started since it was `asked`
        runs or ran, and waits until such a call of each has ended (POLL-17), each bounded by its
        timeout; then for the view to have them, REBUILD seconds at the most. The view: as it is
        then, with a note where it is still being composed."""
        def since(t):
            return t is not None and t >= asked
        with self.plock:
            for s in sources:
                if not (since(s.ended) or (s.running and since(s.last))):
                    s.again = True  # after the one running, if one is
            self.changed.notify_all()
            while not self.closing.is_set() and not p.gone \
                    and not all(since(s.ended) or p.sources.get((s.plugin, s.name)) is not s for s in sources):
                self.changed.wait(1.0)
            if not p.clean and not p.gone and p.catalog is not None and not (p.dirty or p.composing):
                self._compose(p)  # its last build failed: tried again, whether or not an answer changed
            deadline = time.monotonic() + REBUILD
            while not self.closing.is_set() and not p.gone and (p.dirty or p.composing) and time.monotonic() < deadline:
                self.changed.wait(max(min(deadline - time.monotonic(), 1.0), 0.01))
            if p.dirty or p.composing:
                return {**p.view, "notes": [*p.view.get("notes", []), STILL_COMPOSING]}
            return p.view

    # --- scheduling --------------------------------------------------------------------------------

    def _schedule(self):
        """Looks at the projects asked about: runs each one's
        catalog first, and again once the files it was read from changed (POLL-05), then each
        source due (POLL-06), one call of each at a time (POLL-09); ends each job worker that runs no
        call and that no want names (POLL-37), or that an older catalog made (POLL-34)."""
        while not self.closing.is_set():
            with self.plock:
                now = time.monotonic()
                wake = now + TICK
                for p in list(self.projects.values()):  # none before its directories are known (ask)
                    for s in p.sources.values():
                        if s.worker is not None and not s.running and (
                                s.generation != p.generation or not s.worker.alive
                                or not any(w.matches(s) for w in p.wants)):
                            self._retire(s.worker)
                            s.worker = None
                    if p.cataloging:
                        continue
                    if (p.catalog is None and p.error is None) or (p.error and now >= p.retry) or self.stale(p):
                        p.cataloging = True
                        self._start(self._run_catalog, p)
                        continue
                    for s in p.sources.values():
                        if s.running:
                            continue
                        due = now if s.again or s.last is None else s.last + s.interval(p.wants)
                        if due <= now:
                            s.running, s.again, s.last = True, False, now
                            self._start(self._call, p, s)
                        else:
                            wake = min(wake, due)
                self.changed.wait(max(wake - time.monotonic(), 0.01))

    @staticmethod
    def _start(fn, *args):
        threading.Thread(target=fn, args=args, daemon=True).start()

    def _drop(self, p: Project):
        """The project's file is gone, as the user's executor says: its view dropped, its subscribers told (POLL-27), its sources'
        job workers ended (POLL-38)."""
        p.gone = True
        del self.projects[p.name]
        for pushes in list(p.subscribers):
            pushes.put({"project": p.name, "gone": True})
        for s in p.sources.values():
            if s.worker is not None:
                self._retire(s.worker)
                s.worker = None
        self.changed.notify_all()

    def _run_catalog(self, p: Project):
        mark, files = self.files.mark(), None
        try:
            said, ok = self._job("catalog", [p.name], None), True
            files = said.get("files") if isinstance(said, dict) else None
        except Error as e:
            said, ok, files = e.message, False, getattr(e, "files", None)
        except Exception as e:  # noqa: BLE001 - the catalog failed, whatever it was: tried again
            said, ok = f"{type(e).__name__}: {e}", False
        # What it was read from is watched from here on, as of when it was (USR-09); of one that did not say, what the one before was.
        if isinstance(files, dict):
            files = {str(f): version for f, version in files.items()}
        else:
            files = {f: UNHEARD for f in p.files or [p.file]}
        self.files.watch(files)
        with self.plock:
            p.cataloging = False
            p.files, p.mark = list(files), mark
            if files.get(p.file, UNHEARD) is None and self.projects.get(p.name) is p:
                self._drop(p)
            if ok:
                try:
                    self._take_catalog(p, said)
                    p.failing.succeeded("read")  # LOG-36
                except (ValueError, TypeError, KeyError, AttributeError) as e:
                    ok, said = False, f"its catalog is none: {e}"
            if not ok and not p.gone:  # tried again in a while, or once its files change again
                error = f"Project '{p.name}': {said}"
                # POLL-26, LOG-34, LOG-35: warned once a reason, a retry that fails the same way at debug
                p.failing.failed(said, f"tried again in {RETRY} s or once its files change")
                p.error = error
                p.retry = time.monotonic() + RETRY
            if not p.gone:
                self._compose(p)
            self.changed.notify_all()

    def _take_catalog(self, p: Project, catalog: dict):
        """The project's plugins and sources as the catalog lists them: a source it listed before
        keeps its last result (POLL-12) and its previous one for its events (POLL-41), one it no longer lists is gone (its job worker with it), a
        new one is called at once; every later call goes to a job worker of this catalog (POLL-34)."""
        sources = {}
        for entry in catalog["sources"]:
            plugin, name = str(entry["plugin"]), str(entry["name"])
            s = p.sources.get((plugin, name)) or Source(plugin, name, 0, 0)
            s.seconds, s.timeout = float(entry["seconds"]), float(entry["timeout"])
            events = entry.get("events")
            s.events = [str(e) for e in events] if isinstance(events, list) else None
            if s.events is None:
                s.events_note = None
            sources[(plugin, name)] = s
        for entry in catalog["plugins"]:
            if not isinstance(entry.get("name"), str):
                raise ValueError("a plugin without a name")
        for key, s in p.sources.items():
            if key not in sources and s.worker is not None and not s.running:
                self._retire(s.worker)
                s.worker = None
        p.catalog, p.error, p.sources = catalog, None, sources
        p.generation += 1

    def _call(self, p: Project, s: Source):
        worker = None
        with self.plock:
            events, previous = s.events, s.previous
        raw = sent = why = None
        try:
            worker = self._worker(p, s)
            said, ok = worker.call({"seconds": s.timeout, **({"raw": True} if events is not None else {})}, s.timeout), True
            if events is not None:
                if not isinstance(said, dict) or not isinstance(said.get("raw"), dict):
                    raise Error("failed", "the job worker answered no result")
                said, raw = said.get("part"), said["raw"]
        except Error as e:
            said, ok = e.message, False
        except Exception as e:  # noqa: BLE001 - the call failed, whatever it was: the source is called again
            said, ok = f"{type(e).__name__}: {e}", False
        # its events function, in the same worker, after a call that answered, where there is a previous
        # result: the first is a baseline, with no events (POLL-40, POLL-41)
        if ok and raw is not None and previous is not None:
            sent, why = self._events(p, s, worker, previous, raw, events)
        if worker is not None and worker.exited:  # LOG-25: a job worker that ended on its own, failing
            LOG.info(f"project {p.name}: plugin {s.plugin}'s source {s.name}: "
                     + failed_command(["its job worker"], worker.exited, worker.err.decode("utf-8", "replace")))
        with self.plock:
            s.running, s.ended = False, s.last
            w = s.worker
            if w is not None and (not w.alive or s.generation != p.generation or p.gone
                                  or p.sources.get((s.plugin, s.name)) is not s):
                self._retire(w)  # gone mid-call (POLL-35), or of an older catalog (POLL-34)
                s.worker = None
            if ok:
                try:
                    said = compose.check(said, s.plugin)
                except ValueError as e:
                    ok, said = False, str(e)
            before, before_events = (s.result, s.note), s.events_note
            if s.failing is None:
                s.failing = Repeated(LOG, f"project {p.name}: plugin {s.plugin}'s source {s.name}")
            s.why = None if ok else str(said)
            if ok:
                s.result, s.note = said, None
                s.failing.succeeded()  # LOG-36
                if raw is not None and p.sources.get((s.plugin, s.name)) is s:  # the next call's previous (POLL-41)
                    s.previous = raw
                if raw is not None:
                    s.events_note = why and f"Plugin '{s.plugin}': source '{s.name}': its events function: {why}"
                    if sent and not p.gone:
                        self._push_events(p, sent)
            else:  # the last result stands, with why (POLL-12)
                s.note = f"Plugin '{s.plugin}': source '{s.name}': {said}"
                s.failing.failed(said, "its last result stands; it is polled again at its interval")  # LOG-34, LOG-35
            changed = (s.result, s.note) != before or (raw is not None and before_events != s.events_note)
            # What changed is composed anew; so is a view whose last build failed, unless a build of
            # it is queued or on its way already: that one has this answer, as it is the last.
            if not p.gone and p.sources.get((s.plugin, s.name)) is s \
                    and (changed or (not p.clean and not (p.dirty or p.composing))):
                self._compose(p)
            self.changed.notify_all()

    def _events(self, p: Project, s: Source, worker, previous, current, declared) -> tuple:
        """The source's events function called on its last two results (POLL-40, POLL-41), in its job
        worker, held to the source's timeout: (the events to send, None), or (None, why it failed:
        POLL-43). An event its manifest does not declare for the source is left out and logged (POLL-42)."""
        try:
            said = worker.call({"events": [previous, current]}, s.timeout)
        except Error as e:
            return None, e.message
        except Exception as e:  # noqa: BLE001 - it failed, whatever it was
            return None, f"{type(e).__name__}: {e}"
        wrong = shapeless(said)
        if wrong:
            return None, wrong
        sent = []
        for e in said:
            if e["name"] in declared:
                sent.append({"name": e["name"], "branch": e["branch"], "fields": e["fields"]})
            else:
                LOG.warning(f"project {p.name}: plugin {s.plugin}'s source {s.name}: its events function returned the "
                            f"event {e['name']!r}, which its manifest does not declare for that source: not sent")
        return sent, None

    def _push_events(self, p: Project, events: list) -> None:
        """The events sent once to each client subscribed to the project now, and kept nowhere (POLL-40)."""
        for pushes in list(p.subscribers):
            if pushes.qsize() >= BACKLOG:  # a client that does not read: its stream ends
                pushes.put(None)
                p.subscribers.discard(pushes)
                continue
            pushes.put({"project": p.name, "events": events})

    # --- the view ----------------------------------------------------------------------------------

    def _compose(self, p: Project):
        """Has the project's view made anew (POLL-13) and sent to its subscribers where it changed
        (POLL-16). Called with the lock held. Until its catalog is in, the view is what it says of
        the project at once; after, the composer makes it, outside the lock: the plugins'
        map filters run there, each held to compose.FILTER_TIMEOUT."""
        if p.catalog is None:
            self._show(p, self.compose(p))
            return
        p.dirty = True
        if not p.composing:  # each project its own composer: none waits for another's filters
            p.composing = True
            self._start(self._composer, p)
        self.changed.notify_all()

    def _show(self, p: Project, view: dict):
        if view != p.view:
            p.view = view
            for pushes in list(p.subscribers):
                if pushes.qsize() >= BACKLOG:  # a client that does not read: its stream ends
                    pushes.put(None)
                    p.subscribers.discard(pushes)
                    continue
                pushes.put({"project": p.name, "view": view})

    def _composer(self, p: Project):
        """Composes project `p` anew until nothing of it changed since; a project's composer, which
        holds no other's back. A view that cannot be composed keeps its last, with a note saying
        why: a view never stands still for it."""
        while True:
            with self.plock:
                if not p.dirty or p.gone or self.closing.is_set():
                    p.composing = False
                    self.changed.notify_all()
                    return
                p.dirty = False
                inputs = self._inputs(p)
            failed: list = []
            try:
                view = self.compose_from(*inputs, runner=self.runner, failed=failed)
            except Exception as e:  # noqa: BLE001 - whatever it was, the view says it and stands
                last = p.good or {**compose.merge([]), "described": False}
                view = {**last, "notes": [*last.get("notes", []), f"The view of project '{p.name}' could not be composed: {e}"]}
                failed.append(str(e))
            else:
                p.good = view
            with self.plock:
                p.clean = not failed  # a build that failed, or failed in part, is tried again
                if not p.gone:
                    self._show(p, view)
                self.changed.notify_all()

    def _inputs(self, p: Project) -> tuple:
        """What its view is made of, as it is now (called with the lock held)."""
        return (p.catalog, [(s.plugin, s.result, s.note, s.name, s.why, s.ended is not None, s.events_note)
                            for s in p.sources.values()], p.error)

    def compose(self, p: Project) -> dict:
        """The project's view, at once (called with the lock held)."""
        return self.compose_from(*self._inputs(p))

    @staticmethod
    def compose_from(catalog, sources, error, runner=None, failed=None) -> dict:
        """Each plugin's part (its declarations, its sources' last results, why a call failed), in
        the catalog's order, composed with the plugins' map filters; the catalog's agent,
        plugins, repo and notes with it. Until a source answered, it says it is not described yet
        (POLL-15): a project whose plugins have none is described once its catalog is in."""
        if catalog is None:
            view = compose.merge([])
            view["notes"] = [error] if error else [NOT_DESCRIBED]
            return {**view, "described": False}
        parts = []
        # (plugin, result, note, name, why, called, events_note)
        sources = [(*s, *(None,) * (7 - len(s))) for s in sources]
        for entry in catalog["plugins"]:
            mine = [(result, note, events) for plugin, result, note, _, _, _, events in sources if plugin == entry["name"]]
            views = [entry.get("declarations") or {}, *(result for result, _, _ in mine if result is not None),
                     {"notes": [*(entry.get("notes") or []), *(note for _, note, _ in mine if note),
                                *(events for _, _, events in mine if events)]}]
            parts.append({"owner": entry["name"], "view": compose.merge(views), "filters": list(entry.get("filters") or [])})
        view = compose.compose(parts, base={"checkout": catalog.get("checkout", "")}, runner=runner, failed=failed)
        view["notes"] = [*(catalog.get("notes") or []), *view["notes"]]
        described = not sources or any(result is not None for _, result, *_ in sources)
        if error:
            view["notes"].append(error)
        if not described:
            view["notes"].append(NOT_DESCRIBED)
        return {**view, "agent": catalog.get("agent", ""), "plugins": [e["name"] for e in catalog["plugins"]],
                "repo": catalog.get("repo", ""), "described": described,
                # How each source's last call went (POLL-39): a failed one's kept result is no fresh one.
                "sources": [{"plugin": plugin, "source": name or "",
                             "last_call": "failed" if note else "succeeded" if called else "not yet",
                             **({"error": why or note} if note else {})}
                            for plugin, _, note, name, why, called, _ in sources],
                # The operations each of its plugins provides (POLL-13, PLG-56): {plugin: [operation, …]}.
                "provides": {e["name"]: list(e["provides"]) for e in catalog["plugins"] if e.get("provides")},
                # What its manifest declares each of them takes and answers (PLG-61, PLG-68): {plugin: {operation: …}}.
                "operations": {e["name"]: dict(e["operations"]) for e in catalog["plugins"] if e.get("operations")}}


if __name__ == "__main__":
    sys.exit(Poll().main())
