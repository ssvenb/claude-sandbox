#!/usr/bin/env python3
"""The job executor (REQUIREMENTS.md › Services › Jobs, JOB-01): the one program that starts plugin and agent code
on this machine. It connects to the services that have jobs for it, takes the jobs each sends it, runs each as a
process of its own (the driver interface's job command: `views.py job KIND ARG…`) under a supervisor that ends it with
everything it started (supervisor.py), and sends back what it prints and how it ended (JOB-05). It listens nowhere.

    executor.py          the user's, which its systemd user unit runs (JOB-03): its environment is the environment
                         file's (JOB-04), its token its own file's (SEC-99): the jobs without a run
    executor.py          a run's, with the token of `executor@<run>` in SANDBOX_SERVICE_TOKEN (JOB-02): the sandbox
                         service starts it; the run's job and its other jobs, until the run's job has ended

A service that goes takes its jobs along, but for the run's job and its page servers, which run on, what they print
kept for it (its last 1 MiB), until it is back (JOB-08); one that is away is tried again every half second.
"""
from __future__ import annotations

import base64
import collections
import json
import os
import select
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import NamedTuple

if __name__ == "__main__":  # as its unit, or the sandbox service, runs it: the core's packages, from this checkout
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from common.host import Repeated, get_logger  # noqa: E402
from interfaces.driver.host import environment  # noqa: E402
from interfaces.service.host import jobs  # noqa: E402
from interfaces.service.host.client import TOKEN_VARIABLE, Client, Error, Unreachable, file_token, own_token  # noqa: E402

HERE = Path(__file__).resolve().parent
COMMAND = [sys.executable, "-I", str(HERE / "views.py"), "job"]  # the driver interface's job command: KIND ARG… follow
SUPERVISOR = [sys.executable, "-I", "-S", str(HERE / "supervisor.py")]
TOKENS_FD = "SANDBOX_SERVICE_TOKENS_FD"  # where the run's job finds the descriptor its several tokens are on (SVC-45)
LIMIT = 64 << 20  # bytes a job may write to its standard output, or error (SVC-43)
PART = 512 << 10  # bytes of it sent at once: a request's line is at most 1 MiB (SVC-22), base64 included
AWAY = 1 << 20  # bytes of a kept job's output kept while its service is away (SBX-20)
EXIT_HOOKS = 60.0  # seconds a run's job has for its exit hooks once the run is over (SBX-05)
LEAVES = 5.0  # seconds what a run's job left has after a SIGTERM (JOB-11)
AGAIN = 0.5  # seconds between two tries to reach a service (JOB-05: at least one a second)
SAY_SO = 60.0  # seconds a run's executor goes on trying to say how its job ended

log = get_logger("job executor")


class Kind(NamedTuple):
    """What the executor knows of a kind of job: how many arguments it takes, whether it outlives its service's
    connection (JOB-08), and whether it reads lines from its service (`say`)."""
    args: tuple
    kept: bool = False
    lines: bool = False


KINDS = {
    "stage": Kind((1,), kept=True), "page-command": Kind((3, 4)), "page-server": Kind((3,), kept=True), "page-forget": Kind((2,)),
    "mint": Kind((3,)), "provide": Kind((3,)), "gives": Kind((2,)), "view-provide": Kind((4,)), "credential-provider": Kind((2,)),
    "paths": Kind((0,)), "catalog": Kind((1,)), "action": Kind((4,)), "worker": Kind((3,), lines=True), "status": Kind((2,)),
    "suggest": Kind((2,)), "agents": Kind((0,)), "agent-signed-in": Kind((1,)), "agent-sign-in": Kind((1,), lines=True),
    "agent-suggest": Kind((1,)), "agent-models": Kind((2,)), "agent-forget": Kind((2,)),
}
USERS = ("poll", "credentials", "agent", "sandbox")  # the services with jobs for the user's executor
RUNS = ("sandbox", "credentials", "credproxy")  # and for a run's


