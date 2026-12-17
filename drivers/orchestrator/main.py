#!/usr/bin/env python3
"""The orchestrator driver: one long-running service of this user's that serves the delegation
contract to every orchestrator run on this machine. It is started by hand or by its systemd user unit
(install.sh registers claude-sandbox-orchestrator.service), never by a run: a run's host stage asks
it, on its socket, for a socket of the run's own (the delegation service's delegation_serve), mounts
that read-only into the run's container, and asks it to close it once the run is over.

    main.py [--root DIR]          DIR: where it listens (service.sock) and keeps each run's directory
                                  (the delegation service's root(): /tmp/claude-sandbox-delegation-UID, by default)

On a run's socket, its agent starts sessions on the projects of its project group, as any role but
its own, and talks to them: reads them, sends them messages, answers their questions, interrupts
them, stops, resumes and deletes them, and waits for them to change (a long poll, `wait`). They are sessions of the session daemon like any other: the dashboard
and `run.sh --list` show them, marked with their parent, and a person may answer a question there
first. They run with the environment the run's open handed over: its starter's.

A wait learns a session's pull request and its CI from its project's view, the one the dashboard
draws, which the polling service keeps (the driver interface's `views`): while it is open it wants
the projects of the sessions it waits on, naming no interval, and runs no plugin code itself
(ORC-97, ORC-110, ORC-111).

Nothing a run's socket carries is trusted. For every request it checks that the project is one of
the group's, that the role is not the orchestrator's own nor one with the orchestrator plugin enabled
for the group (and one of its roles, when it was given some), that a session it is asked about is one this orchestrator started (its `parent`, which the
session daemon keeps), and that no more than its limit of them run at once. A resumed orchestrator
(the same run id) finds the sessions it started before, running or stopped, and may resume those.

An orchestrator's integration branch on a project (its run's own branch's name, from the run's
record here, never from its socket: ORC-180, ORC-190) is created, and pull requests merged into it,
by the github plugin's actions, which the polling service runs on the project in its configuration
without a role, with that configuration's github-token (`hostTokens`): this runs no plugin code and
holds no token, and answers with branch names, commits and GitHub's messages alone (ORC-183, ORC-192).

What it opened it keeps in its root's state/, so a restart of the service (an update) opens the
runs' sockets again where their containers have them; a run whose host stage is gone is closed.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import select
import shutil
import signal
import socket
import socketserver
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from interfaces.driver.host import RUN_ID, agents, delegation, environment, sessions, views  # noqa: E402

MAX_SESSIONS = 3
STATUS = ("starting", "working", "idle", "question")
WAIT = 600         # seconds a wait lasts when it names no timeout, and at most (the contract's)
LOOK = 1.0         # seconds between a wait's looks at the sessions
AGAIN = 2.0        # seconds after a wait's answer in which the next wait, nothing else asked between, answers it again (ORC-112)
UNKNOWN = object()  # a pull request's CI while its project's view is not had (not described yet)
GITHUB = "github"  # the plugin whose actions create its integration branches and merge into them (GH-26)
COMMIT = re.compile(r"[0-9a-f]{40}([0-9a-f]{24})?")  # a commit's sha


def polling(env):
    """The polling service, greeted with the projects directory and authentications file of the
    run's starter: one view per project, the dashboard's (ORC-97, ORC-110)."""
    return views.connect(env=env)


class Orchestrator:
    """One orchestrator run's view of the sessions: what it may start, and the ones it started."""

    def __init__(self, held, *, run_id, group, role, env, max_sessions=MAX_SESSIONS, allowed=(), polling=polling,
                 run_date="", agent=""):
        self.held, self.run_id, self.group, self.role = held, run_id, group, role
        self.run_date = run_date  # the day its run was created: its own branch's, which names its integration branches
        self.agent = agent  # its run's agent, whose branchPrefix names them where the group sets none
        self.max, self.allowed = max_sessions, tuple(allowed)
        self.env = env  # its run's starter's: what the sessions it starts run with, and whose configuration it checks
        self.lock = threading.Lock()  # one start at a time: the limit holds
        self.polling, self.client = polling, None  # the polling service, reached at the first wait
        self.described = {}  # project: its view as the polling service last pushed it, for its pull requests' CI
        self.described_lock = threading.Lock()
        self.seen = {}  # run id: how its session was when a wait last answered (before the first: when the socket opened)
        self.seen_lock = threading.Lock()
        # Its one open wait (SEC-08: a wait holds a thread here and looks at the daemon every LOOK
        # seconds, so a run has one at a time): a new one ends it, answered [] at once.
        self.waiting = threading.Event()
        # Its last answer to a wait that told a change or the timeout's end: (when, its entries by run
        # id); None once another of its tools is asked (ORC-112, ORC-113).
        self.answered = None
        try:
            self.mark(self.mine())
        except (sessions.Failed, OSError):  # no daemon now: every session counts as changed at the first wait
            pass

    # --- what it may start ---------------------------------------------------------------------

    def projects(self):
        return delegation.projects(self.env, self.group)

    def roles(self):
        """The roles it may hand out: any but its own and those that orchestrate its group, of
        --roles when given (ORC-65, ORC-73)."""
        orchestrators = delegation.orchestrators(self.env, self.group)
        return {name: r for name, r in delegation.roles(self.env).items()
                if name != self.role and name not in orchestrators and (not self.allowed or name in self.allowed)}

    def _may(self, project, role):
        if project not in self.projects():
            raise delegation.Refused(f"'{project}' is not a project of the group '{self.group}'", "forbidden")
        if role == self.role:
            raise delegation.Refused(f"'{role}' is this orchestrator's own role: it hands out any other", "forbidden")
        if role in delegation.orchestrators(self.env, self.group):
            raise delegation.Refused(f"'{role}' has the orchestrator plugin enabled for the group '{self.group}': "
                                     "an orchestrator starts no other orchestrator", "forbidden")
        if role not in self.roles():
            raise delegation.Refused(f"'{role}' is not a role it may start: {', '.join(self.roles()) or 'none'}", "forbidden")

    def _room(self):
        running = sum(1 for s in self.mine() if s["exit"] is None)
        if running >= self.max:
            raise delegation.Refused(f"{running} of its sessions run already, the most it may have at once: "
                                     "wait for one to end, or stop one", "limit")

    # --- the sessions it started -----------------------------------------------------------------

    def mine(self):
        return [s for s in self.held.list() if (s.get("meta") or {}).get("parent") == self.run_id]

    def _own(self, sid):
        """A session of its own, by its id or its run's; refused as unknown otherwise, so it learns
        nothing of the others."""
        for s in sorted(self.mine(), key=lambda s: s["exit"] is not None):
            if sid in (s["id"], s["run_id"]):
                return s
        raise delegation.Refused(f"no session {sid!r} of this orchestrator's: `list` says which there are", "not-found")

    @staticmethod
    def view(s):
        meta = s.get("meta") or {}
        return {"id": s["id"], "run_id": s["run_id"], "project": meta.get("project", ""), "role": meta.get("role", ""),
                "status": "ended" if s["exit"] is not None else (s.get("status") or "starting"),
                "title": s.get("title") or "", "said": s.get("said") or "", "started": s.get("started"), "exit": s["exit"]}

    # --- the ops --------------------------------------------------------------------------------

    def group_(self):
        return {"group": self.group, "projects": self.projects(),
                "roles": [{"name": n, **r} for n, r in self.roles().items()], "max": self.max,
                "running": sum(1 for s in self.mine() if s["exit"] is None)}

    def start(self, project, role, task, branch=None, effort=None, base=None, target=None):
        if branch and base:
            raise delegation.Refused("`branch` works on an existing branch, `base` cuts a new one: not both", "invalid")
        with self.lock:
            self._may(project, role)
            self._room()
            started = self.held.run(project, "run", secrets.token_hex(3), role=role, task=task, branch=branch or "",
                                    parent=self.run_id, env=self.env, effort=effort or "", base=base or "",
                                    target=target or "")
        return self.view(started["session"])

    def list_(self):
        return [self.view(s) for s in sorted(self.mine(), key=lambda s: s.get("started") or 0)]

    def read(self, id, after=None):
        s = self._own(id)
        shot = self.held.snapshot(s["id"])
        # The session as the snapshot has it, with its events: it may have moved on since the list (issue #331).
        s = shot.get("session") or s
        events = shot.get("events") or []
        after = min(after or 0, len(events))
        # A block still streaming grows: while it works, the last one comes again next time.
        next_ = len(events) - 1 if events and s["exit"] is None and shot.get("status") == "working" else len(events)
        return {"session": self.view(s), "events": [e for e in map(brief, events[after:]) if e],
                "next": max(next_, after), "question": open_question(events)}

    def send(self, id, text):
        s = self._own(id)
        self.held.prompt(s["id"], text)
        return self.view(self.held.get(s["id"]))

    def answer(self, id, question, answers):
        s = self._own(id)
        asked = open_question(self.held.snapshot(s["id"]).get("events") or [])
        if not asked or asked["id"] != question:
            raise delegation.Refused(f"question {question!r} is not open (answered already, by a person on the dashboard?)",
                                     "conflict")
        self.held.tell(s["id"], {"type": "answer", "id": question, "answers": answers})
        return self.view(self.held.get(s["id"]))

    def interrupt(self, id):
        s = self._own(id)
        self.held.tell(s["id"], {"type": "interrupt"})
        return self.view(self.held.get(s["id"]))

    def stop(self, id):
        s = self._own(id)
        self.held.stop(s["id"])
        return self.view(self.held.get(s["id"]))

    def resume(self, id):
        with self.lock:
            s = self._own(id)
            if s["exit"] is None:
                return self.view(s)
            meta = s.get("meta") or {}
            self._may(meta.get("project", ""), meta.get("role", ""))
            self._room()
            started = self.held.run(meta["project"], "resume", s["run_id"], role=meta.get("role", ""),
                                    branch=meta.get("branch", ""), parent=self.run_id, env=self.env,
                                    effort=meta.get("effort", ""),  # at the effort it was started at, unless its composer picked one since (held.run)
                                    base=meta.get("base", ""), target=meta.get("target", ""))  # and on its base and target again (ORC-179)
        return self.view(started["session"])

    def delete(self, id):
        """Stopped if it runs and gone from the session list, as the dashboard's Delete does; its
        branch and its pull request stay as they are (nothing of its run is tidied up). The last
        session of its run takes what its agent kept of the run on this machine with it."""
        s = self._own(id)
        self.held.remove(s["id"])
        with self.seen_lock:
            self.seen.pop(s["run_id"], None)
        if not any(o["run_id"] == s["run_id"] for o in self.held.list()):
            for failed in agents.forget_run(s["run_id"], env=self.env):
                print(f"orchestrator: deleting run {s['run_id']}: {failed}", file=sys.stderr, flush=True)
        return {"id": s["id"], "run_id": s["run_id"], "deleted": True}

    # --- its integration branches (ORC-180..ORC-192) ------------------------------------------------

    def integration(self):
        """Its integration branch on each project of its group: its run's own branch's name, from its
        run's record here (ORC-180, ORC-190)."""
        if not self.run_date:
            raise delegation.Refused("the day this orchestrator's run was created is not known here, so neither is "
                                     "its integration branch", "unavailable")
        return delegation.integration_branch(self.env, self.group, self.run_id, self.run_date, self.agent)

    def _act(self, project, name, arg):
        """The github plugin's action `name` on `project` with `arg`, run by the polling service (ORC-183):
        what it returned. Refused, in one line, where it failed or was refused (ORC-184, ORC-189)."""
        if project not in self.projects():
            raise delegation.Refused(f"'{project}' is not a project of the group '{self.group}'", "forbidden")
        try:
            done = self.polling(self.env).action(project, GITHUB, name, arg)
        except views.Refused as e:  # the github plugin not enabled for it, say
            raise delegation.Refused(one_line(str(e)), "refused") from None
        except views.Failed as e:
            raise delegation.Refused(one_line(f"the polling service: {e}"), "unavailable") from None
        if not isinstance(done, dict) or not done.get("done"):
            message = done.get("message") if isinstance(done, dict) else None
            raise delegation.Refused(one_line(str(message or "the github plugin's action failed")), "refused")
        result = done.get("result")
        return result if isinstance(result, dict) else {}

    def branch(self, project):
        """Its integration branch on `project`'s repo, created at the head of its default branch where
        it is not there (ORC-181, ORC-182)."""
        name = self.integration()
        result = self._act(project, "create-branch", name)
        return {"project": project, "branch": name, "created": result.get("created") is True,
                "message": one_line(str(result.get("message") or ""))}

    def merge(self, project, number):
        """Pull request `number` of `project`'s repo merged into its integration branch there, where it
        may be (ORC-186..ORC-190)."""
        base = self.integration()
        result = self._act(project, "merge-pr", json.dumps({"number": number, "base": base}))
        sha = result.get("merge_commit")
        return {"project": project, "number": number, "base": base,
                "merge_commit": sha if isinstance(sha, str) and COMMIT.fullmatch(sha) else None,
                "message": one_line(str(result.get("message") or ""))}

    # --- wait: a long poll on its sessions ----------------------------------------------------------

    def _latest(self, listed):
        """Its sessions by run: the live one of each, else the latest."""
        found = {}
        for s in sorted(listed, key=lambda s: (s["exit"] is None, s.get("started") or 0)):
            found[s["run_id"]] = s
        return found

    def _pull(self, s):
        """The open pull request on the branch a session works on, as the dashboard shows it (its
        project's view: ORC-110): (url, its CI status); None without one, UNKNOWN while its project's
        view is not had."""
        project = (s.get("meta") or {}).get("project", "")
        with self.described_lock:
            said = self.described.get(project)
        if not isinstance(said, dict) or said.get("described") is False:
            return UNKNOWN
        branch = (s.get("meta") or {}).get("branch") or next(
            (b.get("branch") for b in said.get("branches") or [] if isinstance(b, dict) and b.get("run_id") == s["run_id"]), "")
        items = [i for lst in said.get("lists") or [] for i in lst.get("items") or []] + list(said.get("run_items") or [])
        for i in items:
            if isinstance(i, dict) and i.get("branch") and (i["branch"] == branch or i.get("run_id") == s["run_id"]):
                return (str(i.get("url") or ""), i.get("status"))
        return None

    def _viewed(self, project, view):
        """A project's view as it came: kept, unless it says not described yet where the last one
        was (a polling service started anew): the pull request's CI stays what it was (ORC-97)."""
        with self.described_lock:
            if view is None:
                self.described.pop(project, None)
            else:
                self.described[project] = views.kept(self.described.get(project), view)

    def _watch(self, projects, ended):
        """While a wait is open (until `ended`): the projects of the sessions it waits on, as
        `projects()` has them now, wanted from the polling service, naming no interval, and their
        views kept as they come (ORC-111). A service that cannot be reached is tried again every
        LOOK seconds, in this thread of the wait's own: the wait looks on meanwhile."""
        try:
            if self.client is None:
                self.client = self.polling(self.env)
            with self.described_lock:
                kept = dict(self.described)
            watch = views.Watch(self.client, self._viewed, views=kept)
        except Exception as e:  # noqa: BLE001 - the wait goes on, its CI unknown
            print(f"orchestrator: the polling service: {e}", file=sys.stderr, flush=True)
            return
        said = None
        try:
            while not ended.is_set():
                watch.want(projects())
                if watch.error and watch.error != said:
                    print(f"orchestrator: the polling service: {watch.error}", file=sys.stderr, flush=True)
                said = watch.error
                ended.wait(LOOK)
        finally:
            watch.close()

    def _state(self, s):
        """What of a session counts for a wait (ORC-97): which one it is, its status, its open question,
        its pull request's CI; not its events alone."""
        return (s["id"], self.view(s)["status"], self._question(s), self._pull(s))

    def _question(self, s):
        """The id of the question a session waits on an answer to, if any: a new one is a change."""
        if self.view(s)["status"] != "question":
            return None
        try:
            asked = open_question(self.held.snapshot(s["id"]).get("events") or [])
        except (sessions.Failed, OSError):
            return None
        return asked and asked["id"]

    def mark(self, listed):
        """How these sessions are now: what the next wait compares with."""
        with self.seen_lock:
            for run_id, s in self._latest(listed).items():
                self.seen[run_id] = self._state(s)

    def _changed(self, s):
        before, now = self.seen.get(s["run_id"]), self._state(s)
        if before is None:
            return True  # started since
        if before[3] is UNKNOWN and now[3] is not UNKNOWN:  # its CI known now: seen as it is, not as a change
            before = self.seen[s["run_id"]] = (*before[:3], now[3])  # (id, status, question, CI)
        return before[:3] != now[:3] or (now[3] is not UNKNOWN and before[3] != now[3])

    def _next(self, s):
        """Where read goes on from (read's `next`), by the session's summary."""
        n = s.get("events") or 0
        return max(n - 1, 0) if s["exit"] is None and s.get("status") == "working" else n

    def wait(self, ids=None, timeout=None, gone=lambda: False):
        """Answers once one of those sessions (every one it started, without ids) has changed since
        the previous answer, or once `timeout` seconds have passed: the changed ones, [] for none.
        One at a time: a wait asked while another is open replaces it (that one answers [] at once).
        One whose asker is `gone` (hung up: the agent gave up on the call) ends, its changes kept for
        the next wait (ORC-108). One asked within AGAIN seconds of the last answer, nothing else asked
        between and none of its sessions changed since, answers at once with that answer's entries for
        its sessions: it was sent in the same message, before that answer was read (ORC-112, ORC-113)."""
        watched = None if ids is None else {self._own(i)["run_id"] for i in ids}
        asked = time.monotonic()
        until = asked + (WAIT if timeout is None else timeout)
        with self.seen_lock:
            self.waiting.set()  # the one open before this, if any, ends
            ended = self.waiting = threading.Event()
            again = self.answered if self.answered and asked - self.answered[0] <= AGAIN else None
        over = threading.Event()  # this wait's end: its wants end with it (ORC-111)
        projects = [frozenset()]  # the projects of the sessions it waits on, replaced whole as more come
        threading.Thread(target=self._watch, args=(lambda: projects[0], over), daemon=True).start()
        try:
            return self._wait(watched, until, ended, again, gone, projects)
        finally:
            over.set()

    def _wait(self, watched, until, ended, again, gone, projects):
        while True:
            listed = self.mine()
            latest = {r: s for r, s in self._latest(listed).items() if watched is None or r in watched}
            projects[0] |= {(s.get("meta") or {}).get("project", "") for s in latest.values()} - {""}
            with self.seen_lock:
                changed = [s for s in latest.values() if self._changed(s)]
            if gone():
                return []  # nobody reads this answer: what changed stays for the next wait
            if again is not None and not changed:  # the same message's second wait: the answer it could not read
                return [e for e in again[1] if watched is None or e["run_id"] in watched]
            if changed or time.monotonic() >= until:
                self.mark(changed)
                entries = [{"id": s["id"], "run_id": s["run_id"], "status": self.view(s)["status"], "next": self._next(s),
                            **({"pull": {"url": p[0], "ci": p[1]}} if isinstance(p := self._pull(s), tuple) else {})}
                           for s in sorted(changed, key=lambda s: s.get("started") or 0)]
                with self.seen_lock:
                    if self.waiting is ended:  # not replaced meanwhile: the newer wait's answer is the last
                        self.answered = (time.monotonic(), entries)
                return entries
            if ended.wait(min(LOOK, max(until - time.monotonic(), 0))):
                return []  # replaced by a newer wait, which answers what changed

    def handle(self, op, args, gone=None):
        """An op of the contract, its arguments checked for their shape: its answer's value. A wait
        ends early once `gone` says its asker hung up."""
        do = {"group": self.group_, "list": self.list_}.get(op) or getattr(self, op)
        if op != "wait":
            with self.seen_lock:
                self.answered = None  # a tool asked between two waits: the next wait read the last answer (ORC-112)
        if op == "wait" and gone is not None:
            args = {**args, "gone": gone}
        try:
            return do(**args)
        except (sessions.NotFound, sessions.Conflict, ValueError) as e:
            raise delegation.Refused(str(e), "conflict") from None
        except sessions.Failed as e:
            raise delegation.Refused(f"the session daemon: {e}", "unavailable") from None


