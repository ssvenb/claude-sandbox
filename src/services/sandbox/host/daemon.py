#!/usr/bin/env python3
"""Layer 3, the sandbox service's daemon (REQUIREMENTS.md › Services › The sandbox service): one per
user, its systemd user unit's command (service.json), on the service interface (services/interface).
It is the session daemon (SBX-07): every session of this user (sessions.py: each under its holder,
holder.py, in a systemd scope of its own), and every run's host stage (SBX-01..SBX-06).

Its sessions' ops, the driver's alone (SBX-07, SVC-27):

    start(argv, cwd, …)    {"session": summary, "new": whether it is}: a session started, or the live one of its key
    list, get(id), snapshot(id), prompt(id, …), tell(id, command), side(id, …), stop(id), remove(id)
    attach(id, most?, since?)   a stream: the conversation's snapshot, then {"event": e} each
                           ({"event": chat event} of a chat, {"o": base64} of what a terminal prints),
                           {"end": true} once it has ended; a terminal's client sends {"in": base64}
                           (what was typed) and {"size": [rows, cols]} on the same connection
    watch                  a stream: every summary, then {"session": summary} or {"gone": id} each

A run (open_run: its id on the services, its process, its environment, the driver interface's job
command `job`, its enabled plugins `plugins` [{name, sibling}], its agent `agent`; its standard
output and error handed beside the request): the daemon starts the run's job (SBX-01), one process
for the run, which runs its hooks and calls back, as each plugin and the agent of the run, the
helpers below (SBX-02, SBX-08), with the run's standard output and error as its own. The run's
process asks for the spec once the job's host stages are done (`stage`, SBX-03); when the run closes
(its close_run, once its container is gone, or its process's end: SVC-34) the job runs its on_exit
hooks and ends (SBX-04), killed with what it started 60 s after (SBX-05); close_run answers once it
has ended.

    pass_env(values), pass_value, pass_mount, pass_feature, pass_port, pass_build_arg,
    sibling_pass(helper, args), plugin_siblings, plugin_spec(names), workspace_mirror(path?),
    sandbox_docker(op, payload?, entries?)          a run's plugin's or agent's (spec.py's Helpers)
    pass_socket(name, container_dir)    a listening socket in runs/<run>/sockets/<n>/, mounted
                                        read-only, handed beside the answer (SBX-06)
    pass_data_dir(container_dir, read_only?)   {dir}: the project's data directory, named after the
                                        run's project, made where missing (0700), mounted there and
                                        read-only in every sibling (SBX-09); a bad name refused (DM-04)
    turn(owner?, label?, siblings?), staged(error?), exit_wait(wait)   the run's job's own, as the agent
    stage(run, wait)                    the driver's: the spec once staged ({entries, build}), None
                                        until then (within `wait` s), failed with why where a hook stopped it

What it keeps of a run (its spec, where its job is) is in runs/<run>/run.json, taken back with the
run on a restart (SVC-37); a stop or restart of its unit ends no session, no job and no run (SVC-38).
"""
from __future__ import annotations

import base64
import builtins
import os
import queue
import re
import socket
import sys
import threading
import time
from pathlib import Path

if __name__ == "__main__":  # as its unit runs it: the core's packages, from this checkout
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from services.interface import wire  # noqa: E402
from common.host import Die  # noqa: E402
from services.interface.server import Error, Service, jobs, started  # noqa: E402
from services.sandbox.host import sessions as held  # noqa: E402
from services.sandbox.host.spec import DATA, Helpers, Spec, bad_project_name, data_home, project_name  # noqa: E402

SERVICE = "sandbox"  # its name (its directory: sessions, SVC-10)
RUNNERS = ("plugin", "agent")  # a run's plugins and its agent: the helpers' callers (SBX-08)
EXIT_HOOKS = 60  # seconds a run's on_exit hooks have before its job is killed (SBX-05)
ENDED = 75  # seconds close_run waits, at most, for the run's job to end
WAIT = 60  # seconds stage and exit_wait wait at most, per call
LIVE = 1.0  # seconds between two looks of a stream at whether its client is still there
SOCKETS = "sockets"  # in a run's directory: the directories of its sockets (SBX-06)
SOCKET_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
DRAIN = 2.0  # seconds a daemon that stops waits, at most, for what its streams' clients sent before
SETTLE = 0.2  # seconds a watcher's changes are gathered for: streamed text changes a summary with every word


