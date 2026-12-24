#!/usr/bin/env python3
"""Layer 3, the delegation service's daemon (REQUIREMENTS.md › Plugins › orchestrator › Delegation
service): one per user, its systemd user unit's command (service.json), on the service interface
(services/interface). It keeps the orchestrator runs' sockets, checks the shape of what comes on them
(contract.py) and hands it to the orchestrator driver, which does what is asked and answers it (ORC-295):
no service calls another (SVC-01), so this one starts no session, asks no forge and reads no settings.

    open_run(…, starter)       the driver interface's: `starter` the environment the sessions the run
                               starts get (ORC-67)
    delegation_serve(run?, max_sessions?, roles?, close?)   the run's plugin's (or the driver's, naming the
                               run): the run's socket made anew, {"dir": its directory}, or closed: {}. A
                               plugin's waits WAIT s for an orchestrator driver, then is refused (ORC-296)
    <a tool of ORC-55>         the run's container's, on its run socket (SVC-26): its arguments' shape
                               checked (ORC-159), then handed over, and answered with the driver's answer
    requests                   the orchestrator driver's stream (ORC-302): {"runs": [run, …]}, the runs whose
                               socket is open, each {run, env, starter, max_sessions, roles} as it was
                               opened; then {"open": run}, {"close": id}, {"request": {id, run, op, args}}
                               and {"gone": id}, a request whose asker hung up. One driver at a time: the
                               kind conflict for another (ORC-299)
    answer(request, part, last)   the driver's: a request's answer, {"ok": value} or {"error": {kind,
                               message}} as JSON text, in parts (a request's line is at most 1 MiB, SVC-22)

A request that finds no driver connected within WAIT s fails, naming its unit (ORC-297); one whose driver
went before it answered fails, saying that it may have been carried out, and is handed out never again
(ORC-298). What a run's socket was opened with is kept with the run: a restart of the service opens it
again where its container has it (ORC-64); a run whose process is gone is closed within 10 s (ORC-77).
"""
from __future__ import annotations

import json
import os
import queue
import re
import secrets
import shutil
import stat
import sys
import threading
import time
from pathlib import Path

if __name__ == "__main__":  # as its unit runs it: the core's packages, from this checkout
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from common.host import get_logger  # noqa: E402
from orchestration.host.storage import Storage  # noqa: E402
from services.delegation.host import contract  # noqa: E402
from services.interface import wire  # noqa: E402
from services.interface.server import RUNS, Error, Refused, Service, hung_up  # noqa: E402

SERVICE = "delegation"  # its name, and its directory's (SVC-10, ORC-59)
RUN_DIR = "run-"  # a run's socket's directory in the service's: run-<its id on the services> (SVC-39)
GROUP = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}")
WAIT = 10.0  # seconds an orchestrator driver has to connect (ORC-296, ORC-297)
LOOK = 0.2  # seconds between two looks at whether a stream's or a request's other end is still there
HANDOVER = 2.0  # seconds a driver waits for the one before it, which is going, to be gone
ANSWER = 64 << 20  # characters an answer may hold, at most


class Request:
    """A tool asked on a run's socket: handed to a driver at most once (`driver`), then its answer."""

    def __init__(self, run: str, op: str, args: dict):
        self.id, self.run, self.op, self.args = secrets.token_hex(8), run, op, args
        self.driver = None  # the connection it was handed to
        self.parts: list[str] = []
        self.answer = None
        self.done = threading.Event()

    def told(self) -> dict:
        return {"request": {"id": self.id, "run": self.run, "op": self.op, "args": self.args}}

    def finish(self, answer: dict) -> None:
        if not self.done.is_set():
            self.answer = answer
            self.done.set()


class Driver:
    """The orchestrator driver connected: what it is told next."""

    def __init__(self, call):
        self.call, self.said = call, queue.Queue()


def failed(message: str) -> dict:
    return {"error": {"kind": "failed", "message": message}}