def one_line(text):
    """A message as one line."""
    return " ".join(str(text).split())


def brief(e):
    """A conversation's event as an orchestrator reads it: what was said and done, not how."""
    kind = e.get("type")
    if kind == "user":
        return {"type": "user", "text": e.get("text", "")}
    if kind == "text" and e.get("kind") != "thinking" and not e.get("parent"):
        return {"type": "agent", "text": e.get("text", "")}
    if kind == "tool" and not e.get("parent"):
        return {"type": "tool", "name": e.get("name", ""), "input": sessions_brief(e.get("input")),
                **({"error": True} if e.get("error") else {})}
    if kind == "ask":
        return {"type": "question", "id": e.get("id"), "questions": questions(e), "answered": bool(e.get("done"))}
    if kind == "notice":
        return {"type": "notice", "text": e.get("text", "")}
    if kind == "exit":
        return {"type": "ended", "code": e.get("code")}
    return None


def sessions_brief(given):
    """A tool call's input in a line each: what it runs, reads or looks for."""
    if not isinstance(given, dict):
        return {}
    return {k: v.strip().splitlines()[0][:400] for k, v in given.items() if isinstance(v, str) and v.strip()}


def questions(e):
    return [{"question": q.get("question", ""), "header": q.get("header", ""), "multi": bool(q.get("multi")),
             "options": [o.get("label", "") for o in q.get("options") or [] if isinstance(o, dict)]}
            for q in e.get("questions") or [] if isinstance(q, dict)]


