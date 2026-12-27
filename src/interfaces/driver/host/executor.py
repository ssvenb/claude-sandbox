#!/usr/bin/env python3
"""The job executor (REQUIREMENTS.md › Services › Jobs, JOB-01): the one program that starts plugin and agent code
on this machine. It connects to the services that have jobs for it, takes the jobs each sends it, runs each as a
process of its own (the driver interface's job command: `views.py job KIND ARG…`) under a supervisor that ends it with
everything it started, and sends back what it prints and how it ended (JOB-05). It listens nowhere.

    executor.py          the user's, the container `user-executor` of the stack (JOB-03): its environment is the environment
                         file's over its image's (JOB-04), its token its own file's (SEC-99): the jobs without a run. It says that it is
                         ready (STK-06) by a file, there while it is connected to each service
    executor.py          a run's, the program of a container of the run's own (JOB-02, SBX-32), handed the token of `executor@<run>` and the run's plan,
                         which it lays out for its jobs: the run's job and its other jobs, until the run's job has ended

A service that goes takes its jobs along, but for the run's job and its page servers, which run on, what they print
kept for it (its last 1 MiB), until it is back (JOB-08); one that is away is tried again every half second.

    executor.py supervise CONTROL GRACE FDS COMMAND...
                         a job's supervisor (Supervisor, below), which this program starts for each job: a process of its
                         own that starts the job and is a child subreaper, so that a process the job started, though it
                         left its parent, its process group and its session, is handed to this one by the kernel, which
                         finds it and ends it (SVC-42, JOB-11). CONTROL: a socket's descriptor: `kill` ends the job and all
                         it started, `drop` too, but gives what it started LEAVES seconds after a SIGTERM (JOB-13), `term`
                         sends the job a SIGTERM; its end (the executor went) ends them too; it is told
                         `exit N` once the job itself has ended. GRACE: seconds what the job left has after a SIGTERM,
                         before its SIGKILL, once the job has ended (JOB-11: a run's job); 0: killed at once. FDS: the
                         descriptors the job inherits besides its standard ones, separated by commas. It ends once nothing of
                         the job's runs any more
"""
from __future__ import annotations

import ctypes
import os
import select
import signal
import socket
import subprocess
import sys
import time

# --- a job's supervisor (loaded first, and alone, where this program is one) ---------------------------------------

PR_SET_PDEATHSIG, PR_SET_CHILD_SUBREAPER = 1, 36  # Linux's prctl(2)
LEAVES = 5.0  # seconds what a run's job left has after a SIGTERM (JOB-11)
STUCK = 10.0  # seconds a process that does not die of a SIGKILL (another user's, one in the kernel) is waited for
LOOK = 0.02  # seconds between two looks at what is left
WOKEN = -1  # a descriptor that says that a child ended


def below() -> list[int]:
    """Every process below this one that runs, by the process table: each was started by the job, or by what it started."""
    children: dict = {}
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            with open(f"/proc/{entry}/stat", "rb") as f:
                state, parent = f.read().rsplit(b")", 1)[1].split()[:2]
        except (OSError, IndexError):
            continue
        children.setdefault(int(parent), []).append((int(entry), state))
    found, looking = [], [os.getpid()]
    while looking:
        for pid, state in children.get(looking.pop(), ()):
            looking.append(pid)
            if state not in (b"Z", b"X"):
                found.append(pid)
    return found


def send(pids, sig) -> None:
    for pid in pids:
        try:
            os.kill(pid, sig)
        except OSError:
            pass  # gone meanwhile, or not this user's to signal


