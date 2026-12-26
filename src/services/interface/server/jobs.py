"""The jobs a service has for the job executors (REQUIREMENTS.md › Services › Jobs): plugin or agent code run
for it, each call a process of its own, which neither the service nor a driver starts (SVC-41, SEC-81). A
service names a job by its kind and arguments; the executor connected to it, the run's (`executor@<run>`) or
the user's (`executor`), is handed it on its stream, starts it, and sends back what it printed and how it
ended (JOB-05).

    jobs = Jobs(service)                      declares the ops `jobs` (the executor's stream) and `job`
    value = jobs.run(kind, args, caller=…, run=…, timeout=…)
                                              the JSON value the job printed; Error where it failed
    worker = Worker(jobs, kind, args, caller, ready)
                                              a job that answers many calls, a line each (POLL-10)
    job = jobs.begin(…, kept=True); jobs.expect(id, kind, run)
                                              one that outlives the executor's connection (JOB-08): the run's
                                              job, a page server; and one from before the daemon started again
    files = UserFiles(jobs, told)             the user's own files, looked at by the user's executor (USR-04, USR-05)

A job of a run (`run`) goes to that run's executor with the run's environment (SVC-44), any other to the
user's, whose own environment it has; `caller` is who it runs as, whose token goes with it (SVC-45). One that
exits with another status than 0, or prints no JSON, fails the call with the first line of its standard error
(SVC-46); one the executor killed, or did not start, with the kind it says (SVC-42, SVC-43, JOB-09). An
executor that is not there within 10 s fails it too (JOB-06), and one that goes meanwhile, for the job may have
been carried out (JOB-07).
"""
from __future__ import annotations

import base64
import binascii
import json
import queue
import secrets
import threading
import time

from ..wire import Error

AGAIN = 1.0  # seconds after which a worker user-files that ended by itself is started again
CONNECT = 10.0  # seconds an executor has to be connected to the service (JOB-06), and may be away with a kept job (JOB-12)
RESTARTED = 30.0  # seconds it may be away after the service's daemon started (JOB-12)
LATE = 30.0  # seconds past its timeout after which a job its executor says nothing of is given up
LOOK = 0.2  # seconds between two looks of an executor's stream at whether it is still there
FIRST_LINE = 2000  # characters of a failed job's first line of standard error kept for its message
SAID = 1 << 16  # bytes of a job's standard error kept
USERS = "executor"  # the user's executor's identity
UNIT = "claude-sandbox-jobs.service"  # its systemd user unit (JOB-03)


class Failed(Error):
    """A job that failed saying why: its message, for the user (CPX-06)."""


def first_line(text: bytes) -> str:
    return next((line.strip()[:FIRST_LINE] for line in text.decode("utf-8", "replace").splitlines() if line.strip()), "")


class Job:
    """A job: `start`, what its executor is handed; `out` and `err`, what it printed, unless `sink(which, data)` takes
    it; `exit`, its status, or `error`, why it was killed or not started, once `done`."""

    def __init__(self, identity: str, start: dict, kept: bool = False, sink=None):
        self.id, self.identity, self.start, self.kept, self.sink = start["id"], identity, start, kept, sink
        self.at: Connected | None = None  # the executor's connection that has it
        self.handed = False
        self.unwanted = False  # told to end: its executor is told again as it connects anew
        self.said: list = []  # the lines said to it before an executor had it
        self.since = time.monotonic()
        self.out, self.err = bytearray(), bytearray()
        self.exit: int | None = None
        self.error: Error | None = None
        self.done = False


class Connected:
    """A job executor's stream: what it is told next, None to end it."""

    def __init__(self):
        self.told: queue.Queue = queue.Queue()