class Job:
    """A job that runs: what it prints counted, held to its timeout, and told its service `link`."""

    def __init__(self, link: "Link", start: dict, environ: dict):
        self.link, self.id, self.kind = link, start["id"], start["kind"]
        self.how = KINDS[self.kind]
        self.changed = threading.Condition()
        self.parts: collections.deque = collections.deque()  # (which, bytes) still to be told
        self.size = 0
        self.wrote = {"out": 0, "err": 0}  # by the job, or of a worker since its call began (SVC-43)
        self.over: dict | None = None  # how it ended, told last
        self.told = threading.Event()  # its end is, or never will be
        self.gone = threading.Event()  # nothing of it runs any more
        self.why: Error | None = None  # what it is killed for
        self.until = time.monotonic() + start["timeout"] if start.get("timeout") is not None else None
        self.why_then = Error("timeout", f"the job ran longer than {start.get('timeout')} s, and was killed")
        env = dict(start["env"]) if isinstance(start.get("env"), dict) else dict(environ)
        env.pop(TOKEN_VARIABLE, None)
        if environ.get("CLAUDE_SANDBOX_LOG") is not None:  # LOG-13: debug on in a service is debug on in its jobs
            env["CLAUDE_SANDBOX_LOG"] = environ["CLAUDE_SANDBOX_LOG"]
        tokens, fds = start.get("tokens") or {}, []
        if self.kind == "stage":  # its several, on a descriptor: its hooks find none in their environment (SVC-45)
            fds.append(on_a_descriptor(json.dumps(tokens).encode()))
            env[TOKENS_FD] = str(fds[0])
        elif tokens:
            [env[TOKEN_VARIABLE]] = tokens.values()
        self.input = start.get("input")
        self.control, theirs = socket.socketpair()
        try:
            self.proc = subprocess.Popen(
                [*SUPERVISOR, str(theirs.fileno()), str(LEAVES if self.kind == "stage" else 0), ",".join(map(str, fds)),
                 *COMMAND, self.kind, *start["args"]],
                env=env, cwd="/", stdin=subprocess.PIPE if self.input is not None or self.how.lines else subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, pass_fds=(theirs.fileno(), *fds), start_new_session=True)
        except BaseException:
            self.control.close()
            raise
        finally:
            theirs.close()
            for fd in fds:
                os.close(fd)
        self.lines: collections.deque = collections.deque([self.input] if self.input is not None else [])
        self.closing = self.input is not None  # its input ends once it has been written
        for work in (self._read, self._tell, *([self._write] if self.proc.stdin is not None else [])):
            threading.Thread(target=work, daemon=True, name=f"{self.kind} {self.id}").start()

    # --- what its service asks ---------------------------------------------------------------------------

    def say(self, line: str) -> None:
        with self.changed:
            self.wrote = {"out": 0, "err": 0}  # a worker's call: counted anew (SVC-43)
            self.lines.append(line + "\n")
            self.changed.notify_all()

    def end(self) -> None:
        """No longer wanted: killed; the run's job has its exit hooks run, for EXIT_HOOKS seconds (SBX-05)."""
        if self.kind != "stage":
            self.kill(Error("failed", "the job was ended"))
        elif self.until is None:
            self.until = time.monotonic() + EXIT_HOOKS
            self.why_then = Error("timeout", f"the run's exit hooks ran longer than {EXIT_HOOKS:g} s: its job was killed")

    def terminate(self) -> None:
        """The run's job to end by itself, its exit hooks run (it takes a SIGTERM so), whoever tells it."""
        self._ask(b"term\n")
        self.end()

    def kill(self, why: Error) -> None:
        if self.why is None:
            self.why = why
            self._ask(b"kill\n")

    def _ask(self, what: bytes) -> None:
        try:
            self.control.sendall(what)
        except OSError:
            pass  # its supervisor has ended: nothing of it runs

    # --- its streams ---------------------------------------------------------------------------------------

    def _write(self) -> None:
        fd = self.proc.stdin.fileno()
        try:
            while True:
                with self.changed:
                    self.changed.wait_for(lambda: self.lines or self.closing or self.over is not None)
                    if not self.lines:
                        return
                    data = self.lines.popleft().encode()
                while data:
                    data = data[os.write(fd, data):]
        except OSError:
            pass  # it reads no more
        finally:
            self.proc.stdin.close()

    def _read(self) -> None:
        """What it writes, as it comes, and how it ends; its timeout and its limits held (SVC-42, SVC-43)."""
        streams = {self.proc.stdout.fileno(): "out", self.proc.stderr.fileno(): "err", self.control.fileno(): "control"}
        said, status, drained = b"", None, None
        while streams:
            now = time.monotonic()
            if self.until is not None and now >= self.until and self.why is None:
                self.kill(self.why_then)
            ready, _, _ = select.select(list(streams), [], [], 0.1)
            read = any(streams[fd] != "control" for fd in ready)
            if drained is not None and not read and now >= drained:  # all it wrote is in; what it left may hold its streams on
                self._over(status)
                if self.gone.is_set():
                    break
            for fd in ready:
                try:
                    data = os.read(fd, PART)
                except OSError:
                    data = b""
                if not data:
                    if streams.pop(fd) == "control":
                        drained = drained or now + 1.0  # nothing of it runs: what is in its pipes is all there is
                        self.gone.set()
                    continue
                if streams[fd] == "control":
                    said += data
                    if status is None and said.startswith(b"exit ") and b"\n" in said:
                        status, drained = int(said[5:said.index(b"\n")]), now + (0.3 if self.kind == "stage" else 5.0)
                    continue
                self._wrote(streams[fd], data)
        self._over(status)
        self.gone.set()
        for stream in (self.proc.stdout, self.proc.stderr, self.control):
            stream.close()
        self.proc.wait()

    def _wrote(self, which: str, data: bytes) -> None:
        with self.changed:
            if self.over is not None:
                return
            self.wrote[which] += len(data)
            if self.wrote[which] > LIMIT:
                over = True
            else:
                over = False
                self.parts.append((which, data))
                self.size += len(data)
                while self.how.kept and not self.link.connected.is_set() and self.size > AWAY and len(self.parts) > 1:
                    self.size -= len(self.parts.popleft()[1])
            self.changed.notify_all()
        if over:
            what = "answered" if which == "out" else "wrote to its standard error"
            self.kill(Error("too_large", f"the job {what} more than {LIMIT >> 20} MiB, and was killed"))

    def _over(self, status: int | None) -> None:
        with self.changed:
            if self.over is None:
                why = self.why or (Error("failed", "the job's supervisor ended before it") if status is None else None)
                self.over = {"exit": status} if why is None else {"error": {"kind": why.kind, "message": why.message}}
                self.changed.notify_all()

    # --- its service told ------------------------------------------------------------------------------------

    def _next(self):
        """The next part to tell, joined with what follows of its stream: (which, bytes); None once there is no more."""
        with self.changed:
            self.changed.wait_for(lambda: self.parts or self.over is not None)
            if not self.parts:
                return None
            which, data = self.parts.popleft()
            while self.parts and self.parts[0][0] == which and len(data) + len(self.parts[0][1]) <= PART:
                data += self.parts.popleft()[1]
            self.size -= len(data)
            return which, data

    def _tell(self) -> None:
        line = None
        try:
            while True:
                part = self._next()
                said = {"last": True, **self.over} if part is None else {part[0]: base64.b64encode(part[1]).decode()}
                while True:
                    try:
                        line = line or self.link.client.line()
                        jobs.job(line, self.id, **said)
                        break
                    except Unreachable:
                        if line is not None:
                            line.close()
                            line = None
                        if not self.how.kept or self.link.executor.ending.is_set():  # killed with its service (JOB-08)
                            return
                        time.sleep(AGAIN)
                    except Error as e:  # the service has given the job up
                        log.debug(f"{self.link.name}: the job {self.kind} is not taken any more: {e.message}")
                        self.end()
                        return
                if part is None:
                    return
        finally:
            self.told.set()
            if line is not None:
                line.close()