def _session(fn):
    """A sessions' op: the sessions' refusals as the wire's kinds."""
    def op(call, **args):
        try:
            return fn(call, **args)
        except held.NotFound as e:
            raise Error("not_found", str(e) or "no such session") from None
        except held.Conflict as e:
            raise Error("conflict", str(e)) from None
        except (ValueError, TypeError, KeyError) as e:
            raise Error("bad_request", str(e) if not isinstance(e, KeyError) else f"missing {e}") from None
    return op


def who(call) -> str:
    """Who a refusal names: "Plugin 'x'" or "Agent 'y'"."""
    return f"{call.caller.kind.capitalize()} '{call.caller.name}'"


class Sandbox(Service):
    """The sandbox service: the sessions, and each open run's spec and job."""

    def __init__(self):
        super().__init__(SERVICE, run_args={"plugins": ("array", False), "agent": ("string", False)})
        self.sessions: held.Sessions | None = None
        self.specs: dict[str, Spec] = {}
        self.staged: dict[str, threading.Event] = {}
        self.loaded: dict[str, threading.Event] = {}  # a run's job has loaded its plugins and agent (declared)
        self.going: dict[str, threading.Event] = {}  # the run's process said its hooks may run (go)
        self.ended: dict[str, threading.Event] = {}
        self.handed: dict[str, list] = {}  # a run's standard output and error, from its open_run to its job
        self.streams: dict = {}  # the calls of the streams being served: drained as the daemon stops
        session = dict(callers=("driver",))
        self.op("start", args={"argv": "array", "cwd": "string", "env": ("object", False), "ui": ("string", False),
                               "run_id": ("string", False), "key": ("string", False), "meta": ("object", False),
                               "info": ("object", False), "prompt": ("object", False), "title": ("string", False),
                               "size": ("array", False), "effort": ("string", False), "model": ("string", False),
                               "locks": ("object", False)}, **session)(_session(self.start_session))
        self.op("list", **session)(_session(lambda call: self.sessions.list()))
        self.op("get", args={"id": "string"}, **session)(_session(lambda call, id: self._summary(self.sessions.get(id))))
        self.op("snapshot", args={"id": "string"}, **session)(
            _session(lambda call, id: self.sessions.listen_once(self.sessions.get(id))))
        self.op("prompt", args={"id": "string", "text": ("string", False), "images": ("array", False),
                                "files": ("array", False), "nonce": ("string", False)}, **session)(_session(self.prompt))
        self.op("tell", args={"id": "string", "command": "object"}, **session)(_session(self.tell))
        self.op("side", args={"id": "string", "side": ("string", False), "text": ("string", False),
                              "close": ("boolean", False)}, **session)(_session(self.side))
        self.op("stop", args={"id": "string"}, **session)(_session(self.stop_session))
        self.op("remove", args={"id": "string"}, **session)(_session(self.remove))
        self.op("attach", args={"id": "string", "most": ("integer", False), "since": ("integer", False)},
                stream=True, **session)(self.attach)
        self.op("watch", stream=True, **session)(self.watch_sessions)
        # A run's: its hooks' helpers (SBX-08), its job's own, the spec its process asks for.
        helper = dict(callers=RUNNERS)
        self.op("pass_env", args={"values": "object"}, **helper)(self._helper(self.pass_env))
        self.op("pass_value", args={"name": "string", "value": "string"}, **helper)(
            self._helper(lambda h, name, value: h.pass_value(name, value)))
        self.op("pass_mount", args={"host_path": "string", "container_path": "string", "mode": ("string", False)}, **helper)(
            self._helper(lambda h, host_path, container_path, mode="rw": h.pass_mount(host_path, container_path, mode)))
        self.op("pass_feature", args={"name": "string"}, **helper)(self._helper(lambda h, name: h.pass_feature(name)))
        self.op("pass_port", args={"container_port": "string", "host_port": ("string", False), "host_ip": ("string", False)},
                **helper)(self._helper(lambda h, container_port, host_port="", host_ip="": h.pass_port(container_port, host_port, host_ip)))
        self.op("pass_build_arg", args={"name": "string", "value": "string"}, **helper)(
            self._helper(lambda h, name, value: h.pass_build_arg(name, value)))
        self.op("pass_socket", args={"name": "string", "container_dir": "string"}, **helper)(self.pass_socket)
        self.op("pass_data_dir", args={"container_dir": "string", "read_only": ("boolean", False)}, **helper)(
            self.pass_data_dir)
        self.op("sibling_pass", args={"helper": ("string", False), "args": ("array", False)}, **helper)(
            self._helper(lambda h, helper=None, args=(): h.sibling_pass(helper, *args)))
        self.op("plugin_siblings", **helper)(self.plugin_siblings)
        self.op("plugin_spec", args={"names": "array"}, **helper)(self.plugin_spec)
        self.op("workspace_mirror", args={"path": ("string", False)}, **helper)(self.workspace_mirror)
        self.op("sandbox_docker", args={"op": "string", "payload": ("string", False), "entries": ("array", False)},
                **helper)(self.sandbox_docker)
        self.op("turn", args={"owner": ("string", False), "label": ("string", False), "siblings": ("boolean", False)},
                callers=("agent",))(self.turn)
        self.op("declared", args={"credentials": ("array", False), "providers": ("array", False), "error": ("string", False)},
                callers=("agent",))(self.done_loading)
        self.op("go_wait", args={"wait": "integer"}, callers=("agent",))(self.go_wait)
        self.op("staged", args={"error": ("string", False)}, callers=("agent",))(self.done_staging)
        self.op("exit_wait", args={"wait": "integer"}, callers=("agent",))(self.exit_wait)
        self.op("declarations", args={"run": "string", "wait": "integer"}, callers=("driver",))(self.declarations)
        self.op("go", args={"run": "string"}, callers=("driver",))(self.go)
        self.op("stage", args={"run": "string", "wait": "integer"}, callers=("driver",))(self.stage)

    # --- the daemon ---------------------------------------------------------------------------------

    def bind(self) -> None:
        """Its socket; a session daemon a client of before INST-142 started there, made to give way
        first (its sessions run on under their holders, and are taken back here)."""
        old_daemon(self.dir / wire.SOCKET)
        super().bind()

    def start(self, environ=None) -> None:
        super().start(environ)
        self.sessions = held.Sessions(self.dir)
        self.sessions.restore()

    def serve(self) -> None:
        """Until stop(); then what is known of the sessions saved, before the process ends (main())."""
        super().serve()
        if self.sessions is not None:
            self.sessions.save()

    def stop(self, *_):
        """No more requests; the sessions run on, what is known of them saved for the next daemon. What
        a stream's client already sent is read and handed on first (keys typed as it goes, #316), and
        it can send nothing more: that fails, for it to send it to the next daemon (terminal.py)."""
        with self.lock:
            streams = list(self.streams.values())
        for call in streams:
            try:
                call.conn.shutdown(socket.SHUT_RD)
            except OSError:
                pass
        deadline = time.monotonic() + DRAIN
        for call in streams:
            call.closed.wait(max(0.0, deadline - time.monotonic()))
        super().stop()
        if self.sessions is not None:
            self.sessions.save()

    # --- the sessions (SBX-07) ------------------------------------------------------------------------

    def _summary(self, s):
        with self.sessions.lock:
            return s.summary()

    def start_session(self, call, argv, cwd, env=None, ui="chat", run_id="", key="", meta=None, info=None, prompt=None,
                      title="", size=None, effort=None, model=None, locks=None):
        s, new = self.sessions.start(argv=argv, cwd=cwd, env=env, ui=ui, run_id=run_id, key=key, meta=meta, info=info,
                                     prompt=prompt, title=title, size=size, effort=effort, model=model, locks=locks)
        with self.sessions.lock:
            return {"session": s.summary(), "new": new}

    def prompt(self, call, id, text=None, images=None, files=None, nonce=None):
        s = self.sessions.get(id)
        s.prompt(text, images, files, nonce)
        return self._summary(s)

    def tell(self, call, id, command):
        s = self.sessions.get(id)
        if not isinstance(command.get("type"), str):
            raise ValueError("a command is an object with its type")
        s.tell(command)
        return self._summary(s)

    def side(self, call, id, side=None, text=None, close=False):
        return {"id": self.sessions.get(id).side(side, text, close=bool(close))}

    def stop_session(self, call, id):
        s = self.sessions.get(id)
        s.stop()
        return self._summary(s)

    def remove(self, call, id):
        self.sessions.remove(self.sessions.get(id))
        return {}

    def attach(self, call, id, most=held.TAIL, since=None):
        """A session's conversation and what follows (a stream); a terminal's takes what is typed."""
        try:
            s = self.sessions.get(id)
        except held.NotFound as e:
            raise Error("not_found", str(e) or "no such session") from None
        first, q = self.sessions.listen(s, None if most is not None and most < 0 else most, since)

        def said(message):  # of a terminal session: what was typed, and the size of the terminal it is shown in
            if not isinstance(message, dict):
                return
            if "in" in message:
                s.type(base64.b64decode(message["in"]))
            elif "size" in message:
                s.resize(*message["size"])
        call.said = said
        with self.lock:
            self.streams[builtins.id(call)] = call
        try:
            yield first
            while not self.stopping.is_set() and not call.closed.is_set():
                try:
                    event = q.get(timeout=LIVE)
                except queue.Empty:
                    continue
                if event is None:
                    return
                if isinstance(event, bytes):
                    yield {"o": base64.b64encode(event).decode()}
                else:
                    yield {"event": event}
        finally:
            with self.lock:
                self.streams.pop(builtins.id(call), None)
            self.sessions.unlisten(s, q)

    def watch_sessions(self, call):
        """Every session's summary, then each that changed, or went (a stream)."""
        first, q = self.sessions.watch()
        with self.lock:
            self.streams[builtins.id(call)] = call
        try:
            yield first
            while not self.stopping.is_set() and not call.closed.is_set():
                try:
                    changed = {q.get(timeout=LIVE)}
                except queue.Empty:
                    continue
                time.sleep(SETTLE)
                while True:
                    try:
                        changed.add(q.get_nowait())
                    except queue.Empty:
                        break
                for sid in changed:
                    summary = self.sessions.summary(sid)
                    yield {"session": summary} if summary else {"gone": sid}
        finally:
            with self.lock:
                self.streams.pop(builtins.id(call), None)
            self.sessions.unwatch(q)

    # --- a run: its job (SBX-01, SBX-04, SBX-05) -------------------------------------------------------

    def _open_run(self, call, run, pid, env, job=None, **args):
        fds, call.fds = call.fds[:2], call.fds[2:]
        self.handed[run] = fds
        try:
            return super()._open_run(call, run, pid, env, job=job, **args)
        finally:
            for fd in self.handed.pop(run, []):
                wire.close_fd(fd)

    def opened(self, run, restored: bool):
        if restored:
            self.specs[run.id] = Spec.load(run.state["spec"]) if run.state.get("spec") else Spec()
        else:
            self.specs[run.id] = Spec()
            run.state.update(spec=self.specs[run.id].dump(), staged=False, error=None, job=None, mirror="", declared=None,
                             go=False)
        self.staged[run.id] = threading.Event()
        self.loaded[run.id] = threading.Event()
        self.going[run.id] = threading.Event()
        self.ended[run.id] = threading.Event()
        for flag, events in (("staged", self.staged), ("declared", self.loaded), ("go", self.going)):
            if run.state.get(flag):
                events[run.id].set()
        if not restored and run.args.get("job"):
            self._start_job(run)
        return None

    def _start_job(self, run) -> None:
        """The run's job: the driver interface's job command `stage <run> <pid>`, the run's
        environment, the agent's token (the job signs each plugin's itself, under the service key)."""
        fds = self.handed.get(run.id) or []
        out, err = (fds + [None, None])[:2]
        agent = run.args.get("agent") or "agent"
        token = wire.sign(f"agent:{agent}@{run.id}", self.key)
        pid, unit = jobs.start([*run.args["job"], "stage", run.id, str(run.pid)], run.args["env"], token, out,
                               err if err is not None else out)
        run.state["job"] = {"pid": pid, "start": started(pid), "unit": unit}

    def job_alive(self, run) -> bool:
        job = run.state.get("job")
        return bool(job) and started(job["pid"]) == job["start"] and job["start"] is not None

    def closing(self, run) -> None:
        """SBX-04: the run's job told (exit_wait answers, run.closed set), and killed with what it
        started 60 s on (SBX-05) where it has not ended by then; its sockets go with the run's directory."""
        self.specs.pop(run.id, None)
        self.staged.pop(run.id, None)
        self.loaded.pop(run.id, None)
        self.going.pop(run.id, None)
        ended = self.ended.pop(run.id, None) or threading.Event()
        self.ended[f"closed:{run.id}"] = ended
        job = run.state.get("job")
        if not job or not self.job_alive(run):
            ended.set()
            return

        def end():
            deadline = time.monotonic() + EXIT_HOOKS
            while time.monotonic() < deadline:
                if started(job["pid"]) != job["start"]:
                    break
                time.sleep(0.2)
            else:
                jobs.kill(job["pid"], job.get("unit"))
            ended.set()
            self.ended.pop(f"closed:{run.id}", None)
        threading.Thread(target=end, daemon=True, name=f"end {run.id}").start()

    def _close_run(self, call, run):
        """close_run: answered once the run's job has run its on_exit hooks and ended (or was killed)."""
        super()._close_run(call, run)
        ended = self.ended.get(f"closed:{run}")
        if ended is not None:
            ended.wait(ENDED)
            self.ended.pop(f"closed:{run}", None)
        return None

    # --- the run's job's own --------------------------------------------------------------------------

    def _run(self, call, op):
        if call.run is None:
            raise Error("refused", f"{call.caller.identity} may not call {op}: it is no run's")
        spec = self.specs.get(call.run.id)
        if spec is None:
            raise Error("refused", f"{call.caller.identity} may not call {op}: its run is not open on the sandbox service")
        return call.run, spec

    def turn(self, call, owner=None, label=None, siblings=True):
        run, spec = self._run(call, "turn")
        with run.lock:
            if owner is None:
                spec.end()
            else:
                spec.begin(owner, label or owner, bool(siblings))
            self._keep(run, spec)
        return None

    def done_loading(self, call, credentials=None, providers=None, error=None):
        """The job has loaded the run's agent.py and plugin.py ones (their register(api)): what they
        declare for the credentials service (timed credentials, token providers: CRED-13), or why it
        could not (AGT-80, PLG-16, CRED-08); the run's process opens the run on the other services with it."""
        run, spec = self._run(call, "declared")
        with run.lock:
            run.state["declared"] = {"error": error} if error else {"credentials": list(credentials or []),
                                                                     "providers": list(providers or [])}
            self._keep(run, spec)
        self.loaded[run.id].set()
        return None

    def go_wait(self, call, wait):
        """Whether the run's process said the job's hooks may run (the run open on the services they
        call), after `wait` s at most."""
        run, _ = self._run(call, "go_wait")
        return self.going[run.id].wait(max(0, min(wait, WAIT)))

    def declarations(self, call, run, wait):
        """What the run's job's plugins and agent declare, once it has loaded them ({credentials,
        providers}); None until then (`wait` s at most); failed with why where one could not be loaded."""
        found = self._open(run, "declarations")
        if not self._waited(found, self.loaded.get(run), wait):
            return None
        said = found.state.get("declared") or {}
        if said.get("error"):
            raise Error("failed", said["error"])
        return said

    def go(self, call, run):
        """The run's process: the job's hooks may run now (SBX-01)."""
        found = self._open(run, "go")
        with found.lock:
            found.state["go"] = True
            self.save(found)
        self.going[run].set()
        return None

    def _open(self, run, op):
        found = self.runs.get(run)
        if found is None:
            raise Error("not_found", f"{op}: run {run} is not open on the sandbox service")
        return found

    def _waited(self, found, event, wait) -> bool:
        """Whether `event` (of the run `found`) is set within `wait` s; failed where its job ended first."""
        deadline = time.monotonic() + max(0, min(wait, WAIT))
        while event is not None and not event.wait(min(1.0, max(0.0, deadline - time.monotonic()))):
            if time.monotonic() >= deadline:
                break
            if found.state.get("job") and not self.job_alive(found):
                raise Error("failed", "the run's job ended before its host stages were done")
        return event is not None and event.is_set()

    def done_staging(self, call, error=None):
        """The job's host stages done (SBX-03), or stopped (`error`, what the run's process says)."""
        run, spec = self._run(call, "staged")
        with run.lock:
            run.state.update(staged=True, error=error)
            self._keep(run, spec)
        self.staged[run.id].set()
        return None

    def exit_wait(self, call, wait):
        """Whether the job is to run its on_exit hooks now (the run closed), after `wait` s at most."""
        if call.run is None:
            raise Error("refused", f"{call.caller.identity} may not call exit_wait: it is no run's")
        return call.run.closed.wait(max(0, min(wait, WAIT)))

    def stage(self, call, run, wait):
        """The run's spec, once its job's host stages are done; None until then (`wait` s at most);
        failed with why where a hook stopped the run, or the job ended first."""
        found = self._open(run, "stage")
        if not self._waited(found, self.staged.get(run), wait):
            return None
        if found.state.get("error"):
            raise Error("failed", found.state["error"])
        spec = self.specs[run]
        return {"entries": list(spec.entries), "build": list(spec.build)}

    def _keep(self, run, spec) -> None:
        run.state["spec"] = spec.dump()
        self.save(run)

    # --- the helpers of a run's hooks (SBX-08) ----------------------------------------------------------

    def _helper(self, fn):
        """An op of a run's plugin or agent: `fn(helpers, **args)` on the run's spec, as the caller."""
        def op(call, **args):
            run, spec = self._run(call, call.op)
            with run.lock:
                try:
                    result = fn(Helpers(spec, who(call), run.args["env"]), **args)
                except Die as e:  # a stage helper's refusal (spec.Refused), said as it is
                    raise Error("bad_request", str(e)) from None
                self._keep(run, spec)
            return result
        return op

    @staticmethod
    def pass_env(helpers, values):
        for name, value in values.items():
            if value:
                helpers.pass_value(name, value)

    def pass_socket(self, call, name, container_dir):
        """SBX-06: a listening socket `name` (0600) in a directory of the run's own, mounted read-only
        at `container_dir`, handed beside the answer; gone with the run's directory when it closes."""
        run, spec = self._run(call, "pass_socket")
        helpers = Helpers(spec, who(call), run.args["env"])
        try:
            if not SOCKET_NAME.fullmatch(name) or not container_dir.startswith("/") or ":" in container_dir:
                raise Die(f"{helpers.who}: pass_socket takes a socket's name and an absolute path without ':' "
                          f"(got '{name}', '{container_dir}').")
            with run.lock:
                sockets = run.dir / SOCKETS
                sockets.mkdir(mode=0o700, exist_ok=True)
                folder = sockets / str(len(list(sockets.iterdir())))
                folder.mkdir(mode=0o700)
                server = socket.socket(socket.AF_UNIX)
                try:
                    fd = os.open(folder, os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW)
                    try:
                        old = os.umask(0o177)
                        try:
                            server.bind(f"/proc/self/fd/{fd}/{name}")
                        finally:
                            os.umask(old)
                        os.chmod(f"/proc/self/fd/{fd}/{name}", 0o600)
                    finally:
                        os.close(fd)
                    server.listen(64)
                    helpers.pass_mount(str(folder), container_dir, "ro")
                    self._keep(run, spec)
                except BaseException:
                    server.close()
                    raise
        except Die as e:
            raise Error("bad_request", str(e)) from None
        return wire.Handed({"dir": str(folder)}, [server.detach()])  # the server half closes its own once handed

    def pass_data_dir(self, call, container_dir, read_only=False):
        """SBX-09: the run's project's data directory made where it is missing (with its missing
        parents, 0700), an existing one left as it is, and mounted at `container_dir` (read-only
        where `read_only`), read-only in every sibling. A bad project name (DM-04), or a symbolic link
        on the way under the data home: refused, nothing made or mounted."""
        run, spec = self._run(call, "pass_data_dir")
        if not container_dir.startswith("/") or ":" in container_dir:
            raise Error("bad_request", f"{who(call)}: '{container_dir}' is not an absolute path without ':'.")
        env = {"HOME": str(self.home), **(run.args.get("env") or {})}
        name = project_name(env)
        if bad_project_name(name):
            raise Error("refused", f"{who(call)}: cannot name a data directory after the project '{name}' (DM-04)")
        with run.lock:
            path = make_data_dir(data_home(env), name)
            spec.add_data_dir(path, container_dir, bool(read_only))
            self._keep(run, spec)
        return {"dir": path}

    def plugin_siblings(self, call):
        run, spec = self._run(call, "plugin_siblings")
        with run.lock:
            return [p["name"] for p in run.args.get("plugins") or []
                    if isinstance(p, dict) and p.get("sibling") and spec.staged(p.get("name"))]

    def plugin_spec(self, call, names):
        run, spec = self._run(call, "plugin_spec")
        with run.lock:
            for name in names:
                if not isinstance(name, str) or not spec.staged(name):
                    raise Error("bad_request", f"{who(call)} wants what '{name}' hands the sandbox, but '{name}' is "
                                               "not enabled or comes after it.")
            return spec.spec_of(*names)

    def workspace_mirror(self, call, path=None):
        """The run's mirror of /workspace on this machine (the first that names one makes it the run's):
        the one the run has, "" while nobody asked for one."""
        run, spec = self._run(call, "workspace_mirror")
        with run.lock:
            if path and not run.state.get("mirror"):
                run.state["mirror"] = path
                self._keep(run, spec)
            return run.state.get("mirror") or ""

    def sandbox_docker(self, call, op, payload=None, entries=None):
        run, spec = self._run(call, "sandbox_docker")
        try:
            return Helpers(spec, who(call), run.args["env"]).sandbox_docker(op, entries if op == "spec" else payload)
        except Die as e:
            raise Error("failed", str(e)) from None