class Supervisor:
    def __init__(self, control: socket.socket, grace: float):
        self.control, self.grace = control, grace
        self.job = None
        self.said = b""
        self.gone = False  # the executor: it asks nothing more

    def reap(self) -> None:
        """What ended below this process, taken note of: the job's own status told."""
        while True:
            try:
                pid, status = os.waitpid(-1, os.WNOHANG)
            except ChildProcessError:
                return
            if pid == 0:
                return
            if self.job is not None and pid == self.job.pid and self.job.returncode is None:
                self.job.returncode = os.waitstatus_to_exitcode(status)
                try:
                    self.control.sendall(f"exit {self.job.returncode}\n".encode())
                except OSError:
                    pass

    def asked(self, within: float) -> str:
        """What the executor asks next, `gone` (once) where it went; "" where nothing within that many seconds."""
        if b"\n" not in self.said:
            ready, _, _ = select.select([WOKEN] if self.gone else [self.control, WOKEN], [], [], within)
            if WOKEN in ready:
                os.read(WOKEN, 1 << 10)
            if self.control in ready:
                try:
                    data = self.control.recv(1 << 10)
                except OSError:
                    data = b""
                if not data:
                    self.gone = True
                    return "gone"
                self.said += data
        if b"\n" not in self.said:
            return ""
        word, _, self.said = self.said.partition(b"\n")
        return word.decode()

    def watch(self) -> bool:
        """Until the job has ended, or is to: whether what it leaves is given its GRACE."""
        while True:
            self.reap()
            if self.job.returncode is not None:
                return self.grace > 0
            word = self.asked(60.0)
            if word == "term":
                self.job.send_signal(signal.SIGTERM)
            elif word == "drop":
                self.job.send_signal(signal.SIGKILL)
                self.grace = LEAVES
                return True
            elif word:
                return word == "gone" and self.grace > 0

    def end(self, graceful: bool) -> None:
        """Everything below this process ended."""
        until, told = time.monotonic() + self.grace, set()
        while graceful and time.monotonic() < until:
            left = below()
            if not left:
                break
            send(set(left) - told, signal.SIGTERM)
            told.update(left)
            if self.asked(LOOK) == "kill":
                break
            self.reap()
        until = time.monotonic() + STUCK
        while (left := below()) and time.monotonic() < until:
            send(left, signal.SIGKILL)
            time.sleep(LOOK)
            self.reap()
        self.reap()


def supervise(argv: list) -> int:
    global WOKEN
    control, grace, fds, command = socket.socket(fileno=int(argv[0])), float(argv[1]), argv[2], argv[3:]
    control.set_inheritable(False)
    prctl = ctypes.CDLL(None).prctl
    if prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0) != 0:
        sys.exit("the job's supervisor cannot take what it starts under it (prctl): it is not started")
    WOKEN, wake = os.pipe2(os.O_CLOEXEC | os.O_NONBLOCK)
    signal.set_wakeup_fd(wake, warn_on_full_buffer=False)
    for sig in (signal.SIGCHLD, signal.SIGTERM, signal.SIGHUP, signal.SIGINT):  # the executor's to say when: not the terminal's, nor systemd's
        signal.signal(sig, lambda *_: None)
    it = Supervisor(control, grace)
    kept = [int(fd) for fd in fds.split(",") if fd]
    dies_with_us = signal.SIGTERM if grace else signal.SIGKILL
    it.job = subprocess.Popen(command, start_new_session=True, pass_fds=kept,
                              preexec_fn=lambda: prctl(PR_SET_PDEATHSIG, int(dies_with_us), 0, 0, 0))
    null = os.open(os.devnull, os.O_RDWR)
    for fd in (0, 1, 2):  # the job's alone: they end with it
        os.dup2(null, fd)
    for fd in kept:
        os.close(fd)
    it.end(it.watch())
    return 0


if __name__ == "__main__" and sys.argv[1:2] == ["supervise"]:
    sys.exit(supervise(sys.argv[2:]))

# --- the executor --------------------------------------------------------------------------------------------------

import base64  # noqa: E402
import collections  # noqa: E402
import json  # noqa: E402
import shutil  # noqa: E402
import tempfile  # noqa: E402
import threading  # noqa: E402
from pathlib import Path  # noqa: E402
from typing import NamedTuple  # noqa: E402

if __name__ == "__main__":  # as its container runs it: the core's packages, from the same checkout
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from common.host import SANDBOX, Repeated, get_logger  # noqa: E402
from interfaces.driver.host import environment  # noqa: E402
from interfaces.service.host import jobs  # noqa: E402
from interfaces.service.host.client import TOKEN_VARIABLE, Client, Error, Unreachable, file_token, own_token  # noqa: E402

HERE = Path(__file__).resolve().parent
VENV = SANDBOX / ".venv/bin/python"  # the checkout's Python environment, where it has one: the plugins' packages
COMMAND = [str(VENV) if os.access(VENV, os.X_OK) else sys.executable, "-I", str(HERE / "views.py"), "job"]  # KIND ARG… follow
SUPERVISOR = [sys.executable, "-I", "-S", str(Path(__file__).resolve()), "supervise"]
TOKENS_FD = "SANDBOX_SERVICE_TOKENS_FD"  # where the run's job finds the descriptor its several tokens are on (SVC-45)
LIMIT = 64 << 20  # bytes a job may write to its standard output, or error (SVC-43)
PART = 512 << 10  # bytes of it sent at once: a request's line is at most 1 MiB (SVC-22), base64 included
HELD = 8 << 20  # bytes of a job's output not told yet, past which it waits to write more: a copy is passed on, never held (SVC-43)
AWAY = 1 << 20  # bytes of a kept job's output kept while its service is away (SBX-20)
EXIT_HOOKS = 60.0  # seconds a run's job has for its exit hooks once the run is over (SBX-05)
AGAIN = 0.5  # seconds between two tries to reach a service (JOB-05: at least one a second)
SAY_SO = 60.0  # seconds a run's executor goes on trying to say how its job ended

