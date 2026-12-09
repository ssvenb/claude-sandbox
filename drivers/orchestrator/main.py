#!/usr/bin/env python3
"""The orchestrator driver: one long-running service of this user's that serves the delegation
contract to every orchestrator run on this machine. It is started by hand or by its systemd user unit
(install.sh registers claude-sandbox-orchestrator.service), never by a run: a run's host stage asks
it, on its socket, for a socket of the run's own (the delegation service's delegation_serve), mounts
that read-only into the run's container, and asks it to close it once the run is over.

    main.py [--root DIR]          DIR: where it listens (service.sock) and keeps each run's directory
                                  (the delegation service's root(): $XDG_RUNTIME_DIR's, by default)

On a run's socket, its agent starts sessions on the projects of its project group, as any role but
its own, and talks to them: reads them, sends them messages, answers their questions, interrupts
them, stops and resumes them. They are sessions of the session daemon like any other: the dashboard
and `run.sh --list` show them, marked with their parent, and a person may answer a question there
first. They run with the environment the run's open handed over: its starter's.

Nothing a run's socket carries is trusted. For every request it checks that the project is one of
the group's, that the role is not the orchestrator's own (and one of its roles, when it was given
some), that a session it is asked about is one this orchestrator started (its `parent`, which the
session daemon keeps), and that no more than its limit of them run at once. A resumed orchestrator
(the same run id) finds the sessions it started before, running or stopped, and may resume those.

What it opened it keeps in its root's state/, so a restart of the service (an update) opens the
runs' sockets again where their containers have them; a run whose host stage is gone is closed.
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import signal
import socketserver
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from interfaces.driver.host import RUN_ID, delegation, sessions  # noqa: E402

MAX_SESSIONS = 3
STATUS = ("starting", "working", "idle", "question")


class Orchestrator:
    """One orchestrator run's view of the sessions: what it may start, and the ones it started."""

    def __init__(self, held, *, run_id, group, role, env, max_sessions=MAX_SESSIONS, allowed=()):
        self.held, self.run_id, self.group, self.role = held, run_id, group, role
        self.max, self.allowed = max_sessions, tuple(allowed)
        self.env = env  # its run's starter's: what the sessions it starts run with, and whose configuration it checks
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

    def start(self, project, role, task, branch=None, effort=None):
        with self.lock:
            self._may(project, role)
            self._room()
            started = self.held.run(project, "run", secrets.token_hex(3), role=role, task=task, branch=branch or "",
                                    parent=self.run_id, env=self.env)
            if effort:  # picked while it boots: the daemon sends it ahead of the task, as the composer's pick
                self.held.tell(started["session"]["id"], {"type": "effort", "level": effort})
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
                                    branch=meta.get("branch", ""), parent=self.run_id, env=self.env)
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
                                        max_sessions=a["max_sessions"], allowed=a["roles"])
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
        raise SystemExit(f"orchestrator: {root} is not yours; remove it and start again")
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
    sys.exit(main())