def make_data_dir(home: Path, name: str) -> str:
    """SBX-09: `home`/claude-sandbox/data/`name` (`home` and its missing parents made 0700 where it
    is missing), each of its last three parts made 0700 where missing and entered without following a
    link: its path. One of them a symbolic link: refused, nothing made through it."""
    path = home.joinpath(*DATA, name)
    missing = []
    at = home
    while not os.path.lexists(at):
        missing.append(at)
        at = at.parent
    try:
        for folder in reversed(missing):
            try:
                os.mkdir(folder, 0o700)
            except FileExistsError:
                pass
        fd = os.open(home, os.O_RDONLY | os.O_DIRECTORY)
    except OSError as e:
        raise Error("failed", f"pass_data_dir: cannot make {home}: {e.strerror}") from None
    try:
        for part in (*DATA, name):
            try:
                os.mkdir(part, 0o700, dir_fd=fd)
            except FileExistsError:
                pass
            except OSError as e:
                raise Error("failed", f"pass_data_dir: cannot make {path}: {e.strerror}") from None
            try:
                inner = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            except OSError:
                raise Error("refused", f"pass_data_dir: {path} leads through a symbolic link or no directory "
                                       f"({part}): nothing made or mounted (SBX-09)") from None
            os.close(fd)
            fd = inner
    finally:
        os.close(fd)
    return str(path)


def old_daemon(sock: Path) -> None:
    """A session daemon of before INST-142 (a client started it; its hello names no service) that
    answers at `sock`: asked to leave, and waited for (10 s at most). Its sessions run on."""
    def ask(op):
        conn = socket.socket(socket.AF_UNIX)
        conn.settimeout(5)
        folder = os.open(sock.parent, os.O_PATH | os.O_DIRECTORY)
        try:
            conn.connect(f"/proc/self/fd/{folder}/{sock.name}")
            conn.sendall(wire.encode({"v": 1, "op": op, "args": {}}))
            with conn.makefile("rb") as f:
                return wire.decode(f.readline() or b"null")
        finally:
            os.close(folder)
            conn.close()
    try:
        said = ask("hello")
    except (OSError, ValueError):
        return
    ok = said.get("ok") if isinstance(said, dict) else None
    if not isinstance(ok, dict) or "stamp" not in ok or "service" in ok:
        return
    try:
        ask("shutdown")
    except (OSError, ValueError):
        pass
    for _ in range(100):
        try:
            ask("hello")
        except (OSError, ValueError):
            return
        time.sleep(0.1)


if __name__ == "__main__":
    sys.exit(Sandbox().main())
