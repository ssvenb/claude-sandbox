#!/usr/bin/env python3
"""Layer 3, the sandbox service's daemon (REQUIREMENTS.md › Services › The sandbox service): one per
user, its container's command (service.json), on the service interface (services/interface).
It is the session daemon (SBX-07): every session of this user (sessions.py: each under its holder,
holder.py, in a container of the run's own: contained.py), and every run's host stage (SBX-01..SBX-05).

Its sessions' ops, the driver's alone (SBX-07, SVC-27):

    start(args, env, …)    {"session": summary, "new": whether it is}: a session of the run that run.sh's arguments `args` ask for, started with the
                           environment `env`, or the live one of that run. The stack's executor works the run out (the job `plan`, USR-02): its plan, taken
                           apart (planned.py) for its two containers, and what the session is known by; `refused`, with why, where it cannot be. A session that
                           is no run, a test's, is started by its `argv`
    list, get(id), snapshot(id), prompt(id, …), tell(id, command), side(id, …), stop(id), remove(id)
    log(id)                [{container, log}]: the end of the log of each of the run's own containers, as it is, or as it was before that was removed (SBX-60)
    attach(id, most?, since?)   a stream: the conversation's snapshot, then {"event": e} each
                           ({"event": chat event} of a chat, {"o": base64} of what a terminal prints),
                           {"end": true} once it has ended; a terminal's client sends {"in": base64}
                           (what was typed) and {"size": [rows, cols]} on the same connection
    watch                  a stream: every summary, then {"session": summary} or {"gone": id} each

    hold_session(session, end)   a holder's alone, a stream both ways: what its process prints and how it
                           ended, and what the process is given (SBX-27; holder.py says what goes over it)

A run (open_run: its id on the services, its environment, its enabled plugins `plugins` [{name, sibling}],
its agent `agent`, `executor`, the command of the driver interface's job executor, and `session`, the run's, by which its containers are known; one
that is no session's is given such an id, by hand_plan where it has a plan, else as it is opened): the daemon starts the
run's executor (JOB-02) in a container of its own, and has the run's job for it (SBX-01), one process
for the run, which runs its hooks and calls back, as each plugin and the agent of the run, the
helpers below (SBX-02, SBX-08). What the job prints goes to the connection that holds the run (hold_run:
{"out" | "err": base64}, SBX-20). The files of the run's plan are in the secret of the executor's container (SEC-117). Once the job's host stages are done, the run's process asks for the run's container (`run_container`, SBX-03), which this service
builds the image of, starts, and carries to it and back (sandbox.py); when the run closes (its close_run, once its container is gone, or its process's end: SVC-34) the job
runs its on_exit hooks and ends (SBX-04), killed with what it started by its executor 60 s after (SBX-05);
close_run answers once it has ended and all it printed was told. A run opened again meanwhile has its job
only then (SBX-26).

    pass_env(values), pass_value, pass_feature, pass_build_arg,
    sibling_pass(helper, args), plugin_siblings, plugin_spec(names)
    pass_volume(volume, container_dir, read_only?)   one the caller was handed (PLG-71), else refused
    pass_files(container_dir, files)    the secret `files` ({name: base64}) are put in, mounted there (PLG-70)
    plugin_volume(name)                 the plugin's volume of that name for the run (SBX-37)
    workspace_mirror()                  the run's mirror, a volume, made and mounted at /workspace for the first
                                        that asks (MIR-01, MIR-08), gone once the run is over (MIR-04)
    runtime(op, args?)                  an operation of the runtime port (layer 2) on the user's own
                                        containers and images (SBX-11, SBX-12), those of PORT
    register_container(spec)            a container started and tied to the run's session (SBX-13), with `outbound` on a
                                        network of its own that leads out (NET-04), and, `served`, taking routes or `reached`, on another with the web UI's
                                        container, the credential proxy and the container of that process of the plugin's (NET-03): its name; removed as the run closes (SBX-14), before its job runs its
                                        on_exit hooks, or as the daemon starts again (SBX-15)
    start_process(name, command, files?, serves?)   the program `command` in a container of its own, tied to the run's session (SBX-38): its name. `files`: of the
                                        run's plan, {path in it: base64}; `serves`: the port at which it serves the agent (SBX-39). As the run closes
                                        it is told to end, has 30 s, and a run opened again and the networks wait for it (SBX-26, NET-07)
    pass_data_dir(container_dir, read_only?)   {volume}: the project's data directory, a volume named after the
                                        run's project, made where missing (0700), mounted there and
                                        read-only in every sibling (SBX-09); a bad name refused (DM-04)
    turn(owner?, label?, siblings?), staged(error?), exit_wait(wait)   the run's job's own, as the agent
    page_command(run, plugin, name, arg?)   the driver's: the JSON a plugin's page command prints for the run,
                                        a job of its executor's (SBX-22)
    hand_plan(plan)                     the driver's: {session}: the plan of a run whose process is no session's, for its open_run to name
    page_server(run, plugin)            the driver's: where the plugin's page server for the run is reached ({host, port, secret}),
                                        a job of its executor's, started where none runs (SBX-23, SEC-114)
    host_stages(run, wait)              the driver's: true once they are done; None until then (within
                                        `wait` s), failed with why where a hook stopped it
    run_container(run, tty, size?, start?, known?)   the driver's, a stream both ways: the run's image built and its container started, once
                                        whoever asks how often (SBX-31), as soon as the host stages are done, and what it prints from the bytes
                                        `start` ({out, err}) on, until it has ended (SBX-10); sandbox.py's Carried says what goes over it.
                                        `known`: which projects and project groups there are (INST-136)
    runtime_ready(), remove_container(container)   the driver's, without a run: whether the
                                        runtime answers; a run's container removed
    records(op, args?)                  the driver's: an operation of the storage port on what the driver
                                        interface keeps (DRIVERS): the runs' records and what the agents
                                        last offered (SBX-17, SBX-18), whose content is nothing to this service
    settings(read | save, value? | remove)   the driver's: the settings that the user has entered, read, saved or removed (USR-19), checked by the
                                        stack's executor (settings.py); neither what is asked nor what is answered is looked at here
    entered, changes(names)             the stack's executor's: those settings, and a stream of what of them changes (USR-04, USR-05)
    sweep                               the driver's, a stream: the sweep of the kept runs is its caller's, one
                                        at a time (conflict for another), until its connection ends (SBX-19)
    sweep_now, sweep_requests, sweep_said(id, line? | exit?)   the driver's: a sweep asked of the sweep's container (SBX-55; sweeps.py)
    agent_command(command, env?, login, build?)   an agent's code's without a run, a stream both ways: its sign-in, or its sign-in check, in a container of its own
                                        from the agent's image (SBX-57; signing.py)
    run_plugins(run)                    the driver's: the names of the plugins an open run started with,
                                        None where it is not open; nothing else of its environment

What it keeps of a run (its spec, where its job is) is in the run's record `runs`, taken back with the
run on a restart (SVC-37); the end of its container ends no session, no job and no run (SVC-38).
"""
from __future__ import annotations

import base64
import builtins
import collections
import contextlib
import json
import os
import queue
import re
import socket
import secrets
import sys
import threading
import time
from pathlib import Path

if __name__ == "__main__":  # as its container runs it: the core's packages, from the same checkout
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from common.host import Die, get_logger  # noqa: E402
from orchestration.host.runtime import Overflow, PortError, Runtime, check  # noqa: E402
from orchestration.host.storage import Storage  # noqa: E402
from services.interface import wire  # noqa: E402
from services.interface.server import RUNS, Error, Run, Service, check_args, hung_up  # noqa: E402
from services.sandbox.host import planned, reach, sandbox  # noqa: E402
from services.sandbox.host.built import COLLECTION as OF_IMAGES, Built  # noqa: E402
from services.sandbox.host.contained import AGENT, EXECUTOR, HOLDER, HOME, KIND, PROCESS, RELAY, RUN, SESSION, Contained, container, secret  # noqa: E402
from services.sandbox.host.renewing import Renewing  # noqa: E402
from services.sandbox.host.settings import COLLECTION, Settings  # noqa: E402
from services.sandbox.host.signing import Signing  # noqa: E402
from services.sandbox.host.sweeps import Sweeps  # noqa: E402
from services.interface.server.jobs import STACKS, Failed  # noqa: E402
from services.sandbox.host import sessions as held  # noqa: E402
from services.sandbox.host.own import KEEPS, TIED, Own, run_id_of  # noqa: E402
from services.sandbox.host.spec import FILE, Passing, Spec, bad_project_name, data_volume, project_name, secret_entry, unpacked, volume_entry  # noqa: E402
from services.sandbox.host import contract  # noqa: E402

SERVICE = "sandbox"  # its name (its directory: sessions, SVC-10)
RUNNERS = ("plugin", "agent")  # a run's plugins and its agent: the helpers' callers (SBX-08)
EXIT_HOOKS = 60  # seconds a run's on_exit hooks have before its executor kills its job (SBX-05)
LEFT = 15  # seconds more it has to end what the job left and to say so (JOB-11)
WAIT = 60  # seconds stage and exit_wait wait at most, per call
LIVE = 1.0  # seconds between two looks of a stream at whether its client is still there
LOGS = "page-logs"  # in a run's directory: what each page server prints
WORD = 2.0  # seconds a container's end waits for what its process says of it over its connection
ABANDONED = 60.0  # seconds a plan handed waits for its run to be opened
PLAN = 60.0  # seconds the stack's executor has to work a run out (USR-02)
PAGE_COMMAND = 20  # seconds a page command has (SBX-22)
PAGE_SERVER = 900  # seconds a page server has to listen: its first start may build an image
PAGE_PORTS = range(10000, 32768)  # what a page server is given one of: below those Linux gives a connection of its own accord
KEPT = 1 << 20  # bytes of what a run's job printed that are kept while no connection holds the run (SBX-20)
TOLD = 5.0  # seconds close_run waits for what the job printed last to be told
DRAIN = 2.0  # seconds a daemon that stops waits, at most, for what its streams' clients sent before
OUTPUT = 64 << 20  # bytes a command's two outputs may hold together (SBX-12)
DRIVERS = {"run-records": ("record", 1), "offers": ("record", 1)}  # what it keeps for the driver interface (SBX-17)
# The port's operations a run's plugins and agent may ask for: those on containers and images (SBX-11, SBX-40). Networks, volumes and
# secrets are the service's to make, and to hand by name; a stream has no end a call could wait for.
PORT = ("workload.run", "workload.exec", "workload.list", "workload.inspect", "workload.log", "workload.remove", "image.build", "image.list",
        "runtime.info")
IMAGE_ID = re.compile(r"(?:sha256:)?[0-9a-f]{12,64}")  # what the port takes for an image's ID
AGENTS = "sandbox"  # who a run's agent container is tied by: no plugin's or agent's identity
REACH = ("workload.exec", "workload.inspect", "workload.log", "workload.remove")  # what a plugin or the agent asks of one container (SBX-43)
UNTIE = 3  # seconds a run's exit hooks wait, at most, for its tied containers to go (SBX-14)
RESTARTED = 30.0  # seconds a run's process has to hold its run again once this service is on the runs' networks (SVC-37), and an executor to connect once its container runs (SBX-35)
LEAVING = 30  # seconds a run waits, at most, for the container of one of its run id that has closed to go
UNTIES = 10  # tries to remove a tied container, UNTIE seconds apart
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
        except PortError as e:  # the storage port's: what is kept of a session
            raise Error(e.kind, e.message) from None
        except (ValueError, TypeError, KeyError) as e:
            raise Error("bad_request", str(e) if not isinstance(e, KeyError) else f"missing {e}") from None
    return op