def on_a_descriptor(data: bytes) -> int:
    """A descriptor to read `data` from, of memory alone."""
    fd = os.memfd_create("claude-sandbox-tokens")
    os.write(fd, data)
    os.lseek(fd, 0, os.SEEK_SET)
    return fd


class Link(threading.Thread):
    """The executor's connection to the service `name`: its jobs taken from it, again and again where it goes."""

    def __init__(self, executor: "Executor", name: str):
        super().__init__(daemon=True, name=name)
        self.executor = executor
        self.client = Client(name, executor.token, executor.environ, wait=0)
        self.connected = threading.Event()
        self.jobs: dict[str, Job] = {}
        self.lock = threading.Lock()

    def run(self) -> None:
        failing = Repeated(log, f"taking the {self.name} service's jobs")
        while not self.executor.ending.is_set():
            try:
                stream = jobs.jobs(self.client, [j.id for j in self.running() if j.how.kept])
            except Error as e:
                if e.kind == "refused" and self.executor.run is not None and self.name == "sandbox":
                    self.executor.run_over()  # the run is open there no more
                elif e.kind != "refused":  # a run's, before it is open on a service or once it has closed there
                    failing.failed(e.message, "it tries again")
            else:
                failing.succeeded("connected")
                self.connected.set()
                try:
                    for said in stream:
                        if isinstance(said, dict) and isinstance(said.get("event"), dict):
                            self.take(said["event"])
                finally:
                    self.connected.clear()
                    for job in self.running():
                        if not job.how.kept:  # JOB-08
                            job.kill(Error("failed", f"the {self.name} service went"))
            self.executor.ending.wait(AGAIN)

    def running(self) -> list[Job]:
        """Its jobs that something of still runs, or whose end it has not been told."""
        with self.lock:
            self.jobs = {i: j for i, j in self.jobs.items() if not (j.gone.is_set() and j.told.is_set())}
            return list(self.jobs.values())

    def take(self, event: dict) -> None:
        if "start" in event:
            self.start_job(event["start"])
            return
        said = event.get("say") or {"id": event.get("end")}
        job = self.jobs.get(said.get("id"))
        if job is not None:
            job.say(said["line"]) if "say" in event else job.end()

    def start_job(self, start: dict) -> None:
        kind, args = start.get("kind"), start.get("args")
        how = KINDS.get(kind)
        why = None
        if how is None:
            why = Error("bad_request", f"there is no job of the kind {kind!r}")
        elif not isinstance(args, list) or len(args) not in how.args or not all(isinstance(a, str) and "\0" not in a for a in args):
            why = Error("bad_request", f"a job of the kind {kind} takes {' or '.join(map(str, how.args))} arguments, not {args!r}"[:1000])
        elif kind == "stage" and self.executor.stage is not None:  # SBX-26
            why = Error("failed", "a job of the run is still ending")
        if why is None:
            try:
                job = Job(self, start, self.executor.environ)
            except (OSError, ValueError) as e:
                why = Error("failed", f"the job could not start: {e}")
        if why is not None:
            threading.Thread(target=self._refuse, args=(start.get("id"), why), daemon=True).start()
            return
        with self.lock:
            self.jobs[job.id] = job
        if kind == "stage":
            self.executor.stage = job

    def _refuse(self, job: str, why: Error) -> None:
        try:
            with self.client.line() as line:
                jobs.job(line, str(job), error={"kind": why.kind, "message": why.message}, last=True)
        except Error as e:
            log.debug(f"{self.name}: a job refused could not be said so: {e.message}")


