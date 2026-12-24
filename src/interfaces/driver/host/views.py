#!/usr/bin/env python3
"""The projects' views, for a driver: what a project's plugins show beyond its sessions (its pull
requests with their CI, its branches, a run's demo), as the polling service (services/poll) keeps
it, one view per project however many drivers look.

    v = connect()                       the polling service of this user: its unit's daemon (POLL-01; none is
                                        ever started here, SVC-08)
    v.get(P), v.refresh(P, …), v.action(P, plugin, name, arg)
    v.provided(P, name, arg)            an operation an enabled plugin's manifest declares (the github
                                        plugin's forge.create-branch, forge.merge: PLG-55, PLG-68), run as
                                        the one enabled provider's action (PLG-58)
    h = v.hold(); h.want(P, …); h.subscribe(P); for push in h: …   (interfaces/service/host/poll.py)
    w = Watch(v, changed, events=…); w.want(projects); w.view(P); w.close()
                                        projects' views as the service pushes them, wanted
                                        and subscribed to on one connection, made again when lost;
                                        `events(P, events)` told each project's events (POLL-40)

    python -I views.py job KIND ARG…    a job of a job executor's (JOB-01), plugin or agent code in a process of its
                                        own: jobs.py, which this module loads for that alone (SVC-83); and the container
                                        program's question of which projects there still are
"""
from __future__ import annotations

import json
import os
import sys
import threading
from pathlib import Path

if __name__ == "__main__":  # a job, as a process of its own: the core's packages, from this checkout
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from interfaces.driver.host.scopes import settings_dir  # noqa: E402
from interfaces.driver.host.config import projects_dir  # noqa: E402
from interfaces.service.host import poll as _client  # noqa: E402

Failed, Refused = _client.Failed, _client.Refused
JOB = [sys.executable, "-I", str(Path(__file__).resolve()), "job"]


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


def connect(env=None) -> Views:
    """The polling service of this user, at its address in `env` (this process's: SVC-71), greeted with this
    process's settings directory (or `env`'s: POLL-22). No client starts one: its systemd user unit's
    answers (POLL-01, SVC-08)."""
    return Views(hello=identity(env), env=env)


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


if __name__ == "__main__":  # a job, as a process of its own: never where a driver loads this module
    from interfaces.driver.host import jobs

    sys.exit(jobs.main(sys.argv[1:]))