def who(call) -> str:
    """Who a refusal names: "Plugin 'x'" or "Agent 'y'"."""
    return who_of(call.caller)


def who_of(caller) -> str:
    return f"{caller.kind.capitalize()} '{caller.name}'"


class Printed:
    """What a run's job prints, in its order, until the connection that holds the run has it (SBX-20): the newest one's;
    while there is none, its last KEPT bytes."""

    def __init__(self):
        self.changed = threading.Condition()
        self.parts: collections.deque = collections.deque()
        self.size = 0
        self.to = None  # the connection it goes to
        self.telling = False  # a part is on its way there
        self.last = False  # nothing more will come

    def add(self, which: str, data: bytes) -> None:
        with self.changed:
            self.parts.append((which, data))
            self.size += len(data)
            self._trim()
            self.changed.notify_all()

    def _trim(self) -> None:
        while self.to is None and self.size > KEPT:
            which, data = self.parts.popleft()
            keep = data[len(data) - max(0, KEPT - (self.size - len(data))):] if self.size - len(data) < KEPT else b""
            self.size -= len(data) - len(keep)
            if keep:
                self.parts.appendleft((which, keep))

    def end(self) -> None:
        with self.changed:
            self.last = True
            self.changed.notify_all()

    def told(self, within: float) -> None:
        """Until all of it is told, or nobody listens."""
        with self.changed:
            self.changed.wait_for(lambda: self.to is None or not (self.parts or self.telling), within)

    def events(self, going):
        """Each part, for the connection that asks now, while `going()` and until the last."""
        me = object()
        with self.changed:
            self.to = me
            self.changed.notify_all()
        part = None
        try:
            while going():
                with self.changed:
                    part, self.telling = None, False
                    self.changed.notify_all()
                    self.changed.wait_for(lambda: self.parts or self.last or self.to is not me, LIVE / 4)
                    if self.to is not me or (self.last and not self.parts):
                        return
                    if not self.parts:
                        continue
                    part, self.telling = self.parts.popleft(), True
                    self.size -= len(part[1])
                yield {part[0]: base64.b64encode(part[1]).decode()}
                part = None
        finally:
            with self.changed:
                if part is not None:  # it did not go: the next connection's
                    self.parts.appendleft(part)
                    self.size += len(part[1])
                if self.to is me:
                    self.to, self.telling = None, False
                    self._trim()
                self.changed.notify_all()


def nowhere(name: str) -> Error:
    """What a plugin or the agent is told of every container that is not its run's, in the words the port has for one that is not there (SBX-43)."""
    return Error("not_found", f"no such container: {name}")


GONE = "is there no more"


def _ended(c: dict | None) -> str:
    """What has become of one of the runs' own containers, in words."""
    return GONE if c is None else f"ended with exit status {c['exit']}"


def routed(spec: dict) -> bool:
    """Whether a container beside the agent's takes routes: it has the file of a route set mounted (SBX-36)."""
    return any(os.path.normpath(mount["target"]).startswith(f"{wire.ROUTES}/") for mount in spec.get("mounts") or [])


def _listens(line: bytes) -> dict | None:
    """Where a page server says it listens, {"host", "port"}; None for any other line it prints."""
    try:
        said = json.loads(line)
    except ValueError:
        return None
    if isinstance(said, dict) and isinstance(said.get("host"), str) and type(said.get("port")) is int:
        return {"host": said["host"], "port": said["port"]}
    return None


