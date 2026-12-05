#!/usr/bin/env python3
"""The orchestrator driver: serves the delegation contract to one orchestrator run, on the socket its
host stage mounts into the run's container (the delegation service's delegation_serve starts it,
one per run, and stops it with the run). Its agent starts sessions on the projects of its project
group, as any role but its own, and talks to them: reads them, sends them messages, answers their
questions, interrupts them, stops and resumes them. They are sessions of the session daemon like
any other: the dashboard and `run.sh --list` show them, marked with their parent, and a person may
answer a question there first.

    main.py --socket PATH --run-id ID --group G --role R --owner-pid PID [--max-sessions N] [--roles a,b]

Nothing the socket carries is trusted. For every request it checks that the project is one of the
group's, that the role is not the orchestrator's own (and one of --roles, when given), that a session
it is asked about is one this orchestrator started (its `parent`, which the session daemon keeps),
and that no more than --max-sessions of them run at once. A resumed orchestrator (the same run id)
finds the sessions it started before, running or stopped, and may resume those.
"""
from __future__ import annotations

import argparse
import os
import secrets
import socketserver
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from interfaces.driver.host import RUN_ID, delegation, sessions  # noqa: E402

MAX_SESSIONS = 3
STATUS = ("starting", "working", "idle", "question")


class Orchestrator:
    """One orchestrator run's view of the sessions: what it may start, and the ones it started."""

    def __init__(self, held, *, run_id, group, role, max_sessions=MAX_SESSIONS, allowed=(), env=None):
        self.held, self.run_id, self.group, self.role = held, run_id, group, role
        self.max, self.allowed = max_sessions, tuple(allowed)
        self.env = dict(os.environ) if env is None else env
        self.lock = threading.Lock()  # one start at a time: the limit holds

    # --- what it may start ---------------------------------------------------------------------

    def projects(self):
        return delegation.projects(self.env, self.group)

    def roles(self):
        """The roles it may hand out: any but its own, of --roles when given."""
        return {name: r for name, r in delegation.roles(self.env).items()
                if name != self.role and (not self.allowed or name in self.allowed)}

    def _may(self, project, role):
        if project not in self.projects():
            raise delegation.Refused(f"'{project}' is not a project of the group '{self.group}'", "forbidden")
        if role == self.role:
            raise delegation.Refused(f"'{role}' is this orchestrator's own role: it hands out any other", "forbidden")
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

    def start(self, project, role, task):
        with self.lock:
            self._may(project, role)
            self._room()
            started = self.held.run(project, "run", secrets.token_hex(3), role=role, task=task, parent=self.run_id,
                                    env=delegation.starter_env(self.env))
        return self.view(started["session"])

    def list_(self):
        return [self.view(s) for s in sorted(self.mine(), key=lambda s: s.get("started") or 0)]

    def read(self, id, after=None):
        s = self._own(id)
        shot = self.held.snapshot(s["id"])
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
                                    branch=meta.get("branch", ""), parent=self.run_id, env=delegation.starter_env(self.env))
        return self.view(started["session"])

    def handle(self, op, args):
        """An op of the contract, its arguments checked for their shape: its answer's value."""
        do = {"group": self.group_, "list": self.list_}.get(op) or getattr(self, op)
        try:
            return do(**args)
        except (sessions.NotFound, sessions.Conflict, ValueError) as e:
            raise delegation.Refused(str(e), "conflict") from None
        except sessions.Failed as e:
            raise delegation.Refused(f"the session daemon: {e}", "unavailable") from None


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
            answer = delegation.ok(self.server.orchestrator.handle(op, args))
        except delegation.Refused as e:
            answer = delegation.refusal(e)
        except Exception as e:  # noqa: BLE001  the server stays up for the next request
            print(f"orchestrator: {e!r}", file=sys.stderr, flush=True)
            answer = delegation.refusal(delegation.Refused("the server failed at that; see its log", "failed"))
        try:
            self.wfile.write(answer)
        except OSError:
            pass


def watch_owner(pid, server, every=2):
    """Ends the server once its run's stage is gone, however it went."""
    while True:
        time.sleep(every)
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            server.shutdown()
            return
        except PermissionError:
            pass


def parse(argv):
    p = argparse.ArgumentParser(prog="orchestrator", description="Serves the delegation contract to one orchestrator run.")
    p.add_argument("--socket", required=True)
    p.add_argument("--run-id", required=True)
    p.add_argument("--group", required=True)
    p.add_argument("--role", default="")
    p.add_argument("--owner-pid", type=int)
    p.add_argument("--max-sessions", type=int, default=MAX_SESSIONS)
    p.add_argument("--roles", default="", help="the roles it may start, comma-separated (any but its own without)")
    opts = p.parse_args(argv)
    if not RUN_ID.fullmatch(opts.run_id):
        p.error("--run-id is a run's id: 6 hex chars")
    if opts.max_sessions < 1:
        p.error("--max-sessions is 1 or more")
    opts.roles = [r for r in (x.strip() for x in opts.roles.split(",")) if r]
    return opts


def main(argv=None):
    opts = parse(sys.argv[1:] if argv is None else argv)
    orchestrator = Orchestrator(sessions.connect(), run_id=opts.run_id, group=opts.group, role=opts.role,
                                max_sessions=opts.max_sessions, allowed=opts.roles)
    try:
        os.unlink(opts.socket)
    except FileNotFoundError:
        pass
    old = os.umask(0o077)
    try:
        server = Server(opts.socket, orchestrator)
    finally:
        os.umask(old)
    if opts.owner_pid:
        threading.Thread(target=watch_owner, args=(opts.owner_pid, server), daemon=True).start()
    print(f"orchestrator: serving run {opts.run_id} of group {opts.group} on {opts.socket}", flush=True)
    try:
        server.serve_forever()
    finally:
        server.server_close()
        try:
            os.unlink(opts.socket)
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