class Jobs:
    def __init__(self, service):
        self.service = service
        self.changed = threading.Condition()
        self.jobs: dict[str, Job] = {}
        self.executors: dict[str, Connected] = {}
        self.turned: dict[str, threading.Event] = {}  # by executor: set as it is refused (turning_away)
        self.away: dict[str, float] = {}  # an executor with kept jobs that is not connected: when they count as ended (inf: not yet to be said)
        service.op("jobs", args={"running": ("array", False)}, callers=("executor",), stream=True)(self._stream)
        service.op("job", args={"id": "string", "out": ("string", False), "err": ("string", False), "exit": ("integer", False),
                                "error": ("object", False), "last": ("boolean", False)}, callers=("executor",))(self._told)

    # --- for the service ---------------------------------------------------------------------------------

    def begin(self, kind: str, args: list[str], *, callers=(), run=None, timeout: float | None = None, input: str | None = None,
              kept: bool = False, sink=None, connect: float = CONNECT) -> Job:
        """A job handed to its executor, or kept for it until it connects: a kept one for `connect` seconds."""
        start = {"id": secrets.token_hex(8), "kind": kind, "args": [str(a) for a in args],
                 "tokens": {who: self.service.sign(who) for who in callers},
                 **({"input": input} if input is not None else {}), **({"timeout": timeout} if timeout is not None else {}),
                 **({"env": dict(run.args["env"])} if run is not None else {})}
        job = Job(USERS if run is None else f"{USERS}@{run.id}", start, kept, sink)
        with self.changed:
            self.jobs[job.id] = job
            if job.identity in self.executors:
                self._hand(job, self.executors[job.identity])
            elif kept:
                self.away[job.identity] = max(self.away.get(job.identity, 0.0), time.monotonic() + connect)  # never less than it has for another
        return job

    def expect(self, job_id: str, kind: str, run, sink=None) -> Job:
        """A kept job of the run handed out before the daemon started again: its executor says whether it still runs, within RESTARTED s from
        awaited() on."""
        job = Job(f"{USERS}@{run.id}", {"id": job_id, "kind": kind}, True, sink)
        job.handed = True
        with self.changed:
            self.jobs[job.id] = job
            if job.identity not in self.executors:
                self.away[job.identity] = float("inf")
        return job

    def awaited(self) -> None:
        """The executors can reach the service from now on (NET-06)."""
        with self.changed:
            for identity, until in self.away.items():
                if until == float("inf"):
                    self.away[identity] = time.monotonic() + RESTARTED

    def ended(self, job: Job, why: str) -> None:
        """The job has ended, as its executor has, which says so no more (SBX-34, SBX-35)."""
        with self.changed:
            self._finish(job, Error("failed", why))

    def wait(self, job: Job, timeout: float | None = None) -> Job:
        """The job once it is over; Error where no executor took it in time (JOB-06) or nothing is heard of it."""
        with self.changed:
            while not job.done:
                now = time.monotonic()
                until = job.since + CONNECT if not job.handed else job.since + timeout + LATE if timeout is not None else now + LATE
                if now >= until:
                    why = Error("timeout", f"the job ran longer than {timeout:g} s") if job.handed and timeout is not None else self.absent(job.identity)
                    self._tell(job, {"end": job.id})
                    self._finish(job, why)
                    break
                self.changed.wait(until - now)
        return job

    def run(self, kind: str, args: list[str], *, caller: str | None = None, run=None, timeout: float, input: str | None = None,
            said: list | None = None, answers: bool = True):
        """The JSON value the job printed (None for one that `answers` nothing). What it wrote to its standard error
        (its first 64 KiB) is added to `said`, where given: a warning its caller may pass on."""
        job = self.wait(self.begin(kind, args, callers=[caller] if caller else [], run=run, timeout=timeout, input=input), timeout)
        if said is not None and job.err.strip():
            said.append(job.err.decode("utf-8", "replace"))
        return value_of(job, answers)

    def say(self, job: Job, line: str) -> None:
        """A line for a job that reads its standard input, once an executor has it."""
        with self.changed:
            if job.handed:
                self._tell(job, {"say": {"id": job.id, "line": line}})
            else:
                job.said.append(line)

    def end(self, job: Job) -> None:
        """The job no longer wanted: its executor kills it; nobody hears of its end unless it is kept. An executor that
        is away is told as it is back."""
        with self.changed:
            job.unwanted = True
            self._tell(job, {"end": job.id})
            if not job.kept:
                self._finish(job, Error("failed", "the job was ended"))

    def ended_within(self, job: Job, within: float) -> bool:
        """Whether the job is over within that many seconds."""
        with self.changed:
            return self.changed.wait_for(lambda: job.done, within)

    def close(self, run, but: Job | None = None) -> None:
        """SVC-35: the run closed: its jobs ended, its executor let go of; `but` the one it is still to finish."""
        identity = f"{USERS}@{run.id}"
        with self.changed:
            for job in [j for j in self.jobs.values() if j.identity == identity and j is not but]:
                self._tell(job, {"end": job.id})
                self._finish(job, Error("failed", f"run {run.id} closed before its job ended"))
            if but is None and identity in self.executors:  # from now on: a job of the run opened again is the next one's (SBX-26)
                self.executors.pop(identity).told.put(None)

    def turning_away(self, run) -> threading.Event:
        """Set once the run's executor, whose job was taken as ended, was refused as it came back (JOB-14)."""
        with self.changed:
            return self.turned.setdefault(f"{USERS}@{run.id}", threading.Event())

    def look(self) -> None:
        """JOB-12: the kept jobs of an executor that stayed away too long have ended."""
        now = time.monotonic()
        with self.changed:
            for identity in [i for i, until in self.away.items() if now >= until]:
                del self.away[identity]
                for job in [j for j in self.jobs.values() if j.identity == identity and j.kept]:
                    self._finish(job, Error("failed", f"the job ended: its executor {identity} is gone"))

    def absent(self, identity: str) -> Error:
        """JOB-06."""
        who = f"the user's job executor is not connected to the {self.service.name} service: see systemctl --user status {UNIT}" \
            if identity == USERS else f"the run's job executor {identity} is not connected to the {self.service.name} service"
        return Error("failed", who)

    # --- the executors (called with `changed` held) -----------------------------------------------------------

    def _hand(self, job: Job, to: Connected) -> None:
        job.at, job.handed, job.since = to, True, time.monotonic()
        to.told.put({"start": job.start})
        for line in job.said:
            to.told.put({"say": {"id": job.id, "line": line}})
        if job.unwanted:
            to.told.put({"end": job.id})

    @staticmethod
    def _tell(job: Job, what: dict) -> None:
        if job.at is not None and not job.done:
            job.at.told.put(what)

    def _finish(self, job: Job, error: Error | None = None) -> None:
        if not job.done:
            job.done, job.at = True, None
            job.error = error or job.error
            self.jobs.pop(job.id, None)
            self.changed.notify_all()

    # --- their ops ---------------------------------------------------------------------------------------------

    def _stream(self, call, running=()):
        """JOB-05: the jobs of the caller, one executor of an identity at a time (JOB-10); `running`: the kept ones it
        still runs from a connection before (JOB-08)."""
        me, identity = Connected(), call.caller.identity
        running = {j for j in running if isinstance(j, str)}
        with self.changed:
            if call.run is not None:
                self._still_kept(call, identity, running)
            if identity in self.executors:
                raise Error("conflict", f"another {identity} is connected to the {self.service.name} service already")
            self.executors[identity] = me
            self.away.pop(identity, None)
            for job in [j for j in self.jobs.values() if j.identity == identity]:
                if not job.handed:
                    self._hand(job, me)
                elif job.id in running:
                    job.at = me
                    running.discard(job.id)
                    if job.unwanted:
                        me.told.put({"end": job.id})
                else:
                    self._finish(job, Error("failed", "the job ended while its executor was away"))
            for unknown in running:
                me.told.put({"end": unknown})
            self.changed.notify_all()
        self.service.log.debug(f"{identity} is connected")
        self.service.connected(identity)
        going = None  # what is on its way to the executor: a stream that ends there has not sent it
        try:
            yield {}
            while not self.service.stopping.is_set() and not call.closed.is_set():
                try:
                    going = me.told.get(timeout=LOOK)
                except queue.Empty:
                    continue
                if going is None:
                    return
                yield going
                going = None
        finally:
            with self.changed:
                if self.executors.get(identity) is me:
                    del self.executors[identity]
                unsent = [what for what in (going, *me.told.queue) if what is not None]
                started = {what["start"]["id"] for what in unsent if "start" in what}
                for job in [j for j in self.jobs.values() if j.at is me]:
                    if job.id in started:  # it never had it: the next one's (JOB-06)
                        job.at, job.handed, job.since = None, False, time.monotonic()
                        job.said = [what["say"]["line"] for what in unsent if "say" in what and what["say"]["id"] == job.id]
                    if job.kept:
                        job.at = None
                        self.away[identity] = time.monotonic() + CONNECT
                    elif job.handed:  # JOB-07
                        self._finish(job, Error("failed", f"{identity} went before the job {job.start['kind']} ended: it may have been carried out"))
                self.changed.notify_all()

    def _still_kept(self, call, identity: str, running: set) -> None:
        """JOB-14: a run's executor keeps the run's job, and with it the run's page servers, over the service's going. Where
        it names jobs there are none of here, the run's job not among those there are, the run's job is one that this service
        does not keep, or took as ended."""
        kept = {j.id: j for j in self.jobs.values() if j.identity == identity and j.kept}
        if running - set(kept) and not any(i in running and j.start["kind"] == "stage" for i, j in kept.items()):
            if identity in self.turned:
                self.turned.pop(identity).set()
            raise Error("refused", f"{identity} may not call jobs: the job of the run {call.run.id} that it still runs has been taken as ended: the "
                                   f"{self.service.name} service keeps it no more")

    def _told(self, call, id, out=None, err=None, exit=None, error=None, last=False):
        """What a job of the caller's printed, a part at a time, and how it ended."""
        with self.changed:
            job = self.jobs.get(id)
            if job is None or job.identity != call.caller.identity:
                raise Error("not_found", f"job: {call.caller.identity} runs no job {id}")
        parts = []
        for which, data in (("out", out), ("err", err)):
            if data:
                try:
                    parts.append((which, base64.b64decode(data, validate=True)))
                except (binascii.Error, ValueError):
                    raise Error("bad_request", f"job: {which} is base64") from None
        if job.sink is not None:  # without `changed`: one that takes its time (a copy, SVC-43) holds up this job's parts alone,
            for which, raw in parts:  # which come one after the other on their executor's one connection (JOB-05)
                job.sink(which, raw)
        with self.changed:
            if job.sink is None:
                for which, raw in parts:
                    if which == "out":
                        job.out += raw
                    else:
                        job.err += raw[:SAID - len(job.err)]
            if exit is not None:
                job.exit = exit
            if error is not None:
                job.error = Error(str(error.get("kind")), str(error.get("message") or "the job was killed"))
            if last:
                self._finish(job)
            self.changed.notify_all()
        return None