class Sandbox(Service):
    """The sandbox service: the sessions, and each open run's spec and job."""

    def __init__(self):
        super().__init__(SERVICE, run_args={"plugins": ("array", False), "agent": ("string", False), "executor": ("array", False),
                                             "session": ("string", False)},
                         log=get_logger("sandbox service"), has_jobs=True)
        self.sessions: held.Sessions | None = None
        self.taken_back = threading.Event()  # the runs and the sessions of before are (restore): from here on it is known what is wanted
        self.specs: dict[str, Spec] = {}
        self.staged: dict[str, threading.Event] = {}
        self.loaded: dict[str, threading.Event] = {}  # a run's job has loaded its plugins and agent (declared)
        self.going: dict[str, threading.Event] = {}  # the run's process said its hooks may run (go)
        self.ended: dict[str, threading.Event] = {}
        self.stages: dict = {}  # each run's job (SBX-01), once its executor has been started
        self.printed: dict[str, Printed] = {}  # what it prints
        self.pages: dict = {}  # (run, plugin): its page server's job
        self.paging: dict = {}  # (run, plugin): held as its page server is looked for, or started
        self.ending: dict = {}  # a run that closed, until its job has ended: its exit hooks still ask the runtime
        self.streams: dict = {}  # the calls of the streams being served: drained as the daemon stops
        self.typists: dict = {}  # of those whose client typed something: its queue, and an event set once it is over
        self.draining = False  # stop() reads what was sent, and no more
        self.contained = Contained(self)
        self.own = Own(self)
        self.built = Built(self)
        self.renewing = Renewing(self)
        self.signing = Signing(self)
        self.sweeps = Sweeps(self)
        self.settings = Settings(self)
        self.carried: dict[str, sandbox.Carried] = {}  # by run: the latest asking for its container
        self.known: dict = {}  # which projects and project groups there are, as a driver said last (INST-136)
        self.swept: dict[str, threading.Event] = {}  # by run: the mirrors of runs that are over are gone (MIR-11)
        self.claims: dict[str, list] = {}  # by run id: the run of it that is open, and those that still end (_claim)
        self.naming = threading.Lock()  # over which run the name of an agent's container is tied to (INST-147)
        self.sweeping = False  # whether a driver holds the sweep of the kept runs (SBX-19)
        self.plans: dict[str, tuple] = {}  # by the id of a session that is none: what is kept of the plan handed for it, and until when (hand_plan)
        self.starting: set[str] = set()  # the runs whose executor's container is being started
        self.untying = threading.Lock()  # over the record of what is tied to a run that has closed, from which each of its containers goes by itself
        self.told: set[str] = set()  # the sessions of which a plugin's process still ends (SBX-38)
        self.coming: dict[str, float] = {}  # by run: when its executor, whose container was started, is to be connected (SBX-35)
        session = dict(callers=("driver",))
        self.op("start", args=contract.declared("start"), **session)(_session(self.start_session))
        self.op("list", **session)(_session(lambda call: self.sessions.list()))
        self.op("get", args=contract.declared("get"), **session)(_session(lambda call, id: self._summary(self.sessions.get(id))))
        self.op("snapshot", args=contract.declared("snapshot"), **session)(
            _session(lambda call, id: self.sessions.listen_once(self.sessions.get(id))))
        self.op("prompt", args=contract.declared("prompt"), **session)(_session(self.prompt))
        self.op("tell", args=contract.declared("tell"), **session)(_session(self.tell))
        self.op("side", args=contract.declared("side"), **session)(_session(self.side))
        self.op("stop", args=contract.declared("stop"), **session)(_session(self.stop_session))
        self.op("remove", args=contract.declared("remove"), **session)(_session(self.remove))
        self.op("log", args=contract.declared("log"), **session)(_session(self.logs))
        self.op("attach", args=contract.declared("attach"),
                stream=True, **session)(self.attach)
        self.op("watch", stream=True, **session)(self.watch_sessions)
        self.op("hold_session", args=contract.declared("hold_session"), callers=("holder",), stream=True)(self.hold_session)
        # A run's: its hooks' helpers (SBX-08), its job's own, the spec its process asks for.
        helper = dict(callers=RUNNERS)
        self.op("pass_env", args=contract.declared("pass_env"), **helper)(self._helper(self.pass_env))
        self.op("pass_value", args=contract.declared("pass_value"), **helper)(
            self._helper(lambda h, name, value: h.pass_value(name, value)))
        self.op("pass_volume", args=contract.declared("pass_volume"), **helper)(self.pass_volume)
        self.op("pass_files", args=contract.declared("pass_files"), **helper)(self.pass_files)
        self.op("plugin_volume", args=contract.declared("plugin_volume"), callers=("plugin",))(self.plugin_volume)
        self.op("pass_feature", args=contract.declared("pass_feature"), **helper)(self._helper(lambda h, name: h.pass_feature(name)))
        self.op("pass_build_arg", args=contract.declared("pass_build_arg"), **helper)(
            self._helper(lambda h, name, value: h.pass_build_arg(name, value)))
        self.op("pass_data_dir", args=contract.declared("pass_data_dir"), **helper)(
            self.pass_data_dir)
        self.op("sibling_pass", args=contract.declared("sibling_pass"), **helper)(self.sibling_pass)
        self.op("plugin_siblings", **helper)(self.plugin_siblings)
        self.op("plugin_spec", args=contract.declared("plugin_spec"), **helper)(self.plugin_spec)
        self.op("workspace_mirror", **helper)(self.workspace_mirror)
        self.op("runtime", args=contract.declared("runtime"), **helper)(self.runtime)
        self.op("register_container", args=contract.declared("register_container"), **helper)(self.register_container)
        self.op("start_process", args=contract.declared("start_process"), **helper)(self.start_process)
        self.op("turn", args=contract.declared("turn"),
                callers=("agent",))(self.turn)
        self.op("declared", args=contract.declared("declared"),
                callers=("agent",))(self.done_loading)
        self.op("go_wait", args=contract.declared("go_wait"), callers=("agent",))(self.go_wait)
        self.op("staged", args=contract.declared("staged"), callers=("agent",))(self.done_staging)
        self.op("exit_wait", args=contract.declared("exit_wait"), callers=("agent",))(self.exit_wait)
        self.op("declarations", args=contract.declared("declarations"), callers=("driver",))(self.declarations)
        self.op("go", args=contract.declared("go"), callers=("driver",))(self.go)
        self.op("hand_plan", args=contract.declared("hand_plan"), callers=("driver",))(self.hand_plan)
        self.op("page_command", args=contract.declared("page_command"),
                callers=("driver",))(self.page_command)
        self.op("page_server", args=contract.declared("page_server"), callers=("driver",))(self.page_server)
        self.op("host_stages", args=contract.declared("host_stages"), callers=("driver",))(self.host_stages)
        self.op("run_container", args=contract.declared("run_container"), callers=("driver",), stream=True)(self.run_container)
        self.op("runtime_ready", callers=("driver",))(self.runtime_ready)
        self.op("remove_container", args=contract.declared("remove_container"), callers=("driver",))(self.remove_container)
        self.op("records", args=contract.declared("records"), callers=("driver",))(self.records)
        self.op("settings", args=contract.declared("settings"), callers=("driver",))(lambda call, **asked: self.settings.ask(asked))
        self.op("sweep", callers=("driver",), stream=True)(self.sweep)
        self.op("sweep_now", callers=("driver",), stream=True)(self.sweeps.now)
        self.op("sweep_requests", callers=("driver",), stream=True)(self.sweeps.requests)
        self.op("sweep_said", args=contract.declared("sweep_said"), callers=("driver",))(self.sweeps.said)
        self.op("agent_command", args=contract.declared("agent_command"), callers=("poll",),
                stream=True)(self.agent_command)
        self.op("run_plugins", args=contract.declared("run_plugins"), callers=("driver",))(self.run_plugins)

    # --- the daemon ---------------------------------------------------------------------------------

    def namespace(self, env):
        """Its open runs, its sessions and what outlives them (sessions.py), the driver interface's records, and `tied`, by run: the
        containers tied to its session, {name: {"by": who registered it, "id": its own}} (_start), and of a plugin's process (start_process) `session`, `secret`, `keys`: those of its
        secret's values that are put anew (USR-13), and `serves`: the name by which the agent reaches it."""
        return Storage("sandbox", {**RUNS, **held.KEEPS, **held.OF_CONTAINERS, **held.OF_RUNS, **DRIVERS, **COLLECTION, **OF_IMAGES, "tied": ("record", 1)}, env)

    def working(self, run_id):
        return [LOGS]

    def _ending_again(self, run, state: dict) -> threading.Event:
        """A run that had closed as the daemon before this one went, its job not ended yet, or something of it still to
        remove: still closing (SBX-04). `state`: what its record kept of it (KEEPS)."""
        closing = Run(run.id, run.args, run.dir, dict(state))
        closing.closed.set()
        closing.untied, closing.gone, closing.finished = threading.Event(), threading.Event(), threading.Event()
        with self.lock:
            self.claims.setdefault(self._plain(closing), []).append(closing)
        job = state.get("job")
        closing.stage = self.jobs.expect(job, "stage", run, lambda which, data: None) if job else None
        self._end(closing, closing.stage, Printed())
        return closing.finished

    def restore(self) -> None:
        """The runs taken back (SVC-37), those whose job was still ending as closing ones (SBX-04); and the tied
        containers of one that closed as the daemon before this one went, before it had removed them (SBX-15). Nothing is taken as ended for want of a
        connection before `found` (NET-06)."""
        tied = {found["key"][0] for found in self.kept("record.list", collection="tied")}
        runs = set()  # those of which there is a record: they see to their own
        for found in self.kept("record.list", collection="runs"):
            saved = found.get("value")
            if isinstance(saved, dict) and saved.get("closing"):
                run_id = found["key"][0]
                try:
                    runs.add(run_id)
                    self._ending_again(Run(run_id, saved["args"], self.run_dir(run_id)), {k: saved["state"].get(k) for k in KEEPS})
                except (KeyError, TypeError) as e:
                    self.log.warning(f"run {run_id}: its record is not one of a closing run ({e}): it is closed")
                    runs.discard(run_id)
                    super()._leave(run_id)
            else:
                runs.add(found["key"][0])
        super().restore()
        for run in self.runs.values():
            run.lapse = float("inf")
        self.sessions = held.Sessions(self.dir, self.store, self.home, self._launching, self._never_connected, self._over, self._mirrored)
        self.sessions.restore()
        self.taken_back.set()
        for run_id in sorted(tied - runs):
            self._untie(run_id, threading.Event(), threading.Event())
        threading.Thread(target=self.contained.follow, daemon=True, name="containers").start()
        threading.Thread(target=self.signing.sweep, daemon=True, name="sign-ins left").start()

    def look(self) -> None:
        super().look()
        self.sessions.look()
        now = time.monotonic()
        for run_id in [r for r, until in list(self.coming.items()) if now >= until]:
            if self.coming.pop(run_id, None) is not None:
                threading.Thread(target=self._no_executor, args=(run_id, "started, and did not connect"), daemon=True).start()
        for sid in [s for s, (_, until) in list(self.plans.items()) if now >= until]:
            self._over(sid)

    # --- the runs' own containers (SBX-32..SBX-35, SBX-49; contained.py) ---------------------------------------------

    def _launching(self, s, argv: list, size) -> None:
        threading.Thread(target=self._launch, args=(s, argv, size), daemon=True, name=f"start {s.id}").start()

    def _launch(self, s, argv: list, size) -> None:
        """The session's holder started in the run's container; not where the session was deleted meanwhile."""
        with self.turn_of(f"session {s.id}"):
            if s.forgotten or s.exit is not None:
                return
            try:
                self.contained.start(RUN, s.id, held.run_of(s.key, s.run_id),
                                     [sys.executable, str(HOLDER), s.id, *(["--pty", f"{size[0]}x{size[1]}"] if size else []), "--", *argv])
                s.launched()
            except Error as e:
                s.failed(f"the run's container {container(RUN, s.id)} does not start: {e.message}")

    def _never_connected(self, s) -> None:
        name = container(RUN, s.id)
        threading.Thread(target=lambda: s.failed(f"the run's container {name} started, and its holder did not connect{self.contained.said(name)}"), daemon=True).start()

    def _no_executor(self, run_id: str, what: str) -> None:
        """SBX-35, SBX-34: the run's executor never was there, or is gone: the run's job has ended. The run's process says why, where it waits for it."""
        run = self.runs.get(run_id) or self.leaving.get(run_id) or self.ending.get(run_id)
        job = getattr(run, "stage", None)
        name = container(EXECUTOR, run.state.get("session") or "") if run is not None else ""
        if job is not None and not job.done and not (what == GONE and self._is_there(name)):
            self.jobs.ended(job, f"the container of the run's job executor, {name}, {what}{self.contained.said(name)}")

    def _is_there(self, name: str) -> bool:
        try:
            return self._ask("workload.inspect", {"name": name})["state"] == "running"
        except Error as e:
            return e.kind != "not_found"

    def going_on(self) -> set[str]:
        """The runs that are open or still ending."""
        with self.lock:
            return {run_id for of in (self.runs, self.leaving, self.ending) for run_id in of}

    def wanted(self, sid: str) -> bool:
        """Whether something of the session still goes on: it, its run, open or ending, or a plugin's process of it that still ends (NET-07)."""
        with self.lock:
            if sid in self.told or any(run.state.get("session") == sid for of in (self.runs, self.leaving, self.ending) for run in of.values()) or \
                    sid in self.plans and time.monotonic() < self.plans[sid][1]:
                return True
        s = self.sessions.sessions.get(sid)
        return s is not None and s.exit is None

    def _over(self, sid: str) -> None:
        threading.Thread(target=self._tidy, args=(sid,), daemon=True, name=f"tidy {sid}").start()

    def _tidy(self, sid: str) -> None:
        """SBX-33, NET-07: nothing left of a session of which nothing goes on; tried again where the runtime does not answer."""
        self.taken_back.wait()  # a run of before may end while the service still starts
        for _ in range(UNTIES):
            with self.turn_of(f"session {sid}"):
                if self.wanted(sid):
                    return
                try:
                    self.contained.clear(sid)
                    self.plans.pop(sid, None)
                    return
                except Error as e:
                    why = e.message
            if self.stopping.wait(UNTIE):
                return
        self.log.warning(f"session {sid}: not all of its containers, networks and secrets could be removed in {UNTIES} attempts: {why}; it is tried again when "
                         "the service starts")

    def found(self, containers: list, first: bool) -> None:
        """The containers of this HOME's that there are, as the runtime answers (again); `first` since the service started: from here on a session, a run
        and a job have the time to connect that SBX-28, SVC-37 and JOB-12 give them, but for those whose container says that they are over."""
        there = {c["name"]: c for c in containers}
        for s in self.sessions.live():
            c = there.get(container(RUN, s.id))
            if c is None and first and s.taken_back:
                self._never_started(s)
            elif c is None and s.until != held.NEVER or c is not None and c["state"] == "ended":
                self._run_ended(s, c)
        with self.lock:
            runs = [*self.runs.values(), *self.leaving.values(), *self.ending.values()]
        for run in runs:
            job, c = getattr(run, "stage", None), there.get(container(EXECUTOR, run.state.get("session") or ""))
            if job is not None and not job.done and run.id not in self.starting and (c is None or c["state"] == "ended"):
                threading.Thread(target=self._no_executor, args=(run.id, _ended(c)), daemon=True).start()
        if first:
            self.sessions.awaited()
            self.jobs.awaited()
            with self.lock:
                for run in self.runs.values():
                    if not run.holders and run.lapse == float("inf") and run.id not in self.starting:
                        run.lapse = time.monotonic() + RESTARTED
            with self.sessions.lock:
                over = [s for s in self.sessions.sessions.values() if s.exit is not None]
            threading.Thread(target=lambda: [self._agents_gone(s) for s in over], daemon=True, name="left").start()  # SBX-33: a service that was killed left it
            for sid in {*(s.id for s in over), *(c["labels"][SESSION] for c in containers if c["labels"].get(KIND) in (RUN, EXECUTOR) and SESSION in c["labels"])}:
                self._over(sid)
            threading.Thread(target=self._sweep_networks, daemon=True, name="networks").start()

    def _sweep_networks(self) -> None:
        """NET-07: the networks of sessions that nothing goes on of."""
        try:
            for n in self._ask("network.list", {"labels": {HOME: self.contained.home()}}):
                sid = n["labels"].get(SESSION, "")
                with self.turn_of(f"session {sid}"):
                    if not self.wanted(sid):
                        self._ask("network.remove", {"name": n["name"]})
        except Error as e:
            self.log.warning(f"not all networks of runs that are over could be removed: {e.message}; they are looked for again when the service starts")

    def container_ended(self, c: dict) -> None:
        """SBX-34: one of the runs' own containers has ended."""
        sid = c["labels"].get(SESSION, "")
        if c["labels"][KIND] == RUN:
            s = self.sessions.sessions.get(sid)
            if s is not None and s.exit is None:
                self._run_ended(s, c)
            return
        with self.lock:
            run = next((r for of in (self.runs, self.leaving, self.ending) for r in of.values() if r.state.get("session") == sid), None)

        def tell():
            if not self.jobs.ended_within(run.stage, WORD):  # its executor says how its job ended, and leaves
                self.coming.pop(run.id, None)
                self._no_executor(run.id, _ended(c))
        if run is not None and getattr(run, "stage", None) is not None:
            threading.Thread(target=tell, daemon=True).start()

    def _run_ended(self, s, c: dict | None) -> None:
        """The container of a session that still counts as running has ended, or was not among those there are (`c` None)."""
        name = container(RUN, s.id)

        def tell():
            if c is None and self._is_there(name):  # started since
                return
            until = time.monotonic() + WORD
            while s.exit is None and time.monotonic() < until:  # its holder says how its process ended, and leaves
                time.sleep(0.05)
            if s.exit is None:
                why = f"the run's container {name} {_ended(c)}"
                if s.held:
                    s.gone(c and c["exit"], why)
                else:
                    s.failed(why + self.contained.said(name), (c and c["exit"]) or 1)
        threading.Thread(target=tell, daemon=True).start()

    def _never_started(self, s) -> None:
        """SBX-49: a session that is kept as running and has no container of its own: this service's own end cut its start short, say. It is over at once,
        stopped, and its run with it, whose job has ended; what was made for the run goes."""
        run_id = held.run_of(s.key, s.run_id)
        with self.lock:
            run = self.runs.get(run_id) or self.leaving.get(run_id) or self.ending.get(run_id)
        s.stopped("the session's start was cut short: it is ended, and can be resumed")

        def end():
            if run is not None:
                if getattr(run, "stage", None) is not None:
                    self.jobs.ended(run.stage, "its session's start was cut short")
                self.close(run)
                run.finished.wait(UNTIE * UNTIES)
            self._agents_gone(s)
        threading.Thread(target=end, daemon=True, name=f"never started {s.id}").start()

    def _agents_gone(self, s) -> None:
        """The agent's container that the run of a session that is over has left, removed, unless a run of that id is open or ends."""
        with self.naming:  # none starts a container of that name meanwhile
            with self.lock:
                others = [*self.runs.values(), *self.leaving.values(), *self.ending.values()]
            if not s.run_id or any(self._plain(o) == s.run_id for o in others):
                return
            name = sandbox.container_name(s.run_id)
            try:
                self._ask("workload.remove", {"name": name})
            except Error as e:
                self.log.warning(f"session {s.id}: its run's {name} could not be removed: {e.message}; it goes as another run opens")

    def hand_plan(self, call, plan):
        """The plan of a run whose process no session has (runs.command() without one): its files put where the run's executor finds them. The run is to be
        opened within ABANDONED s."""
        try:
            _, jobs, kept = planned.apart(plan)
        except ValueError as e:
            raise Error("bad_request", f"hand_plan: {e}") from None
        sid = secrets.token_hex(4)
        self.plans[sid] = (kept, time.monotonic() + ABANDONED)
        self.contained.hand(EXECUTOR, sid, jobs)
        return {"session": sid}

    def serve(self) -> None:
        """Until stop(); then what each holder was to be told handed on, and what is known of the sessions saved, before the process ends (main())."""
        super().serve()
        if self.sessions is not None:
            self.sessions.hand_over(DRAIN)
            self.sessions.save()

    def stop(self, why: str = "asked to"):
        """No more requests; the sessions run on, what is known of them saved for the next daemon. What
        a stream's client already sent is read and handed on first (keys typed as it goes, #316), and
        nothing more: attach() says how much it took, for the client to send the rest to the next daemon (terminal.py)."""
        self.draining = True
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
        with self.lock:
            typists = list(self.typists.values())
            carried = list(self.carried.values())
        for one in carried:  # a build ends with the daemon that has it, its container goes on
            one.end()
        for one in carried:
            one.finished.wait(max(0.0, deadline - time.monotonic()))
        for q, _ in typists:
            q.put(b"")  # wakes it
        deadline = max(deadline, time.monotonic() + 0.5)  # for all of them: a daemon has 10 s to stop (Docker's)
        for _, over in typists:
            over.wait(max(0.0, deadline - time.monotonic()))
        super().stop(why)
        if self.sessions is not None:
            self.sessions.save()

    # --- the sessions (SBX-07) ------------------------------------------------------------------------

    def _mirrored(self, sid: str) -> str | None:
        """The mirror (a volume) of the open run that is the session `sid`'s, for its summary: a driver sees none of the mirrors itself."""
        return next((r.state.get("mirror") for r in list(self.runs.values()) if r.state.get("session") == sid), None)

    def _summary(self, s):
        with self.sessions.lock:
            return s.summary()

    def work_out(self, run_id: str, **asked) -> dict:
        """USR-02, USR-04: what the stack's executor makes of the run that a driver asked for (plan_job.py says what goes into it and what comes back), from that and the
        run's record; `refused` with what stands in its way."""
        found = self.kept("record.get", collection="run-records", key=[run_id]) if run_id else None
        if found is not None and not isinstance(found["value"], dict):  # SVC-69
            raise Error("failed", f"the record of run {run_id} holds no JSON object")
        try:
            return self.jobs.run("plan", [], timeout=PLAN, input=json.dumps({**asked, "record": found and found["value"]}))
        except Failed as e:
            raise Error("refused", e.message) from None

    def start_session(self, call, args=None, env=None, directory="", argv=None, run_id="", effort=None, info=None, prompt=None, title="", size=None, **session):
        """The session kept, and then its container started, which the driver does not wait for: what comes of it the session says. What the containers of its
        run are handed (SEC-116, SEC-117) is put in their secrets before that, once the session is kept, so that whatever becomes of this daemon they go with it."""
        mine, jobs, kept = {}, {}, None
        if args is not None:
            session = self.work_out(run_id, args=args, env=env or {}, directory=directory, effort=effort or "")
            if hung_up(call.conn):  # whoever would be told of the session (run.sh, ended by its user) has gone
                raise Error("failed", "start: its caller is gone")
            mine, jobs, kept = planned.apart(session.pop("plan"))
            argv, effort = session.pop("argv"), session.pop("effort")

        def hand(sid: str) -> None:
            self.contained.hand(RUN, sid, {"driver": self.sign("driver").encode(), "holder": self.sign(f"holder@{sid}").encode(), **mine})
            self.contained.hand(EXECUTOR, sid, jobs)
        s, new = self.sessions.start(argv=argv, run_id=run_id, info=info, hand=hand, prompt=prompt, title=title, size=size, effort=effort, plan=kept, **session)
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

    def logs(self, call, id):
        """SBX-60, in the order the containers were started. Those that are there first: one that goes meanwhile is among what is kept by then."""
        self.sessions.get(id)
        found = {c["id"]: c for c in self.contained.logs(id)}
        found = {**{c["id"]: c for c in self.sessions.logs(id)}, **found}
        return [{"container": c["container"], "log": c["log"].decode(errors="replace")} for c in sorted(found.values(), key=lambda c: c["started"])]

    def attach(self, call, id, most=held.TAIL, since=None):
        """A session's conversation and what follows (a stream); a terminal's takes what is typed, and as this daemon
        stops its last event is {"taken": how many of its client's lines were}: a line sent after that went nowhere."""
        try:
            s = self.sessions.get(id)
        except held.NotFound as e:
            raise Error("not_found", str(e) or "no such session") from None
        first, q = self.sessions.listen(s, None if most is not None and most < 0 else most, since)

        taken, over = 0, threading.Event()

        def said(message):  # of a terminal session: what was typed, and the size of the terminal it is shown in
            nonlocal taken
            with self.lock:
                self.typists[builtins.id(call)] = (q, over)
            taken += 1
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
            try:
                if self.draining and taken and call.closed.is_set():  # nothing more is read of it
                    self._send(call.conn, {"event": {"taken": taken}})
            except OSError:
                pass  # its client is gone
            finally:
                over.set()
                with self.lock:
                    self.streams.pop(builtins.id(call), None)
                    self.typists.pop(builtins.id(call), None)
                self.sessions.unlisten(s, q)

    def hold_session(self, call, session, end):
        """A session's holder connected (SBX-27): told from which byte on its output is wanted, then what its process is
        given; refused where the session is not kept, or has ended (SBX-29)."""
        try:
            s = self.sessions.get(session)
            with self.sessions.lock:
                q, start = s.held_by()
        except (held.NotFound, held.Conflict) as e:
            raise Error("refused", f"{call.caller.identity} may not call hold_session: {e}") from None
        except PortError as e:
            raise Error(e.kind, f"hold_session: {e.message}") from None
        call.said = lambda message: s.heard(q, message)
        try:
            yield {"from": start}
            while not call.closed.is_set():
                try:
                    message = q.get(timeout=LIVE)
                except queue.Empty:
                    if self.sessions.handed_over:  # it connected since
                        return
                    continue
                if message is None:
                    return
                if isinstance(message, threading.Event):  # the daemon stops, and all that came before has gone (hand_over)
                    message.set()
                    return
                if isinstance(message, PortError):  # what the holder said last could not be kept
                    raise Error(message.kind, message.message)
                yield message
        finally:
            s.let_go(q)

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

    def opened(self, run, restored: bool):
        self.printed[run.id] = Printed()
        run.untied = threading.Event()  # set once it closed and the containers tied to it are gone (SBX-14); first: closing() needs it
        run.gone = threading.Event()  # and once its plugins' processes are, which have longer (SBX-38)
        run.finished = threading.Event()  # and once nothing of it is still to end
        others = self._claim(run)
        if restored:
            self.specs[run.id] = Spec.load(run.state["spec"]) if run.state.get("spec") else Spec()
        else:
            executor = run.args.get("executor")
            if executor is not None and not (executor and all(isinstance(w, str) for w in executor)):
                raise Error("bad_request", "open_run: executor is a command, a list of strings")
            name = sandbox.container_name(self._plain(run))
            if not others and self._others(run, name) and self._runs(name):  # one that no run here is known to end
                raise sandbox.taken(name)
            self.specs[run.id] = Spec()
            sid, kept = self._session_of(run)
            run.state.update(spec=self.specs[run.id].dump(), staged=False, error=None, job=None, pages={}, mirror=None, declared=None,
                             go=None, volumes={}, files=[], container=None, session=sid)
            if kept and kept["follow"]:  # what of its plan is put anew (USR-13)
                run.state["follow"] = kept["follow"]
            (run.dir / LOGS).mkdir(mode=0o700, exist_ok=True)
        self.staged[run.id] = threading.Event()
        self.loaded[run.id] = threading.Event()
        self.going[run.id] = threading.Event()
        self.swept[run.id] = threading.Event()
        if restored:
            self.swept[run.id].set()
        else:
            threading.Thread(target=self._sweep_mirrors, args=(run, self.swept[run.id]), daemon=True, name=f"mirrors {run.id}").start()
        self.renewing.follow(run)
        for flag, events in (("staged", self.staged), ("declared", self.loaded), ("go", self.going)):
            if run.state.get(flag):
                events[run.id].set()
        if restored:
            if run.state.get("job"):
                self.stages[run.id] = run.stage = self.jobs.expect(run.state["job"], "stage", run, self.printed[run.id].add)
            for plugin, page in (run.state.get("pages") or {}).items():
                self.pages[(run.id, plugin)] = self.jobs.expect(page["job"], "page-server", run, self._page_said(run, plugin, page))
        ending = self.ending.get(run.id)  # looked up once: the thread that ends it may take it out at any moment
        before = ending.finished if ending is not None else None
        if restored and before is None and run.state.get("before"):  # its earlier job was still ending as the daemon went
            before = self._ending_again(run, run.state["before"])
        if run.args.get("executor") and not run.state.get("job"):
            if not restored and before is not None:
                run.state["before"] = {k: ending.state.get(k) for k in KEEPS}
            waits = [*([before] if before is not None else []), *(o.finished for o in others if o.id != run.id)]
            if not waits:
                self._start_job(run)
            else:  # SBX-26, INST-147
                threading.Thread(target=self._start_after, args=(run, waits), daemon=True, name=f"start {run.id}").start()

    def _session_of(self, run) -> tuple[str, dict | None]:
        """The session whose the run's containers, networks and secrets are, and what is kept of its plan."""
        sid = run.args.pop("session", None)
        if sid is None:
            return secrets.token_hex(4), None
        if sid in self.plans:
            return sid, self.plans.pop(sid)[0]
        s = self.sessions.sessions.get(sid)
        if s is None or s.exit is not None:
            raise Error("refused", f"open_run: the sandbox service has no session {sid} that runs")
        return sid, s.plan

    def said(self, run, printed):
        """Tells the run's user, on the output its process relays (SBX-20), a line at a time."""
        def tells(which: str, line: str) -> None:
            printed.add(which, (line + "\n").encode())
        return tells

    def _sweep_mirrors(self, run, swept: threading.Event) -> None:
        """MIR-11: the mirrors of runs that have no running session, and are not open here either, removed; the run's hooks wait
        for it (go_wait)."""
        def over(run_id: str) -> bool:
            with self.lock:
                of = [*self.runs.values(), *self.leaving.values(), *self.ending.values()]
            here = {(o.args.get("env") or {}).get("RUN_ID") or o.id.split("-", 1)[0] for o in of}
            return run_id not in here and run_id not in {s["run_id"] for s in self.sessions.list() if s.get("exit") is None}
        try:
            self.own.sweep(run, over, self.said(run, self.printed[run.id]))
        except (Error, PortError, KeyError) as e:
            self.log.warning(f"run {run.id}: the mirrors of runs that are over could not be looked for: {e}; they are at the next run's start")
        finally:
            swept.set()

    def _start_after(self, run, before: list[threading.Event]) -> None:
        for one in before:
            one.wait()
        try:
            with run.lock:
                if not run.closed.is_set():
                    run.state.pop("before", None)
                    self._start_job(run)
                    self.save(run)
        except Error as e:
            self.log.error(f"run {run.id}: {e}")
            with run.lock:
                run.state.update(declared={"error": e.message}, staged=True, error=e.message)
            for event in (self.loaded, self.staged):
                if run.id in event:
                    event[run.id].set()

    def _start_job(self, run) -> None:
        """The run's executor started (JOB-02) in a container of its own, handed its token (SEC-116); and the run's job for it, with the tokens of the
        run's agent and of each of its plugins (SVC-45)."""
        sid = run.state["session"]
        callers = [f"agent:{run.args.get('agent') or 'agent'}@{run.id}", *(f"plugin:{name}@{run.id}" for name in self.plugins_of(run))]
        self.starting.add(run.id)
        job = self.stages[run.id] = run.stage = self.jobs.begin("stage", [run.id], callers=callers, run=run, kept=True, sink=self.printed[run.id].add,
                                                                connect=float("inf"))
        run.state["job"] = job.id
        try:
            self.contained.hand(EXECUTOR, sid, {"token": self.sign(f"executor@{run.id}").encode()})
            self.contained.start(EXECUTOR, sid, run.id, run.args["executor"], outbound=True)
        except Error as e:
            why = f"the container of the run's job executor, {container(EXECUTOR, sid)}, does not start: {e.message}"
            self.jobs.ended(job, why)
            raise Error("failed", why) from None
        finally:
            self.starting.discard(run.id)
        if f"{STACKS}@{run.id}" not in self.jobs.executors and not job.done:
            self.coming[run.id] = time.monotonic() + RESTARTED

    @staticmethod
    def plugins_of(run) -> list[str]:
        return [p["name"] for p in run.args.get("plugins") or [] if isinstance(p, dict) and isinstance(p.get("name"), str)]

    def holding(self, call, run):
        """SBX-20: what the run's job prints, until it has ended and all of it is told."""
        printed = self.printed.get(run.id)
        if printed is not None:
            yield from printed.events(lambda: not self.stopping.is_set() and not call.closed.is_set())

    def _leave(self, run_id: str) -> None:
        """What is kept of an open run gone, or, while its job has its exit hooks to run or something of it is still to be
        removed, marked as closing (SBX-04)."""
        ending = self.ending.get(run_id)
        if ending is None or not any(ending.state.get(k) for k in KEEPS):
            super()._leave(run_id)
        elif run_id not in self.runs:
            self._keep_closing(ending)

    def closes(self, run) -> None:
        """Marked so before anybody finds the run closed: a daemon that goes from here on takes it back as a closing one."""
        if any(run.state.get(k) for k in KEEPS):
            self._keep_closing(run)

    def _keep_closing(self, run) -> None:
        self.kept("record.put", collection="runs", key=[run.id],
                  value={"run": run.id, "args": run.args, "state": {k: run.state.get(k) for k in KEEPS}, "closing": True})

    def end_jobs(self, run) -> None:
        """closing()'s: the run's job is still to run its exit hooks."""

    def hang_up(self, run) -> None:
        """_end()'s, for the same reason: they ask this service, and so may a plugin's process until it is gone."""

    def closing(self, run) -> None:
        """SBX-04: the run's job told (exit_wait answers, run.closed set), its executor told to kill it 60 s after (SBX-05);
        its page servers and commands ended at once (SBX-24)."""
        for of in (self.specs, self.staged, self.loaded, self.going, self.swept):
            of.pop(run.id, None)
        with self.lock:
            carried = self.carried.pop(run.id, None)
        if carried is not None:
            carried.end()
        job, printed = self.stages.pop(run.id, None), self.printed.pop(run.id)
        for key in [k for k in self.pages if k[0] == run.id]:
            del self.pages[key]
        self.coming.pop(run.id, None)
        if job is None and run.id in self.ending:  # it waited for the job before it, which is still ending (SBX-26)
            printed.end()
            self._untie(run.id, run.untied, run.gone, processes=False)  # it started none: those there are the ending one's
            self._finished(run)
            self._over(run.state["session"])
            return
        self.jobs.close(run, but=job)
        self._end(run, job, printed)

    def _end(self, run, job, printed) -> None:
        self.ending[run.id] = run
        self.ended[run.id] = ended = threading.Event()
        self._untie(run.id, run.untied, run.gone)  # SBX-14

        def end():
            run.untied.wait(UNTIE)
            if job is not None:
                self.jobs.end(job)
                if not self.jobs.ended_within(job, EXIT_HOOKS + LEFT):
                    self.log.warning(f"run {run.id}: its executor does not say that its job has ended; it is taken as ended")
                self.jobs.close(run)
            try:  # before the run is taken as ended: one opened again has these anew (SBX-26)
                self.own.clear(run, self.said(run, printed))
            except Exception as e:  # noqa: BLE001 - logged, and the run ended all the same
                self.log.warning(f"run {run.id}: not all of its mirror and files could be removed: {e}")
            printed.end()
            with self.lock:
                if self.ended.get(run.id) is ended:
                    del self.ended[run.id]
            ended.set()  # nobody who closes the run waits for a process that hangs: a run opened again does, and its networks (SBX-26, NET-07)
            run.gone.wait()
            Service.hang_up(self, run)
            with self.lock:
                if self.ending.get(run.id) is run:
                    del self.ending[run.id]
            with self.turn_of(run.id):
                if run.id not in self.runs:  # not opened again meanwhile
                    try:
                        self._leave(run.id)
                    except Error as e:
                        self.log.warning(f"run {run.id}: its record could not be removed: {e}; it is taken for a closing run as the service starts")
            self._finished(run)
            if run.state.get("session"):  # None: its opening was refused before it had one
                self._tidy(run.state["session"])
        threading.Thread(target=end, daemon=True, name=f"end {run.id}").start()

    # --- one run of a run id at a time (INST-147) ----------------------------------------------------------

    @staticmethod
    def _plain(run) -> str:
        """The run id that its container, its home copy and its mirror are named after, of whatever form."""
        return (run.args.get("env") or {}).get("RUN_ID") or run.id.split("-", 1)[0]

    def _claim(self, run) -> list:
        """The run's id its own from here on: refused while another run of it is open. The runs of it that have closed and still end, which
        this one's hooks wait for: what they still remove, its mirror say, is named by the run id alone. One opened without an executor has no job
        and runs no hook: it claims nothing."""
        if not run.args.get("executor"):
            return []
        with self.lock:
            others = self.claims.get(self._plain(run), [])
            if any(o.id != run.id and not o.closed.is_set() for o in others):
                raise sandbox.taken(sandbox.container_name(self._plain(run)))
            self.claims[self._plain(run)] = [*others, run]
            return others

    def _finished(self, run) -> None:
        with self.lock:
            left = [o for o in self.claims.get(self._plain(run), []) if o is not run]
            if left:
                self.claims[self._plain(run)] = left
            else:
                self.claims.pop(self._plain(run), None)
        run.finished.set()

    def run_of(self, run_id: str, op: str):
        """A run whose session has ended is one still for its job's exit hooks: what they ask the runtime
        (the mirror's removal, MIR-04), and whether they may run; and for its executor, until the job has ended. Until
        then whoever calls as its plugin, its agent or its executor is the job's: a run opened again
        meanwhile has none yet (SBX-26)."""
        ending = self.ending.get(run_id)
        if ending is not None:
            return ending if op in ("runtime", "register_container", "start_process", "exit_wait", "jobs") else None
        return super().run_of(run_id, op)

    def _close_run(self, call, run, why=None):
        """close_run: answered once the containers tied to the session are gone, or have had their time, the
        run's job has run its on_exit hooks and ended (or was killed), and the run's process was told all it
        printed; `why` the run's start abandoned, logged (LOG-18)."""
        printed = self.printed.get(run)
        super()._close_run(call, run, why)
        ended = self.ended.get(run)
        if ended is not None:
            ended.wait(UNTIE + EXIT_HOOKS + 2 * LEFT)
        if printed is not None:
            printed.told(TOLD)
        return None

    # --- a plugin's page commands and servers (SBX-22..SBX-24) ------------------------------------------------

    def _of_run(self, run, plugin, op):
        """The open run whose page the plugin's is; not_found where it is not open, or did not start with the plugin."""
        found = self._open(run, op)
        if plugin not in self.plugins_of(found):
            raise Error("not_found", f"{op}: run {run} did not start with the plugin {plugin}")
        return found

    def page_command(self, call, run, plugin, name, arg=None):
        found = self._of_run(run, plugin, "page_command")
        if not found.state.get("mirror"):
            raise Error("not_found", f"page_command: run {run} has no mirror of its /workspace")
        said = self.jobs.run("page-command", [plugin, name, *([] if arg is None else [arg])], caller=f"plugin:{plugin}@{run}",
                             run=found, timeout=PAGE_COMMAND)
        if not isinstance(said, dict) or "ok" not in said:
            raise Error("not_found", f"page_command: {said.get('not_found') if isinstance(said, dict) else said}")
        return said["ok"]

    def _page_said(self, run, plugin, page: dict):
        """What the plugin's page server prints goes to its log; a line {"host", "port"} of its output says where it listens, which `page`, the run's record
        of it, then has: the server may outlive this daemon (JOB-08)."""
        begun = bytearray()  # a line whose end has not come yet

        def add(which, data):
            try:
                with open(run.dir / LOGS / plugin, "ab") as log:
                    log.write(data)
            except OSError:
                pass  # the run closed, and its directory went
            if which != "out" or "host" in page:
                return
            begun.extend(data)
            *lines, begun[:] = begun.split(b"\n")
            if where := next(filter(None, map(_listens, lines)), None):
                with run.lock:
                    page.update(where)
                    self.save(run)
        return add

    def page_server(self, call, run, plugin):
        found = self._of_run(run, plugin, "page_server")
        log = found.dir / LOGS / plugin
        with self.lock:
            turn = self.paging.setdefault((run, plugin), threading.Lock())
        with turn:
            job = self.pages.get((run, plugin))
            if job is None or job.done:
                log.unlink(missing_ok=True)
                page = {"port": secrets.choice(PAGE_PORTS), "secret": secrets.token_hex(32)}  # SEC-114
                with found.lock:
                    if found.closed.is_set():
                        raise Error("not_found", f"page_server: run {run} is not open on the sandbox service")
                    job = self.jobs.begin("page-server", [plugin], callers=[f"plugin:{plugin}@{run}"], run=found, kept=True,
                                          input=json.dumps(page), sink=self._page_said(found, plugin, page))
                    self.pages[(run, plugin)] = job
                    page["job"] = job.id
                    found.state.setdefault("pages", {})[plugin] = page
                    self.save(found)
            page = found.state["pages"][plugin]
            until = time.monotonic() + PAGE_SERVER
            while "host" not in page:
                if self.jobs.ended_within(job, 0.05):
                    raise Error("failed", f"{plugin}'s server exited before it listened: {self._last_line(log) or job.error or f'exit status {job.exit}'}")
                if time.monotonic() >= until or hung_up(call.conn):
                    raise Error("timeout", f"{plugin}'s server did not start listening")
            return {k: page[k] for k in ("host", "port", "secret")}

    @staticmethod
    def _last_line(log: Path) -> str:
        try:
            return next((line.strip() for line in reversed(log.read_text(errors="replace").splitlines()) if line.strip()), "")
        except OSError:
            return ""

    def connected(self, identity: str) -> None:
        if identity == STACKS:
            self.renewing.connected()
        else:
            self.coming.pop(identity.partition("@")[2], None)

    def forgetting(self, run_id: str) -> None:
        self.kept("blob.remove", collection="undelivered", key=[run_id])
        self.own.forget(run_id)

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
        """Whether the job's hooks may run: the run's process said so (the run open on the services they call), and the
        mirrors of runs that are over are gone (MIR-11); after `wait` s at most."""
        run, _ = self._run(call, "go_wait")
        until = time.monotonic() + max(0, min(wait, WAIT))
        return self.going[run.id].wait(until - time.monotonic()) and self.swept[run.id].wait(max(0.0, until - time.monotonic()))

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
        """Whether `event` (of the run `found`) is set within `wait` s; failed where its job ended first (JOB-12)."""
        deadline = time.monotonic() + max(0, min(wait, WAIT))
        while event is not None and not event.wait(min(1.0, max(0.0, deadline - time.monotonic()))):
            if time.monotonic() >= deadline:
                break
            job = self.stages.get(found.id)
            if job is not None and job.done and not event.is_set():
                raise Error("failed", f"the run's job ended before its host stages were done{f': {job.error}' if job.error else ''}")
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
        deadline = time.monotonic() + max(0, min(wait, WAIT))
        closed = call.run.closed.wait(deadline - time.monotonic())
        if not closed:
            return False
        # SBX-14: once the containers tied to the session are gone, or have had their time.
        return call.run.untied.wait(max(0.0, deadline - time.monotonic()))

    def host_stages(self, call, run, wait):
        """Whether the run's job's host stages are done (SBX-03): None until then (`wait` s at most); failed with why where a
        hook stopped the run, or the job ended first."""
        return True if self.staged_within(self._open(run, "host_stages"), wait) else None

    def staged_within(self, run, wait: float) -> bool:
        if not self._waited(run, self.staged.get(run.id), wait):
            return False
        if run.state.get("error"):
            raise Error("failed", run.state["error"])
        return True

    @staticmethod
    def run_id_of(run) -> str:
        return run_id_of(run)

    def run_container(self, call, run, tty, size=None, start=None, known=None):
        """The run's container, asked for by its process (SBX-03, SBX-10): a Carried's events. One who asks
        while another does takes its place."""
        found = self._open(run, "run_container")
        for what, given, form in (("start", start or {}, lambda k, v: k in ("out", "err") and v >= 0), ("size", dict(enumerate(size or ())), lambda k, v: v > 0)):
            if not all(isinstance(v, int) and not isinstance(v, bool) and form(k, v) for k, v in given.items()) or what == "size" and len(given) not in (0, 2):
                raise Error("bad_request", f"run_container: {what} is {'{out, err}, each a count of bytes' if what == 'start' else 'a number of rows and one of columns'}")
        with self.lock:
            if known is not None:
                self.known = known
            before = self.carried.get(run)
            carried = self.carried[run] = sandbox.Carried(
                self, found, self.specs[run], tty, size, start or {},
                lambda: call.closed.is_set() or self.stopping.is_set() or found.closed.is_set(), before)
            self.streams[builtins.id(call)] = call  # what its client sent is handed on as the daemon stops
        if before is not None:
            before.end()
        call.said = carried.heard
        try:
            yield {"name": carried.name}
            yield from carried.events()
        finally:
            carried.end()
            try:
                if self.draining and call.closed.is_set():
                    self._send(call.conn, {"event": {"took": carried.took}})
            except OSError:
                pass  # its client is gone
            finally:
                with self.lock:
                    self.streams.pop(builtins.id(call), None)

    def _runs(self, name: str) -> bool:
        """Whether a container of that name runs. A runtime that does not answer has none that is known of: the run hears of it as it needs it."""
        try:
            return self._ask("workload.inspect", {"name": name})["state"] == "running"
        except Error:
            return False

    def _others(self, run, name: str) -> list[str]:
        """The other runs that a container of that name is tied to."""
        return [found["key"][0] for found in self.kept("record.list", collection="tied")
                if found["key"] != [run.id] and name in (found.get("value") or {})]

    def tied_elsewhere(self, run, name: str, gone=None) -> bool:
        """Whether the container of that name is another run's. One that has closed is waited for until its container is gone, LEAVING seconds at the
        most, or until `gone()`: this run closed, where nothing else is said."""
        until = time.monotonic() + LEAVING
        while others := self._others(run, name):
            if any(other in self.runs for other in others) or (gone or run.closed.is_set)() or time.monotonic() > until:
                return True
            time.sleep(0.1)
        return False

    def _name(self, run, name: str, by: str, theirs: Error, over: Error) -> None:
        """The name tied to the run's session before there is a container of it, so that of two runs that ask for one at once one has it (INST-147,
        SBX-46) and whatever becomes of this daemon meanwhile it goes with the run: `theirs` where it is another's, `over` where the run closed."""
        while True:
            if self.tied_elsewhere(run, name):
                raise over if run.closed.is_set() else theirs
            with self.naming:
                if self._others(run, name):  # another was first
                    continue
                with run.lock:
                    if run.closed.is_set():
                        raise over
                    self._tie(run.id, {**self._tied(run.id), name: {"by": by, "mark": "none yet"}})
                return

    def _unname(self, run, name: str) -> None:
        """Tied no more: there is no container of it."""
        with run.lock:
            if not run.closed.is_set():
                self._tie(run.id, {n: e for n, e in self._tied(run.id).items() if n != name})

    def start_agents(self, run, workload: dict) -> None:
        """The run's agent container started, tied to the run's session first as each other container of it is (register_container), so that
        whatever becomes of this daemon meanwhile it goes with the run; one run's at a time (INST-147), and tied no more where it did not start:
        what is tied to a run is removed with it."""
        name, over = workload["name"], Error("refused", "the run is over")
        self._name(run, name, AGENTS, sandbox.taken(name), over)
        self._start(run, name, {"by": AGENTS}, workload, over, own=True)

    # --- the runtime (layer 2): SBX-11..SBX-16 --------------------------------------------------------

    def backend(self) -> Runtime:
        """The port, on the runtime this service's own environment says, whatever a run's does (RTM-02), and in its HOME, whose volumes
        and secrets are its own to name."""
        return Runtime({**os.environ, "HOME": str(self.home)})

    def _ask(self, op, args, **how):
        """The port's answer, or its error as the wire's (RTM-04: its kinds are the wire's too)."""
        try:
            return self.backend().ask(op, args, **how)
        except PortError as e:
            raise Error(e.kind, e.message) from None
        except Overflow:
            raise Error("too_large", f"{op}: the command printed more than {OUTPUT >> 20} MiB, and was ended") from None

    def runtime(self, call, op, args=None):
        if call.run is None:
            raise Error("refused", f"{call.caller.identity} may not call runtime: it is no run's")
        try:  # what is wrong with the request is said first (RTM-03)
            check(op, {} if args is None else args)
        except PortError as e:
            raise Error(e.kind, e.message) from None
        if why := reach.refused(op, args or {}):  # SBX-51
            raise Error("refused", f"{call.caller.identity} may not call runtime for {op} so: {op}: {why}")
        if op not in PORT:  # SBX-40
            raise Error("refused", f"{call.caller.identity} may not call runtime for {op}: a plugin or an agent has {', '.join(PORT)}")
        if op == "workload.run":
            self._its_own(call, "runtime: workload.run", args)
            if self.tied_elsewhere(call.run, args["name"], lambda: hung_up(call.conn)):
                raise self._not_theirs("runtime: workload.run", args["name"])
            with self._fit(call.run, "runtime: workload.run", args["image"]):
                return self._ask(op, args)
        if op == "image.build":
            return self._built(call, args)
        if op == "image.list":  # SBX-64
            with self.built.answering(call.run) as note:
                found = self._ask(op, args or {})
                note([i["id"] for i in found])
                return found
        how = {"limit": OUTPUT, "gone": lambda: hung_up(call.conn)} if op == "workload.exec" else {}
        if op == "workload.list":  # SBX-43: the run's own alone
            own, agents = {}, sandbox.container_name(self._plain(call.run))
            for entry in self._tied(call.run.id).values():
                own.update({entry["id"]: None} if entry.get("id") else {})
            return [c for c in self._ask(op, args or {}) if c["id"] in own or c["name"] == agents]
        if op not in REACH:
            return self._ask(op, args, **how)
        name = args["name"]
        own = self._own(call.run, name)
        if own is None:
            if op == "workload.remove":
                return False
            raise nowhere(name)
        try:
            return self._ask(op, {**args, "name": own}, **how)
        except Error as e:
            raise nowhere(name) if e.kind == "not_found" else e from None

    def runtime_ready(self, call):
        try:
            self._ask("runtime.info", {})
            return True
        except Error:
            return False

    def remove_container(self, call, container):
        return self._ask("workload.remove", {"name": container})

    # What an image a plugin or the agent had built carries is looked at once it is there, however its recipe came to it (SBX-51). Docker gives
    # it its name as it ends the build, before that; until it is looked at nobody has it: whoever is to start a container of an image of that
    # name waits for the turn over the name, which the build has (_fit, _built). What a service that was killed in between left is
    # looked at like any other as a container of it is asked for, and one built on it as that is built.

    def _named(self, name: str) -> list[dict]:
        """The image of that name: none or one."""
        full = name if ":" in name else f"{name}:latest"
        return [i for i in self._ask("image.list", {"name": name}) if full in [n if ":" in n else f"{n}:latest" for n in i["names"]]]

    def _images(self) -> list[dict]:
        """Every image there is. One that goes just as they are looked at fails it: they are looked at again."""
        for _ in range(9):
            with contextlib.suppress(Error):
                return self._ask("image.list", {})
            time.sleep(0.1)
        return self._ask("image.list", {})

    def _of_image(self, name: str):
        return self.turn_of(f"image {name if ':' in name else name + ':latest'}")

    def _built(self, call, args: dict) -> dict:
        name = args["name"]
        with self._of_image(name):
            built = self._ask("image.build", args)
            for made in self._named(name) if built["exit"] == 0 else ():
                label, own = reach.given(made["labels"], str(os.getuid())), [n for n in made["names"] if reach.image(n)]
                if label or own:
                    self._dropped([name] if label else [name, *own])  # one of the sandbox's own images has labels of its own: its name stays
                    raise Error("refused", f"runtime: image.build: {f'labels: the image it made has the label {label!r}' if label else f'name: the image it made has the name {own[0]!r}'}"
                                           ", which the sandbox keeps for itself, and is removed")
            if built["exit"] == 0:
                self.built.made(call.run, call.caller, name, [i["id"] for i in self._named(name)])
        return built

    def _dropped(self, names: list[str]) -> None:
        """The images of those names gone, or, where something else has them too, their names alone. The port removes an image that the
        sandbox's run built or that has lost its name: so each name is given an empty one, and that is removed."""
        bad = {i["id"]: i["names"] for name in names for i in self._named(name)}
        for name in names:
            self._ask("image.build", {"name": name, "recipe": f"FROM scratch\nLABEL in-place-of={secrets.token_hex(8)}\n", "labels": {reach.INPUTS: ""}})
            self._ask("image.remove", {"ids": [i["id"] for i in self._named(name) if i["id"] not in bad]})
        self._ask("image.remove", {"ids": [i for i, had in bad.items() if len(had) <= len(names)]})  # those without another name
        if left := [name for name in names if self._named(name)]:
            raise Error("failed", f"runtime: image.build: the image {left[0]} has what the sandbox keeps for itself, and could not be removed")

    @contextlib.contextmanager
    def _fit(self, run, what: str, image: str):
        """While a container of a plugin's or the agent's is started from the image: its name or its ID leads to none that has a label the
        sandbox keeps for itself, but one of the sandbox's own. INPUTS alone is no matter: no container is found by it. It is noted as the run's before it starts, and so is there as it does (SBX-64)."""
        def refuse(why: str) -> None:
            raise Error("refused", f"{what}: image: '{image}' {why}")
        if IMAGE_ID.fullmatch(image):  # what an ID leads to never changes
            with self.built.lock:
                found = [i for i in self._images() if i["id"].removeprefix("sha256:").startswith(image.removeprefix("sha256:"))]
                self.built.used(run, [i["id"] for i in found])
            if not found or any(reach.given(i["labels"], str(os.getuid()), (reach.INPUTS,)) and not any(map(reach.image, i["names"])) for i in found):
                try:  # a container beside the agent may be of the agent's image (a demo is), whose name another may have by now
                    agents = self._ask("workload.inspect", {"name": sandbox.container_name(self._plain(run))})["image"]
                except Error:
                    agents = ""
                if not agents.removeprefix("sha256:").startswith(image.removeprefix("sha256:")):
                    refuse("is no image a plugin may use")
            yield
        elif reach.image(image):
            yield
        else:
            with self._of_image(image):
                found = self._named(image)
                for i in found:
                    if label := reach.given(i["labels"], str(os.getuid()), (reach.INPUTS,)):
                        refuse(f"has the label '{label}', which the sandbox keeps for itself")
                self.built.used(run, [i["id"] for i in found])
                yield

    @staticmethod
    def _not_theirs(what: str, name: str) -> Error:
        """SBX-46: in the same words whether there is such a container or not."""
        return Error("refused", f"{what}: the container's name {name} is not the plugin's to use")

    def _its_own(self, call, what: str, workload: dict) -> None:
        """A container a plugin or the agent starts has no name and no label by which the sandbox finds its own (SBX-46, SBX-51), names no network,
        which is the service's to give (SBX-40, NET-04), and mounts no volume or secret but what it was handed (SBX-42)."""
        if reach.taken(workload["name"]):
            raise self._not_theirs(what, workload["name"])
        if label := reach.kept(workload.get("labels")):
            raise Error("refused", f"{what}: labels: '{label}' is a label the sandbox keeps for itself")
        if workload.get("networks"):  # an empty list names none
            raise Error("refused", f"{what}: networks: a container's networks are the sandbox service's to give: ask for a way out "
                                   "with register_container's outbound, for the web UI to reach it with served, or for a process of the plugin's own to with reached")
        for mount in workload.get("mounts") or []:
            source = mount["source"]
            if self.own.mounts(call.run, call.caller, source, "secret" in source or mount.get("readonly") is True):
                continue
            raise Error("refused", f"{what}: mounts: {who(call)} was not handed '{source.get('volume') or source.get('secret')}'"
                                   f"{' to write to' if self.own.mounts(call.run, call.caller, source, True) else ''}")

    def register_container(self, call, spec):
        """SBX-13: the container started, tied to the run's session first, so that whatever becomes of this
        daemon meanwhile it is removed with it; the one of its name the caller registered before removed
        before. SBX-16: none for a session that has ended, or ends as it starts. With `outbound` it is on a network of its
        own that leads out (NET-04); where it takes routes, is `served` or `reached`, on one of its own that leads nowhere, with the credential proxy, which it calls with its own
        token (SBX-36), with the web UI's container, and with that of the caller's process that `reached` names (NET-03, SBX-62); any other on none."""
        run, who_ = call.run, call.caller.identity
        if run is None:
            raise Error("refused", f"{who_} may not call register_container: it is no run's")
        ways = {way: spec.get(way, False) for way in ("outbound", "served")}
        reached = spec.get("reached")
        spec = {k: v for k, v in spec.items() if k not in (*ways, "reached")}
        for way, asked in ways.items():
            if not isinstance(asked, bool):
                raise Error("refused", f"register_container: {way}: true or false")
        if reached is not None and not isinstance(reached, str):
            raise Error("refused", "register_container: reached: the name of a process of the plugin's own")
        try:
            name = check("workload.run", spec)["name"]
        except PortError as e:
            raise Error(e.kind, f"register_container: {e.message}") from None
        self._its_own(call, "register_container", spec)
        over = Error("refused", f"{who_} may not register a container: its run's session has ended")
        with self.turn_of(f"{run.id} {name}"):  # of two calls at once for one name the second finds what the first made of it
            with run.lock:
                if run.closed.is_set():
                    raise over
                before = self._tied(run.id).get(name)
                if before is not None and before["by"] != who_:
                    raise Error("refused", f"register_container: the container {name} is {before['by']}'s")
            if reached is not None:
                ways["reached"] = self._process(run, call.caller, reached)
            if before is not None:  # one that cannot be removed stays tied
                self._removed(before)
            else:
                self._name(run, name, who_, self._not_theirs("register_container", name), over)
            made: list = []
            try:
                self._start(run, name, {"by": who_}, self._connected(run, name, spec, ways, over, made), over)
            except Error:
                self._unname(run, name)
                for network in made:
                    with contextlib.suppress(Error):  # the session's end removes it (contained.clear)
                        self._ask("network.remove", {"name": network})
                raise
        return name

    def _connected(self, run, name: str, spec: dict, ways: dict, over: Error, made: list) -> dict:
        """The container's workload with its networks, each in `made` too, and, where it takes routes, what it calls the credential proxy with."""
        sid = run.state["session"]
        with self.turn_of(f"session {sid}"):  # what is made here the session's end finds, or it was before
            if run.closed.is_set():
                raise over
            if ways["outbound"]:
                made.append(self.own.network(run, name))
            kind = self.own.kind(name, "-beside")
            process = ways.get("reached")
            if ways["served"] or routed(spec) or process:
                made.append(f"{sid}-{kind}")  # before it is: one that the credential proxy, the web UI or the process cannot be put on is there
            if not routed(spec) and (ways["served"] or process):
                self.contained.network(sid, run.id, kind, services=(RELAY,) if ways["served"] else ())
            elif routed(spec):
                own = self.contained.siblings(sid, run.id, kind, ways["served"])
                spec = {**spec, "env": {**(spec.get("env") or {}), **own["env"]}, "mounts": [*spec["mounts"], own["mount"]]}
            if process:
                self.contained.joined(f"{sid}-{kind}", process)
        return {**spec, **({"networks": [{"name": network} for network in made]} if made else {})}

    def _process(self, run, caller, name: str) -> str:
        """SBX-62: the ID of the container of the caller's process of that name, which runs."""
        entry = self._tied(run.id).get(container(PROCESS, f"{run.state['session']}-{caller.name}-{name}"))
        if entry is not None and entry["by"] == caller.identity:
            for cid in self._ids(entry):
                with contextlib.suppress(Error):
                    if self._ask("workload.inspect", {"name": cid})["state"] == "running":
                        return cid
        raise Error("not_found", f"register_container: reached: {who_of(caller)} has no process '{name}' that runs")

    def start_process(self, call, name, command, files=None, serves=None):
        """SBX-38: a program of a plugin's in a container of its own, tied to the run's session first, with its secret, so that whatever becomes of this daemon meanwhile
        both go with it. SBX-16: none for a session that has ended, or ends as it starts. One of its name that has ended goes; one that runs is let be."""
        run, who_, its = call.run, call.caller.identity, call.caller.name
        if run is None:
            raise Error("refused", f"{who_} may not call start_process: it is no run's")
        if not FILE.fullmatch(name):
            raise Error("bad_request", f"start_process: {name!r} is no process's name: 1 to 64 letters, digits, '_', '.' and '-', not starting with '.' or '-'")
        if not command or not all(isinstance(word, str) for word in command):
            raise Error("bad_request", "start_process: command is a program and its arguments, a list of strings")
        if serves is not None and not 0 < serves < 1 << 16:
            raise Error("bad_request", f"start_process: serves: {serves} is no port")
        try:
            plan = {planned.inside(path): base64.b64decode(data, validate=True) for path, data in (files or {}).items()}
        except (ValueError, TypeError):
            raise Error("bad_request", "start_process: files holds paths in the run's plan and what is there, in base64") from None
        sid, over = run.state["session"], Error("refused", f"{who_} may not start a process: its run's session has ended")
        of = f"{sid}-{its}-{name}"
        at, value = container(PROCESS, of), secret(PROCESS, of)
        renewed = {f["path"]: f["key"] for f in run.state.get("follow") or []}
        keys = {path: renewed.get(path, f"own-{n}") for n, path in enumerate(plan)}  # as the executor's: what is put anew is put by its key
        entry = {"by": who_, "session": sid, "secret": value, "keys": [k for path, k in keys.items() if path in renewed], **({"serves": its} if serves else {})}
        with self.turn_of(f"{run.id} {PROCESS}"):  # one after the other
            tied = self._tied(run.id)
            before, why = tied.get(at), None
            if before is not None and (before["by"] != who_ or self._running(before)):
                why = f"the process {name} runs already"
            elif serves and any(e.get("serves") == its and n != at and self._running(e) for n, e in tied.items()):
                why = f"another process of {its}'s serves the agent already, by the one name it has there"
            if run.closed.is_set():  # whatever there is of its name: that is the end's to see to
                raise over
            if why:
                raise Error("conflict", f"start_process: {why}")
            if before is not None:
                self._removed(before)
            with run.lock:  # a file renewed meanwhile is put before this, or in here too
                if run.closed.is_set():
                    raise over
                self._tie(run.id, {**self._tied(run.id), at: {**entry, "mark": "none yet"}})
                values = {"token": self.sign(who_).encode(), "plan": json.dumps({"paths": {}, "files": [{"path": p, "key": k} for p, k in keys.items()]}).encode(),
                          **{keys[path]: data for path, data in plan.items()}}
                if serves:
                    values["secret"] = secrets.token_hex(32).encode()
                    self.contained.hand(AGENT, sid, {f"plugin-{its}": values["secret"]})
                for key, data in values.items():
                    self._ask("secret.put", {"name": value, "key": key, "data": data})
            try:
                with self.turn_of(f"session {sid}"):  # its networks are there, or are made, before the session's end looks for them
                    if run.closed.is_set():
                        raise over
                    workload = self.contained.process(sid, run.id, of, command, run.args["env"], its if serves else None)
                self._start(run, at, entry, workload, over, own=True)
            except Error:
                try:
                    self._ask("secret.remove", {"name": value})
                    self._unname(run, at)  # only now: by the record the session's end finds the secret, whatever becomes of this daemon meanwhile (SBX-15)
                except Error as e:
                    self.log.debug(f"run {run.id}: the secret of {at}, which did not start, is not removed yet: {e.message}; it goes with the session")
                raise
        if entry["keys"]:
            self.renewing.again(run)  # its caller may have read them before they were put anew
        return at

    def _running(self, entry: dict) -> bool:
        for cid in self._ids(entry):
            try:
                return self._ask("workload.inspect", {"name": cid})["state"] == "running"
            except Error as e:
                if e.kind != "not_found":
                    raise
        return False

    def renew(self, run, key: str, data: bytes) -> None:
        """USR-13: a value of the run's plan put anew, in its executor's container and in each plugin's process that was handed it. Called with the run's lock held."""
        self.contained.hand(EXECUTOR, run.state["session"], {key: data})
        for entry in self._tied(run.id).values():
            if key in entry.get("keys", ()):
                self._ask("secret.put", {"name": entry["secret"], "key": key, "data": data})

    # Which container a name in the record of what is tied to a run is (SBX-43): the one this service started under it, known by its id. While it is being
    # started the record has the mark it is started with instead, a label nobody else knows: by the name alone nothing is asked, or removed, since another
    # container may have it, a service's say, already or by then, or again once this one is gone.

    def _start(self, run, name: str, entry: dict, spec: dict, over: Error, own: bool = False) -> None:
        """The container started and tied to the run's session, `entry` what the record has of it, first by its mark, so that whatever becomes of this daemon meanwhile it is removed with
        the run; tied no more where it did not start. `over`, and no container left, where the run ended meanwhile: what its end removed may not have
        had this one yet. `own`: one of the sandbox's own images' (SBX-51 has nothing to say of it)."""
        mark = secrets.token_hex(16)

        def tie(**which) -> None:
            with run.lock:
                if not run.closed.is_set():
                    self._tie(run.id, {**self._tied(run.id), name: {**entry, **which}})
        tie(mark=mark)
        try:
            with contextlib.nullcontext() if own else self._fit(run, "register_container", spec["image"]):
                self._ask("workload.run", {**spec, "labels": {**(spec.get("labels") or {}), **self.contained.labels(run.state["session"], run.id), TIED: mark}})
        except Error:
            if "secret" not in entry:  # else whoever made that has it removed first
                self._unname(run, name)
            raise
        started = self._ids({"mark": mark})
        if run.closed.is_set():
            self._gone(entry, started)
            raise over
        if started:  # else it has ended, and is gone, by now
            tie(id=started[0])

    def _ids(self, entry: dict) -> list[str]:
        """The container that `entry` of the record is of, by its id: none where there is none, or its start was cut short before there was one."""
        return [entry["id"]] if entry.get("id") else [c["id"] for c in self._ask("workload.list", {"labels": {TIED: entry["mark"]}})]

    def _gone(self, entry: dict, ids: list[str]) -> None:
        """The entry's containers removed, the log of a plugin's process kept first (SBX-60)."""
        for cid in ids:
            if "secret" in entry:
                self.contained.kept(entry["session"], cid)
            self._ask("workload.remove", {"name": cid})

    def _removed(self, entry: dict) -> None:
        self._gone(entry, self._ids(entry))
        if "secret" in entry:
            self._ask("secret.remove", {"name": entry["secret"]})

    def _own(self, run, name: str) -> str | None:
        """What to ask the port for where the run's code names a container: the id of one tied to its session, or its agent's container, whose name
        no other run may have (INST-147); None for any other, of which the port is asked nothing."""
        entry = self._tied(run.id).get(name)
        if entry and entry.get("id"):
            return entry["id"]
        return name if name == sandbox.container_name(self._plain(run)) else None

    def _tied(self, run_id: str) -> dict:
        found = self.kept("record.get", collection="tied", key=[run_id])
        return found["value"] if found and isinstance(found["value"], dict) else {}

    def _tie(self, run_id: str, tied: dict) -> None:
        self.kept("record.put", collection="tied", key=[run_id], value=tied)

    def _untie(self, run_id: str, done: threading.Event, gone: threading.Event, processes: bool = True) -> None:
        """SBX-14, SBX-15: every container tied to the run's session removed, at once and side by side, a plugin's process's (left alone without `processes`)
        once it was told to end and has, or has had its time (SBX-38), tried
        again where the runtime does not answer; each out of the record once it is gone, its name free for another run (SBX-46). `done` is set
        once all are, or after UNTIE seconds; `gone` once nothing more is done."""
        try:
            found = self._tied(run_id)
            tied = {name: entry for name, entry in found.items() if processes or "secret" not in entry}
            if not found:
                self.kept("record.remove", collection="tied", key=[run_id])
        except Error as e:
            self.log.warning(f"run {run_id}: which containers are tied to its session cannot be read: {e}; none is removed")
            tied = {}
        if not tied:
            done.set()
            gone.set()
            return
        ending = {entry["session"] for entry in tied.values() if "secret" in entry}
        with self.lock:
            self.told |= ending

        def remove(name):
            process = "secret" in tied[name]
            for attempt in range(UNTIES):
                try:
                    if process:
                        for cid in self._ids(tied[name]):
                            self.contained.end(cid)
                    self._removed(tied[name])
                    self._untied(run_id, name, tied[name])
                    return
                except Error as e:
                    self.log.debug(f"run {run_id}: removing its container {name} failed: {e.message}")
                    why = e.message
                time.sleep(UNTIE)
                if run_id in self.runs and not process:  # open again: the containers of its record are its own to remove now
                    return
            self.log.warning(f"run {run_id}: its container {name} could not be removed in {UNTIES} attempts: {why}; "
                             "it is tried again when the service starts")

        removing = [threading.Thread(target=remove, args=(name,), daemon=True) for name in tied]

        def untie():
            for t in removing:
                t.start()
            until = time.monotonic() + UNTIE
            for t in removing:
                t.join(max(0.0, until - time.monotonic()))
            if any(t.is_alive() for t in removing):
                done.set()
            for t in removing:
                t.join()
            with self.lock:
                self.told -= ending
            gone.set()
            done.set()
            for sid in ending:  # of a run that nothing else ends any more
                self._over(sid)
        threading.Thread(target=untie, daemon=True, name=f"untie {run_id}").start()

    def _untied(self, run_id: str, name: str, entry: dict) -> None:
        """The container `entry` was of is gone: out of the record, unless the run, opened again, has another of that name by now."""
        again = self.runs.get(run_id)
        with again.lock if again is not None else contextlib.nullcontext(), self.untying:
            if rest := {n: e for n, e in self._tied(run_id).items() if n != name or e != entry}:
                self._tie(run_id, rest)
            else:
                self.kept("record.remove", collection="tied", key=[run_id])

    # --- what it keeps for the driver interface (SBX-17..SBX-19) --------------------------------------

    def records(self, call, op, args=None):
        """An operation of the storage port on a collection of DRIVERS, as it is asked and answered there."""
        args = dict(args or {})
        if args.get("collection") not in tuple(DRIVERS):
            raise Error("refused", f"records: {op}: the driver's collections are {' and '.join(DRIVERS)}, not {args.get('collection')!r}")
        return self.kept(op, **args)

    def run_plugins(self, call, run):
        found = self.runs.get(run)
        enabled = found and found.args["env"].get("ENABLED_PLUGINS")
        return None if enabled is None else enabled.split()

    def sweep(self, call):
        with self.lock:
            if self.sweeping:
                raise Error("conflict", "another sweep of the kept runs is running")
            self.sweeping = True
        try:
            yield {}
            while not self.stopping.is_set() and not call.closed.wait(LIVE):
                pass
        finally:
            self.sweeping = False

    def agent_command(self, call, command, login, env=None, build=False):
        """SBX-57: an agent's code's without a run, which only the stack's executor starts; not a plugin's."""
        if not call.caller.identity.startswith("agent:"):
            raise Error("refused", f"{call.caller.identity} may not call agent_command: it is an agent's")
        its = self.signing.command(call.caller.name, command, env or {}, login, build, lambda: call.closed.is_set() or self.stopping.is_set())
        call.said = its.heard
        yield {}
        yield from its.events()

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
                    result = fn(Passing(spec, who(call), run.args["env"]), **args)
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

    @staticmethod
    def _directory(call, container_dir: str) -> str:
        if not container_dir.startswith("/") or ":" in container_dir or "\0" in container_dir:
            raise Error("bad_request", f"{who(call)}: '{container_dir}' is not an absolute path without ':'.")
        return container_dir

    def pass_volume(self, call, volume, container_dir, read_only=False):
        """PLG-71: a volume the caller was handed, mounted in the run's container."""
        run, spec = self._run(call, "pass_volume")
        with run.lock:
            if not self.own.holds(run, call.caller, volume):
                raise Error("refused", f"{who(call)}: '{volume}' is no volume it was handed: nothing is mounted")
            spec.add(volume_entry(volume, self._directory(call, container_dir), bool(read_only)))
            self._keep(run, spec)
        return None

    def pass_files(self, call, container_dir, files):
        """PLG-70: the files in a secret of their own, mounted in the run's container: the secret's name."""
        run, spec = self._run(call, "pass_files")
        try:
            found = unpacked(files)
        except ValueError as e:
            raise Error("bad_request", f"{who(call)}: pass_files: {e}") from None
        with run.lock:
            self._directory(call, container_dir)
            secret = self.own.files(run, found)
            spec.add(secret_entry(secret, container_dir))
            self._keep(run, spec)
        return secret

    def plugin_volume(self, call, name):
        run, spec = self._run(call, "plugin_volume")
        if not FILE.fullmatch(name):
            raise Error("bad_request", f"{who(call)}: {name!r} is no volume's name: 1 to 64 letters, digits, '_', '.' and '-', "
                                       "not starting with '.' or '-'")
        with run.lock:
            volume = self.own.plugin_volume(run, call.caller, name)
            self._keep(run, spec)
        return volume

    def sibling_pass(self, call, helper=None, args=()):
        """What the helper would hand the sandbox, handed a container beside it; of a volume or files as those ops do, whose
        answer it is."""
        ops = {"pass_volume": self.pass_volume, "pass_files": self.pass_files}
        if helper not in ops:
            return self._helper(lambda h: h.sibling_pass(helper, *args))(call)
        run, spec = self._run(call, "sibling_pass")
        named = {a: v for a, v in zip(self.ops[helper].args, args)}
        check_args(self.ops[helper], named)
        with run.lock:
            if spec.owner is None or not spec.owner.siblings:
                raise Error("bad_request", "sibling_pass is for a plugin's host stage.")
            new = spec.owner.key not in spec._sibling_own
            spec._sibling_own.add(spec.owner.key)
            try:
                with spec.for_siblings():
                    return ops[helper](call, **named)
            except Error:
                if new:  # refused: as if it had not been asked
                    spec._sibling_own.discard(spec.owner.key)
                raise

    def pass_data_dir(self, call, container_dir, read_only=False):
        """SBX-09: the run's project's data, a volume, made where it is missing, one there left as it is, and mounted at
        `container_dir` (read-only where `read_only`), read-only in every sibling. A bad project name (DM-04), or a symbolic
        link on the way: refused, nothing made or mounted."""
        run, spec = self._run(call, "pass_data_dir")
        self._directory(call, container_dir)
        name = project_name({"HOME": str(self.home), **(run.args.get("env") or {})})
        if bad_project_name(name):
            raise Error("refused", f"{who(call)}: cannot name a data directory after the project '{name}' (DM-04)")
        with run.lock:
            volume = data_volume(name)
            try:
                self._ask("volume.create", {"name": volume})
            except Error as e:
                raise Error(e.kind, f"pass_data_dir: {e.message}") from None
            spec.add_data_dir(volume, container_dir, bool(read_only))
            self._keep(run, spec)
        return {"volume": volume}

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
            found = spec.spec_of(*names)
            self.own.answered(run, call.caller, found)
            self._keep(run, spec)
            return found

    def workspace_mirror(self, call):
        run, spec = self._run(call, "workspace_mirror")
        with run.lock:
            volume, made = self.own.mirror(run, call.caller.identity, self.said(run, self.printed[run.id]))
            if made:
                spec.add(volume_entry(volume, "/workspace", False))
            self._keep(run, spec)
        if made:
            with self.sessions.lock:
                if s := self.sessions.sessions.get(run.state["session"]):
                    self.sessions.changed(s)  # its summary says so (_mirrored)
        return volume


if __name__ == "__main__":
    sys.exit(Sandbox().main())