def open_question(events):
    """The question a session waits on an answer to, if any: {id, questions}."""
    for e in reversed(events):
        if e.get("type") == "ask" and not e.get("done"):
            return {"id": e.get("id"), "questions": questions(e)}
    return None


def hung_up(conn):
    """Whether the other end of a request's connection closed it: it sends its one line, then
    reads the answer, so anything to read now is its end."""
    try:
        if not select.select([conn], [], [], 0)[0]:
            return False
        return conn.recv(1, socket.MSG_PEEK) == b""
    except (OSError, ValueError):
        return True


class Server(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True

    def __init__(self, path, orchestrator):
        self.orchestrator = orchestrator
        super().__init__(path, Handler)


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        line = self.rfile.readline(delegation.TEXT * 4 + 1)
        try:
            op, args = delegation.request(line)
            answer = delegation.ok(self.server.orchestrator.handle(op, args, gone=lambda: hung_up(self.connection)))
        except delegation.Refused as e:
            answer = delegation.refusal(e)
        except Exception as e:  # noqa: BLE001  the server stays up for the next request
            print(f"orchestrator: {e!r}", file=sys.stderr, flush=True)
            answer = delegation.refusal(delegation.Refused("the server failed at that; see its log", "failed"))
        try:
            self.wfile.write(answer)
        except OSError:
            pass


class Service:
    """Every orchestrator run's socket, opened and closed as their host stages ask (`handle`)."""

    def __init__(self, held, root, every=5):
        self.held, self.root, self.every = held, Path(root), every
        self.runs = {}  # run id: (its server, its owner's pid)
        self.lock = threading.Lock()

    def _state(self, run_id):
        return self.root / "state" / f"{run_id}.json"

    def open(self, args):
        """A run's socket, in a directory of its own that holds nothing else (its container gets
        it): {"dir": …}. Another of that run's goes first (a resumed run)."""
        a = delegation.opening(args)
        run_id = a["run_id"]
        with self.lock:
            # Its directory stays: a container that runs already has it mounted (a restart of the
            # service), and finds the socket made anew in it.
            self._close(run_id, keep=True)
            folder = self.root / run_id
            folder.mkdir(mode=0o700, exist_ok=True)
            (folder / delegation.SOCKET).unlink(missing_ok=True)
            orchestrator = Orchestrator(self.held, run_id=run_id, group=a["group"], role=a["role"], env=a["env"],
                                        max_sessions=a["max_sessions"], allowed=a["roles"], run_date=a["run_date"],
                                        agent=a["agent"])
            old = os.umask(0o077)
            try:
                server = Server(str(folder / delegation.SOCKET), orchestrator)
            finally:
                os.umask(old)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.runs[run_id] = (server, a["owner_pid"])
            state = self._state(run_id)
            state.parent.mkdir(mode=0o700, exist_ok=True)
            fd = os.open(state, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                json.dump(a, f)
        print(f"orchestrator: opened run {run_id} of group {a['group']} as {a['role'] or 'no role'}", flush=True)
        return {"dir": str(folder)}

    def close(self, run_id):
        if not isinstance(run_id, str) or not RUN_ID.fullmatch(run_id):
            raise delegation.Refused("run_id: a run's id, 6 hex chars", "invalid")
        with self.lock:
            self._close(run_id)
        return {}

    def _close(self, run_id, keep=False):
        """Its socket goes, and (unless it is opened again: `keep`) its directory and its state.
        Caller holds `lock`."""
        server, _ = self.runs.pop(run_id, (None, None))
        if server is not None:
            server.shutdown()
            server.server_close()
            print(f"orchestrator: closed run {run_id}", flush=True)
        if not keep:
            shutil.rmtree(self.root / run_id, ignore_errors=True)
            self._state(run_id).unlink(missing_ok=True)

    def restore(self):
        """Opens again what was open when the service last went, of the runs still going."""
        for state in sorted((self.root / "state").glob("*.json")):
            try:
                a = json.loads(state.read_text())
                if not alive(a["owner_pid"]):
                    raise ValueError("its run is over")
                self.open(a)
            except (OSError, ValueError, KeyError, TypeError, delegation.Refused):
                with self.lock:
                    self._close(state.stem)

    def reap(self):
        """Closes the runs whose host stage is gone, however it went."""
        with self.lock:
            gone = [run_id for run_id, (_, pid) in self.runs.items() if not alive(pid)]
            for run_id in gone:
                self._close(run_id)

    def watch(self, stop):
        while not stop.wait(self.every):
            self.reap()

    def handle(self, op, args):
        if op == "hello":
            return {"pid": os.getpid()}
        if op == "open":
            return self.open(args)
        if op == "close":
            return self.close((args or {}).get("run_id") if isinstance(args, dict) else None)
        raise delegation.Refused(f"no op {op!r}: there are hello, open, close", "invalid")


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class Control(socketserver.ThreadingUnixStreamServer):
    """The service's own socket: what the runs' host stages ask."""
    daemon_threads = True

    def __init__(self, path, service):
        self.service = service
        super().__init__(path, ControlHandler)


class ControlHandler(socketserver.StreamRequestHandler):
    def handle(self):
        line = self.rfile.readline(delegation.TEXT * 64)
        try:
            try:
                request = json.loads(line)
            except ValueError:
                raise delegation.Refused("a request is a JSON line", "invalid") from None
            if not isinstance(request, dict) or request.get("v") != delegation.VERSION:
                raise delegation.Refused(f"a request is {{\"v\": {delegation.VERSION}, \"op\": …, \"args\": …}}", "invalid")
            answer = delegation.ok(self.server.service.handle(request.get("op"), request.get("args")))
        except delegation.Refused as e:
            answer = delegation.refusal(e)
        except Exception as e:  # noqa: BLE001  the service stays up for the next request
            print(f"orchestrator: {e!r}", file=sys.stderr, flush=True)
            answer = delegation.refusal(delegation.Refused("the service failed at that; see its log", "failed"))
        try:
            self.wfile.write(answer)
        except OSError:
            pass


def own_root(root: Path):
    """The service's root, yours alone: made if missing, refused if it is not yours."""
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.is_symlink() or root.stat().st_uid != os.getuid():
        raise SystemExit(f"orchestrator: {root} is not yours (another user may have made it first); have it removed (sudo rm -r {root}) and start again")
    os.chmod(root, 0o700)


def parse(argv):
    p = argparse.ArgumentParser(prog="orchestrator", description="Serves the delegation contract to this user's orchestrator runs.")
    p.add_argument("--root", type=Path, default=None, help="where it listens and keeps the runs' directories")
    opts = p.parse_args(argv)
    opts.root = opts.root or delegation.root()
    return opts


def main(argv=None):
    opts = parse(sys.argv[1:] if argv is None else argv)
    own_root(opts.root)
    path = opts.root / delegation.SERVICE
    try:
        delegation.ask_service("hello", {}, {"SANDBOX_DELEGATION_DIR": str(opts.root)})
        print(f"orchestrator: another one answers at {path} already", file=sys.stderr, flush=True)
        return 1
    except delegation.Refused:
        path.unlink(missing_ok=True)
    service = Service(sessions.connect(), opts.root)
    old = os.umask(0o077)
    try:
        control = Control(str(path), service)
    finally:
        os.umask(old)
    service.restore()
    stop = threading.Event()
    threading.Thread(target=service.watch, args=(stop,), daemon=True).start()
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, lambda *_: threading.Thread(target=control.shutdown, daemon=True).start())
    print(f"orchestrator: serving the delegation contract at {path}", flush=True)
    try:
        control.serve_forever()
    finally:
        stop.set()
        control.server_close()
        path.unlink(missing_ok=True)
        # The runs' sockets go with it, their state stays: the next service opens them again.
        for server, _ in list(service.runs.values()):
            server.server_close()
    return 0


if __name__ == "__main__":
    environment.start("orchestrator")  # PATH and the sandbox's settings, from install.sh's file (INST-90)
    sys.exit(main())