log = get_logger("job executor")


class Kind(NamedTuple):
    """What the executor knows of a kind of job: which services may send it (JOB-09), how many arguments it takes, whether it outlives its
    service's connection (JOB-08), whether it reads lines from its service (`say`), how many bytes it may write (SVC-43; none: LIMIT), and
    whether it runs in an empty directory of its own, gone with it (MIR-07)."""
    of: tuple
    args: tuple | range
    kept: bool = False
    lines: bool = False
    limit: int | None = None
    apart: bool = False


OF_A_RUN = {  # a run's executor's
    "stage": Kind(("sandbox",), (1,), kept=True), "page-command": Kind(("sandbox",), (2, 3), apart=True), "page-server": Kind(("sandbox",), (1,), kept=True),
    "mint": Kind(("credentials",), (3,)), "provide": Kind(("credentials",), (3,)), "gives": Kind(("credentials",), (2,)),
    "credential-provider": Kind(("credproxy",), (2,)),
}
OF_THE_USER = {  # the user's
    "paths": Kind(("poll",), (0,)), "catalog": Kind(("poll", "credentials"), (1,)), "action": Kind(("poll",), (4,)),
    "worker": Kind(("poll",), (3,), lines=True), "status": Kind(("poll",), (2,)), "suggest": Kind(("poll",), (2,)),
    "view-provide": Kind(("credentials",), (4,)),
    "agents": Kind(("agent",), (0,)), "agent-signed-in": Kind(("agent",), (1,)), "agent-sign-in": Kind(("agent",), (1,), lines=True),
    "agent-suggest": Kind(("agent",), (1,)), "agent-models": Kind(("agent",), (2,)), "agent-forget": Kind(("agent",), (2,)),
    "user-files": Kind(("poll", "credentials", "credproxy", "sandbox"), (0,), lines=True),
    "user-tree": Kind(("agent",), range(1, 1001), limit=4 << 30), "user-login": Kind(("agent",), (1,), lines=True),
    "plan": Kind(("sandbox",), (0,)), "settings": Kind(("sandbox",), (0,), lines=True),
}
KINDS = {**OF_A_RUN, **OF_THE_USER}
USERS = ("poll", "credentials", "credproxy", "agent", "sandbox")  # the services with jobs for the user's executor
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
        self.folder = tempfile.mkdtemp(prefix="sandbox-job-", dir="/tmp") if self.how.apart else None
        self.control, theirs = socket.socketpair()
        try:
            self.proc = subprocess.Popen(
                [*SUPERVISOR, str(theirs.fileno()), str(LEAVES if self.kind == "stage" else 0), ",".join(map(str, fds)),
                 *COMMAND, self.kind, *start["args"]],
                env=env, cwd=self.folder or "/", stdin=subprocess.PIPE if self.input is not None or self.how.lines else subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, pass_fds=(theirs.fileno(), *fds), start_new_session=True)
        except BaseException:
            self.control.close()
            self._cleared()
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

    def kill(self, why: Error, how: bytes = b"kill\n") -> None:
        if self.why is None:
            self.why = why
            self._ask(how)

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
            full = self.size > HELD and not self.how.kept and not self.told.is_set()
            ready, _, _ = select.select([fd for fd, which in streams.items() if which == "control" or not full], [], [], 0.1)
            if full and drained is not None:  # it ended, and there is more of it to read
                drained = max(drained, now + 1.0)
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
        self._cleared()
        self._over(status)
        self.gone.set()
        for stream in (self.proc.stdout, self.proc.stderr, self.control):
            stream.close()
        self.proc.wait()

    def _cleared(self) -> None:
        """Its directory gone, with whatever it left in it."""
        if self.folder is not None:
            shutil.rmtree(self.folder, ignore_errors=True)

    def _wrote(self, which: str, data: bytes) -> None:
        with self.changed:
            if self.over is not None or self.why is not None:  # it is being killed: what it still answers is no answer (SVC-43)
                return
            self.wrote[which] += len(data)
            if self.wrote[which] > (limit := self.how.limit or LIMIT):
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
            most = f"{limit >> 30} GiB" if limit >= 1 << 30 else f"{limit >> 20} MiB"
            self.kill(Error("too_large", f"the job {what} more than {most}, and was killed"))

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
        while not self.executor.ending.is_set() and not self.executor.done():
            try:
                stream = jobs.jobs(self.client, [j.id for j in self.running() if j.how.kept])
            except Error as e:
                if e.kind == "refused" and self.executor.run is not None and self.name == "sandbox":
                    self.executor.refused(e.message)
                elif e.kind != "refused":  # a run's, before it is open on a service or once it has closed there
                    failing.failed(e.message, "it tries again")
            else:
                failing.succeeded("connected")
                self.connected.set()
                try:
                    for said in stream:
                        if isinstance(said, dict) and isinstance(said.get("event"), dict):
                            self.take(said["event"])
                except Exception as e:  # noqa: BLE001 - logged; it is connected to again: no job would come from it any more
                    log.warning(f"the {self.name} service's job cannot be taken: {type(e).__name__}: {e}; it is connected to again")
                    stream.close()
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
        how = (OF_A_RUN if self.executor.run else OF_THE_USER).get(kind) if isinstance(kind, str) else None
        why = None
        if how is None or self.name not in how.of:  # JOB-09
            why = Error("bad_request", f"there is no job of the kind {kind!r}" if not isinstance(kind, str) or kind not in KINDS else
                        f"the {self.name} service has no job of the kind {kind} for {'a run' if self.executor.run else 'the user'}'s executor")
        elif not isinstance(args, list) or len(args) not in how.args or not all(isinstance(a, str) and "\0" not in a for a in args):
            takes = f"{how.args[0]} or more" if isinstance(how.args, range) else " or ".join(map(str, how.args))
            why = Error("bad_request", f"a job of the kind {kind} takes {takes} arguments, not {args!r}"[:1000])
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
        self.status = 0
        self.how = b"kill\n"  # what ends the jobs left as this process ends: `drop` once it is refused (JOB-13)
        self.stage: Job | None = None  # the run's job
        self.links = [Link(self, name) for name in (RUNS if self.run else USERS)]

    def done(self) -> bool:
        """Whether the run's job has ended, and its service knows: nothing more is asked of any."""
        return self.stage is not None and self.stage.told.is_set()

    def refused(self, why: str) -> None:
        """JOB-13: the sandbox service has the run, or its job, no more: no service is asked again, each job is killed (the
        run's without its exit hooks), and what they started ended as JOB-11 says."""
        if self.done() or self.ending.is_set():
            return
        self.status = 1
        log.error(f"the run {self.run}: the sandbox service refuses its job executor: {why}; its jobs are ended")
        self.how = b"drop\n"  # before `ending`, which has stop() end them too: whichever comes first
        self.ending.set()
        self._end_all()

    def serve(self) -> None:
        """Until it is told to end; a run's, until the run's job has ended, with everything it left (JOB-02)."""
        for link in self.links:
            link.start()
        log.info(f"takes the jobs of {f'the run {self.run}' if self.run else 'the user'}")
        ready = False
        while not self.ending.wait(0.1):
            if self.run is None and ready is not (now := all(link.connected.is_set() for link in self.links)):
                ready = environment.ready(now)
            if self.stage is not None and self.stage.gone.is_set():
                self.stage.told.wait(SAY_SO)
                break

    def stop(self) -> None:
        """Every job that still runs ended, with everything it started."""
        self.ending.set()
        self._end_all()

    def _end_all(self) -> None:
        left = [job for link in self.links for job in link.running()]
        for job in left:
            job.kill(Error("failed", "its job executor ended"), self.how)
        until = time.monotonic() + LEAVES + STUCK
        for job in left:
            job.gone.wait(max(0.0, until - time.monotonic()))


def main() -> int:
    own = own_token()
    os.environ.pop(TOKEN_VARIABLE, None)
    if own is None:
        environment.start(log)  # JOB-04
        try:
            own = file_token("executor")
        except Error as e:  # SEC-100
            log.error(f"cannot start: {e.message}")
            return 1
    else:
        from interfaces.driver.host import plan  # a run's alone: the user's executor needs none of it
        if (planned := plan.handed()) is not None:
            plan.laid_out(planned)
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
    return executor.status


if __name__ == "__main__":
    sys.exit(main())