class Delegation(Service):
    """The delegation service (ORC-58, ORC-216)."""

    def __init__(self):
        super().__init__(SERVICE, run_args={"starter": ("object", False)}, log=get_logger("delegation service"))
        self.changed = threading.Condition()  # who is connected, and what waits for it
        self.driver: Driver | None = None
        self.asked: dict[str, Request] = {}  # the requests not answered yet
        self.op("delegation_serve", args={"run": ("string", False), "max_sessions": ("integer", False),
                                          "roles": ("array", False), "close": ("boolean", False)},
                callers=("driver", "plugin"))(self.serve_socket)
        self.op("requests", callers=("driver",), stream=True)(self.requests)
        self.op("answer", args={"request": "string", "part": "string", "last": ("boolean", False)},
                callers=("driver",))(self.take_answer)
        for tool in contract.OPS:
            self.op(tool, args=contract.declared(tool), callers=("container",))(self._tool(tool))

    def namespace(self, env):
        return Storage("delegation", RUNS, env)

    # --- a run's socket ---------------------------------------------------------------------------

    def folder(self, run_id: str) -> Path:
        return self.dir / f"{RUN_DIR}{run_id}"

    def serve_socket(self, call, run=None, max_sessions=None, roles=None, close=None):
        """delegation_serve (ORC-61, ORC-62, ORC-296)."""
        if call.run is None:  # the driver's: it names the run
            if run is None:
                raise Error("bad_request", "delegation_serve: the driver names the run (run)")
            found = self.runs.get(run)
            if found is None:
                raise Error("not_found", f"delegation_serve: run {run} is not open on the delegation service")
        else:
            found = call.run
        if close:
            self.unserve(found)
            with found.lock:
                found.state.pop("serving", None)
            self.save(found)
            return {}
        most = 3 if max_sessions is None else max_sessions
        if most < 1:
            raise Error("bad_request", f"delegation_serve: max_sessions is a number from 1 on, not {most}")
        roles = list(roles or [])
        if not all(isinstance(r, str) and GROUP.fullmatch(r) for r in roles):
            raise Error("bad_request", "delegation_serve: roles is a list of role names")
        self._servable(found)
        if call.run is not None:  # the run starts: nobody would answer its agent (ORC-296)
            with self.changed:
                if not self.changed.wait_for(lambda: self.driver is not None, WAIT):
                    raise Error("failed", f"no orchestrator driver is connected to the delegation service: start its systemd user "
                                          f"unit {contract.DRIVER_UNIT} (systemctl --user start {contract.DRIVER_UNIT}), which "
                                          "./install.sh registers")
        serving = {"max_sessions": most, "roles": roles}
        with found.lock:
            found.state["serving"] = serving  # before a driver is told of it: one that connects meanwhile finds it too
        path = self.serve_run(found, serving)
        self.save(found)
        return {"dir": str(path.parent)}

    @staticmethod
    def _servable(run) -> None:
        if not GROUP.fullmatch(run.args["env"].get("SANDBOX_GROUP") or ""):
            raise Error("bad_request", f"run {run.id} has no project group to delegate in (SANDBOX_GROUP)")
        # What its sessions run with: its starter's environment, which open_run hands over; never the
        # run's own (its group, role and settings: ORC-67), so a run opened without one is served nothing.
        starter = run.args.get("starter")
        if not starter:
            raise Error("refused", f"run {run.id}'s starter's environment was not handed over with open_run: the "
                                   "sessions it starts would run with the orchestrator run's own (ORC-67)")
        if not all(isinstance(k, str) and isinstance(v, str) for k, v in starter.items()):
            raise Error("bad_request", "open_run: starter maps names to strings")

    def serve_run(self, run, serving: dict) -> Path:
        """The run's socket in its directory (made anew where there is one: a resumed run, a restart); the
        driver told of it."""
        self._servable(run)
        path = self.listen(run, self.folder(run.id), contract.SOCKET)
        self._tell({"open": self._described(run, serving)})
        env = run.args["env"]
        self.log.info(f"run {run.id}: its socket is open (group {env['SANDBOX_GROUP']}, "
                      f"{'role ' + env['SANDBOX_ROLE'] if env.get('SANDBOX_ROLE') else 'no role'})")
        return path

    def unserve(self, run) -> None:
        """The run's socket closed, and its directory gone (ORC-62)."""
        folder = self.folder(run.id)
        self.unlisten(run, folder / contract.SOCKET)
        shutil.rmtree(folder, ignore_errors=True)
        self._tell({"close": run.id})

    @staticmethod
    def _described(run, serving: dict) -> dict:
        return {"run": run.id, "env": run.args["env"], "starter": run.args.get("starter"), **serving}

    # --- a tool asked, and the driver that answers (ORC-295..ORC-298) --------------------------------

    def _tool(self, tool):
        def ask(call, **args):
            try:
                checked = contract.check(tool, args)
            except contract.Refused as e:
                raise Error(e.kind, str(e)) from None
            answer = self._handed(Request(call.run.id, tool, checked), call)
            if "ok" in answer:
                return answer["ok"]
            raise Error(str(answer["error"].get("kind")), str(answer["error"].get("message")))
        return ask

    def _handed(self, request: Request, call) -> dict:
        """The request's answer: handed to the driver connected, or to the first that connects within WAIT s."""
        until = time.monotonic() + WAIT
        with self.changed:
            self.asked[request.id] = request
            self._hand_over(request)
        try:
            while not request.done.wait(LOOK):
                if hung_up(call.conn):  # nobody reads the answer: a wait it is may end
                    self._tell({"gone": request.id})
                    return failed("the caller hung up")
                if request.driver is None and time.monotonic() >= until:
                    with self.changed:
                        if request.driver is None:
                            return failed("no orchestrator driver is connected to the delegation service: its systemd user unit is "
                                          f"{contract.DRIVER_UNIT} (on the host: systemctl --user status {contract.DRIVER_UNIT})")
            return request.answer
        finally:
            with self.changed:
                self.asked.pop(request.id, None)

    def _hand_over(self, request: Request) -> None:
        """Called with `changed` held: the request the connected driver's, if there is one."""
        if self.driver is not None:
            request.driver = self.driver
            self.driver.said.put(request.told())

    def _tell(self, what: dict) -> None:
        with self.changed:
            if self.driver is not None:
                self.driver.said.put(what)

    def requests(self, call):
        """The orchestrator driver's stream, one at a time (ORC-299)."""
        me = Driver(call)
        with self.changed:
            # One that is going (killed, restarted) is gone in a moment.
            if not self.changed.wait_for(lambda: self.driver is None, HANDOVER):
                raise Error("conflict", "another orchestrator driver is connected to the delegation service already")
            with self.lock:
                runs = [self._described(r, r.state["serving"]) for r in self.runs.values() if r.state.get("serving")]
            self.driver = me
            for request in self.asked.values():  # what waited for one
                if request.driver is None:
                    self._hand_over(request)
            self.changed.notify_all()
        self.log.info("the orchestrator driver is connected")
        try:
            yield {"runs": runs}
            while not self.stopping.is_set() and not call.closed.is_set():
                try:
                    yield me.said.get(timeout=LOOK)
                except queue.Empty:
                    continue
        finally:
            with self.changed:
                self.driver = None
                for request in self.asked.values():
                    if request.driver is me:
                        request.finish(failed(f"the orchestrator driver went before it answered {request.op}: it may have been carried out"))
                self.changed.notify_all()
            self.log.info("the orchestrator driver's connection ended")

    def take_answer(self, call, request, part, last=False):
        """A part of a request's answer; with `last`, the answer. One nobody waits for any more: not_found."""
        with self.changed:
            found = self.asked.get(request)
            if found is None or found.driver is None or found.done.is_set():
                raise Error("not_found", f"answer: no request {request} waits for an answer")
        found.parts.append(part)
        if sum(map(len, found.parts)) > ANSWER:
            found.finish({"error": {"kind": "too_large", "message": f"{found.op}'s answer is more than {ANSWER >> 20} MiB"}})
        elif last:
            try:
                said = json.loads("".join(found.parts))
            except ValueError:
                said = None
            if not isinstance(said, dict) or not ("ok" in said or isinstance(said.get("error"), dict)):
                said = failed(f"the orchestrator driver answered {found.op} with what is no answer")
            found.finish(said)
        return None

    # --- the runs (SVC-34..SVC-37) ----------------------------------------------------------------

    def opened(self, run, restored):
        """A run taken back after a restart whose socket was open: its socket made again in the
        directory its container has mounted (ORC-64)."""
        serving = run.state.get("serving")
        if restored and isinstance(serving, dict):
            self.serve_run(run, serving)
        return None

    def closing(self, run):
        """The run closed (its process ended, ORC-77; the driver interface's close_run): its socket gone.
        The sessions it started run on (ORC-71)."""
        self.unserve(run)

    # --- the daemon -------------------------------------------------------------------------------

    def start(self, environ=None):
        """SEC-59: a directory of the service's that is a link or not the user's own stops it,
        naming `sudo rm -r` of it; then the server half's checks, its address (ORC-161: another one
        listening there stops it) and its runs taken back (ORC-64)."""
        folder = wire.directory(SERVICE, environ)
        try:
            st = os.lstat(folder)
        except FileNotFoundError:
            st = None
        except OSError as e:
            raise Refused(f"{folder}: {e.strerror}") from None
        if st is not None and (stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid()):
            what = "a link" if stat.S_ISLNK(st.st_mode) else "not a directory" if not stat.S_ISDIR(st.st_mode) \
                else f"not yours (owner uid {st.st_uid})"
            raise Refused(f"{folder} is {what} (another user may have made it first): have it removed "
                          f"(sudo rm -r {folder}) and start the service again")
        super().start(environ)


if __name__ == "__main__":
    sys.exit(Delegation().main())