def value_of(job: Job, answers: bool = True):
    """What an ended job answered, or why the call it ran for fails (SVC-42, SVC-43, SVC-46)."""
    if job.error is not None:
        raise job.error
    if job.exit != 0:
        if first_line(job.err):
            raise Failed("failed", first_line(job.err))
        raise Error("failed", f"the job exited with status {job.exit}")
    if not answers:
        return None
    try:
        return json.loads(job.out.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise Error("failed", first_line(job.err) or "the job printed no answer") from None


def NOBODY() -> bool:
    """Nobody may go meanwhile."""
    return False


class Talking:
    """A job that lives for a while and answers by lines, each a JSON value (or, one that is none, a text): what it is sent
    (`say`) and what it prints (`line`)."""

    def __init__(self, jobs: Jobs, kind: str, args: list[str], caller: str | None, timeout: float | None = None):
        self.jobs = jobs
        self.dead = False
        self.job = jobs.begin(kind, args, callers=[caller] if caller else [], timeout=timeout)

    @property
    def alive(self) -> bool:
        return not self.dead and not self.job.done

    @property
    def exited(self) -> int | None:
        """Its exit status, where it ended on its own (LOG-25)."""
        return None if self.dead else self.job.exit

    @property
    def err(self) -> bytes:
        return bytes(self.job.err)

    def say(self, line: str) -> None:
        self.job.err.clear()
        self.jobs.say(self.job, line)

    def line(self, timeout: float, what: str, gone=NOBODY):
        """Its next line's value, within `timeout` s of now, or of its being handed out: Error otherwise, it killed; and once
        `gone()`, who asked: it is wanted no more."""
        job, asked, looked = self.job, time.monotonic(), 0
        with self.jobs.changed:
            while job.out.find(b"\n", looked) < 0:
                looked = len(job.out)
                now = time.monotonic()
                if gone():
                    self.stop()
                    raise Error("failed", f"nobody waits for it to {what} any more")
                if not job.handed and now >= job.since + CONNECT:
                    self.jobs._finish(job, self.jobs.absent(job.identity))
                if job.done:
                    raise job.error or Failed("failed", first_line(job.err) or f"it ended before it could {what}")
                until = max(asked, job.since) + timeout if job.handed else job.since + CONNECT
                if job.handed and now >= until:
                    self.stop()
                    raise Error("timeout", f"it did not {what} within {timeout:g} s, and was killed")
                self.jobs.changed.wait(min(until - now, LOOK if gone is not NOBODY else LATE))
            line, _, rest = bytes(job.out).partition(b"\n")
            job.out[:] = rest
        text = line.decode("utf-8", "replace")
        try:
            return json.loads(text)
        except ValueError:
            return text

    def stop(self) -> None:
        """It and every process it started, killed by its executor."""
        if not self.job.done:
            self.dead = True
            self.jobs.end(self.job)


class Worker(Talking):
    """A long-lived job: a polling source's job worker (POLL-10), which runs many calls of one source in turn. It reads a
    call a line on its input and answers each with one JSON line on its output, {"ok": value} or {"error": why}, after a
    first line {"ready": true} once it is ready (or {"error": why}, and its end, where it cannot be).

        w = Worker(jobs, kind, args, caller, ready)   started; Error where it did not get ready in `ready` s
        w.call(request, timeout)    its answer's value; Error where the call failed: past `timeout` (timeout) or 64 MiB
                                    (too_large, SVC-43: its executor counts anew from each call) it is killed
        w.stop()                    it and every process it started, killed

    One call at a time; a call that fails other than by the call's own error ends the worker."""

    def __init__(self, jobs: Jobs, kind: str, args: list[str], caller: str, ready: float):
        super().__init__(jobs, kind, args, caller)
        self.lock = threading.RLock()
        said = self.line(ready, "get ready")
        if said != {"ready": True}:
            self.stop()
            raise Error("failed", str(said.get("error")) if isinstance(said, dict) and "error" in said else "the job worker said no ready")

    def call(self, request, timeout: float):
        """One call: `request` sent as a line, its answer's value (see the class)."""
        with self.lock:
            if not self.alive:
                raise Error("failed", "the job worker has ended")
            self.say(json.dumps(request))
            said = self.line(timeout, "answer")
            if isinstance(said, dict) and "ok" in said:
                return said["ok"]
            if isinstance(said, dict) and "error" in said:
                raise Error("failed", str(said["error"]))
            self.stop()
            raise Error("failed", "the job worker answered no verdict")


class UserFiles:
    """The user's own files, as a service may know of them (USR-04): the worker `user-files` of the user's executor looks at them, one
    for the service, started once there is something to ask, and again as an executor connects or where it ended by itself. A file's version is the executor's to make and to
    compare; None: there is no such file.

        mark = files.mark()         asked before what reads files for the service (a job) begins; its answer gives the version of each as it
        files.watch({path: version})    was read: they are watched from then on, a change since that read told too (USR-09)
        files.fresh(paths, mark)    whether none of them is known to have changed since then: what was derived from them may be used again
        files.look(path)            its version now (POLL-48)
        files.get(name, …)          an entry of the authentication file as it is now, what its files hold, and the host files it needs
                                    (UPX-29, USR-11): the worker's answer; Error where it cannot be had

    `told(path, version)` is called, no lock held, as the worker says that a file changed (USR-05). Without an executor nothing is told: the
    service goes on with what it has, and hears of what changed meanwhile once one connects."""

    def __init__(self, jobs: Jobs, told=lambda path, version: None):
        self.jobs, self.told = jobs, told
        self.lock = threading.RLock()  # over what follows; taken before jobs.changed, never after
        self.paths: dict = {}  # each path watched: its version as last heard of; UNHEARD where it was not said
        self.changes, self.changed = 0, {}  # how many changes were told; by path: which of them was its last
        self.worker: Talking | None = None
        self.asking = threading.Lock()  # one question at a time
        self.answers: queue.Queue = queue.Queue()

    # --- the worker ----------------------------------------------------------------------------------------

    def connected(self) -> None:
        """The user's executor is connected: what is watched is watched again."""
        with self.lock:
            if self.paths:
                self._started()

    def _started(self) -> Talking:
        """The worker, started where none runs, and told of all that is watched. Called with `lock` held."""
        if self.worker is None or not self.worker.alive:
            self.worker = worker = Talking(self.jobs, "user-files", [], None)
            self.answers = answers = queue.Queue()
            if self.paths:
                self._watched(self.paths)
            threading.Thread(target=self._read, args=(worker, answers), daemon=True, name="user-files").start()
        return self.worker

    def _watched(self, paths) -> None:
        self.worker.say(json.dumps({"watch": list(paths), "seen": {p: v for p in paths if (v := self.paths[p]) is not UNHEARD}}))

    def _read(self, worker: Talking, answers: queue.Queue) -> None:
        """What the worker says, until it ends."""
        while True:
            try:
                said = worker.line(float("inf"), "say what changed")
            except Error as e:
                why = e
                break
            if isinstance(said, dict) and isinstance(said.get("changed"), str):
                path, version = said["changed"], said.get("version", UNHEARD)
                with self.lock:
                    if path not in self.paths:
                        continue
                    self.changes += 1
                    self.paths[path], self.changed[path] = version, self.changes
                self.told(path, version)
            elif said != {"ready": True}:
                answers.put(said)
        with self.lock:
            mine = self.worker is worker
            if mine:
                self.worker = None
        answers.put(why)
        if mine and not self.jobs.service.stopping.wait(AGAIN):  # it ended by itself, or was given up: what changes meanwhile the next is told (`seen`)
            with self.lock:
                if self.worker is None and self.paths and USERS in self.jobs.executors:  # else connected() starts it
                    self._started()

    # --- for the service --------------------------------------------------------------------------------------

    def mark(self) -> int:
        with self.lock:
            return self.changes

    def watch(self, files: dict) -> bool:
        """Whether one of them was watched already: of its changes before now nothing is told any more."""
        with self.lock:
            new = {path: version for path, version in files.items() if path not in self.paths}
            self.paths.update(new)
            if self.worker is not None and self.worker.alive:
                if new:
                    self._watched(new)
            elif self.paths and USERS in self.jobs.executors:  # else connected() starts it
                self._started()
            return len(new) < len(files)

    def fresh(self, paths, mark: int) -> bool:
        with self.lock:
            return all(p in self.paths and self.changed.get(p, 0) <= mark for p in paths)

    def _asked(self, what: dict, timeout: float) -> dict:
        """The worker's answer to `what`, in its turn."""
        [(key, value)] = list(what.items())[:1]
        with self.asking:
            with self.lock:
                worker, answers = self._started(), self.answers
                worker.say(json.dumps(what))
            try:
                said = answers.get(timeout=timeout + CONNECT)
            except queue.Empty:
                worker.stop()  # its answer may come yet: it is to be nobody else's
                raise Error("timeout", f"the user's executor did not answer about {value} within {timeout:g} s") from None
        if isinstance(said, Error):
            raise said
        if not isinstance(said, dict) or said.get(key) != value:
            worker.stop()
            raise Error("failed", f"the user's executor did not answer about {value}")
        if "error" in said:
            raise Failed("failed", str(said["error"]))
        return said

    def look(self, path: str, timeout: float = 10.0):
        return self._asked({"look": path}, timeout).get("version")

    def get(self, name: str, settings_dir: str | None = None, host_files: dict | None = None, timeout: float = 20.0) -> dict:
        """{entry, files: {field: base64}, host_files: {variable: base64}, more: {path: base64}, the further files a federated Google credential among these
        names (USR-12)}; `settings_dir`, `host_files`: where the run it is for has them."""
        said = self._get(name, settings_dir, host_files, timeout)
        if not isinstance(said.get("entry"), dict):
            raise Error("failed", f"the user's executor gave no authentication '{name}'")
        return {"entry": said["entry"], "files": said.get("files") or {}, "host_files": said.get("host_files") or {}, "more": said.get("more") or {}}

    def planned(self, name: str, settings_dir: str | None = None, host_files: dict | None = None, timeout: float = 20.0) -> dict:
        """{path in a run's plan: base64}: the entry's credential and its further files as a plan made now would have them (USR-13)."""
        found = self._get(name, settings_dir, host_files, timeout, plan=True).get("plan_files")
        if not isinstance(found, dict):
            raise Error("failed", f"the user's executor gave no files of the authentication '{name}'")
        return found

    def _get(self, name: str, settings_dir, host_files, timeout: float, **more) -> dict:
        return self._asked({"get": name, **({"settings_dir": settings_dir} if settings_dir else {}),
                            **({"host_files": host_files} if host_files else {}), **more}, timeout)


UNHEARD = object()  # the version of a file whose change was told without one