class Executor:
    """The user's job executor, or, with the token of `executor@<run>`, that run's."""

    def __init__(self, token: str, environ: dict):
        self.token, self.environ = token, environ
        self.run = token.rpartition(".")[0].partition("@")[2] or None
        self.ending = threading.Event()
        self.stage: Job | None = None  # the run's job
        self.links = [Link(self, name) for name in (RUNS if self.run else USERS)]

    def run_over(self) -> None:
        """The run is open on the sandbox service no more: its job ends as it would be told to (SBX-04), with it this."""
        if self.stage is None:
            self.ending.set()
        else:
            self.stage.terminate()

    def serve(self) -> None:
        """Until it is told to end; a run's, until the run's job has ended, with everything it left (JOB-02)."""
        for link in self.links:
            link.start()
        log.info(f"takes the jobs of {f'the run {self.run}' if self.run else 'the user'}")
        while not self.ending.wait(0.1):
            if self.stage is not None and self.stage.gone.is_set():
                self.stage.told.wait(SAY_SO)
                break

    def stop(self) -> None:
        """Every job that still runs ended, with everything it started."""
        self.ending.set()
        left = [job for link in self.links for job in link.running()]
        for job in left:
            job.kill(Error("failed", "its job executor ended"))
        until = time.monotonic() + 10
        for job in left:
            job.gone.wait(max(0.0, until - time.monotonic()))


def main() -> int:
    own = own_token()
    os.environ.pop(TOKEN_VARIABLE, None)
    if own is None:
        environment.start("the job executor", log)  # JOB-04
        try:
            own = file_token("executor")
        except Error as e:  # SEC-100
            log.error(f"cannot start: {e.message}")
            return 1
    executor = Executor(own, dict(os.environ))

    def told(_signum, _frame):
        if executor.stage is not None and not executor.stage.gone.is_set():
            executor.stage.terminate()
        else:
            executor.ending.set()
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, told)
    executor.serve()
    executor.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
