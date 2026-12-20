"""The service interface's job runner (REQUIREMENTS.md › Services › Jobs): plugin or agent code run
for a service, each call a process of its own, so that no service daemon imports plugin or agent
code (SVC-41, SEC-81).

    value = run(argv, env, token, timeout)     the JSON value the job printed; Error where it failed

The job is `argv` (the command the driver interface names for that kind of job, and its
arguments), run in a session of its own, in a systemd scope of its own where the user's systemd
answers (so that a stop or restart of the daemon's unit ends no job: SVC-38), with `env` (the run's
environment, or the daemon's own: SVC-44) and the caller's `token` in SANDBOX_SERVICE_TOKEN, never on
its command line (SVC-32, SVC-45). It answers by printing one JSON value and exiting 0; otherwise the
call fails with the first line of what it wrote to its standard error (SVC-46). Past its timeout
(SVC-42), or past 64 MiB of answer or of standard error (SVC-43), it is killed with every process it
started.
"""
from __future__ import annotations

import json
import os
import secrets
import select
import selectors
import shutil
import signal
import subprocess
import threading
import time
from pathlib import Path

from .. import wire
from ..wire import Error

LIMIT = 64 * 1024 * 1024  # bytes of answer, or of standard error, a job may write (SVC-43)
FIRST_LINE = 2000  # characters of a failed job's first line of standard error kept for its message
GRACE = 1.0  # seconds a job that exited has for what it started to let go of its pipes
BUS = ("XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS")  # what systemd-run needs to reach the user's systemd

_scopes: dict = {}
_scopes_lock = threading.Lock()


def bus(environ=None) -> dict:
    """What systemd-run and systemctl need to reach the user's systemd: the environment's
    XDG_RUNTIME_DIR and DBUS_SESSION_BUS_ADDRESS, the runtime directory /run/user/<uid> where the
    environment names none (a daemon started without a login's variables) and that is there."""
    environ = os.environ if environ is None else environ
    found = {name: environ[name] for name in BUS if environ.get(name)}
    if "XDG_RUNTIME_DIR" not in found:
        runtime = f"/run/user/{os.getuid()}"
        if os.path.isdir(runtime):
            found["XDG_RUNTIME_DIR"] = runtime
    return found


def scopes(environ=None) -> list[str] | None:
    """systemd-run's words that start a command in a scope of its own of the user's systemd, where
    that answers (asked once); None where it does not (a container, CI without a user manager)."""
    environ = os.environ if environ is None else environ
    with _scopes_lock:
        if "words" not in _scopes:
            found = shutil.which("systemd-run", path=environ.get("PATH"))
            words = None
            if found:
                try:
                    done = subprocess.run([found, "--user", "--scope", "--quiet", "--collect", "--", "true"],
                                          env={**environ, **bus(environ)}, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                          stderr=subprocess.DEVNULL, timeout=15)
                    if done.returncode == 0:
                        words = [found, "--user", "--scope", "--quiet", "--collect"]
                except (OSError, subprocess.TimeoutExpired):
                    pass
            _scopes["words"] = words
        return _scopes["words"]


def _processes() -> list[tuple[int, int, int, int]]:
    """Every process: (pid, parent, group, session)."""
    found = []
    for stat in Path("/proc").glob("[0-9]*/stat"):
        try:
            fields = stat.read_text().rsplit(")", 1)[1].split()
            found.append((int(stat.parent.name), int(fields[1]), int(fields[2]), int(fields[3])))
        except (OSError, IndexError, ValueError):
            continue
    return found


def kill(pid: int, unit: str | None = None, environ=None) -> None:
    """The job and every process it started: its process group, its session, its descendants, and
    its scope where it has one."""
    for _ in range(5):
        table = _processes()
        doomed = {pid}
        grew = True
        while grew:
            grew = False
            for p, parent, group, session in table:
                if p not in doomed and (parent in doomed or group == pid or session == pid):
                    doomed.add(p)
                    grew = True
        for p in doomed:
            try:
                os.kill(p, signal.SIGKILL)
            except OSError:
                pass
        if len(doomed) == 1:
            break
    try:
        os.killpg(pid, signal.SIGKILL)
    except OSError:
        pass
    if unit is not None:
        systemctl = shutil.which("systemctl", path=(environ or os.environ).get("PATH"))
        if systemctl:
            subprocess.run([systemctl, "--user", "kill", "--signal=SIGKILL", unit], env={**(environ or os.environ), **bus(environ)},
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15,
                           check=False)


def handed_log(job_env: dict, environ) -> None:
    """LOG-13: the daemon's own CLAUDE_SANDBOX_LOG, where it has one, handed its job (debug on in a
    service is debug on in its jobs)."""
    if environ.get("CLAUDE_SANDBOX_LOG") is not None:
        job_env["CLAUDE_SANDBOX_LOG"] = environ["CLAUDE_SANDBOX_LOG"]


def first_line(text: bytes) -> str:
    for line in text.decode("utf-8", "replace").splitlines():
        if line.strip():
            return line.strip()[:FIRST_LINE]
    return ""


class Failed(Error):
    """A job that failed saying why: its message, for the user (CPX-06)."""


def run(argv: list[str], env: dict, token: str | None, timeout: float, environ=None, said: list | None = None):
    """Job `argv` with `env` and `token`, held to `timeout` seconds: the JSON value it printed. What
    it wrote to its standard error (its first 64 KiB) is added to `said`, where given: a warning
    its caller may pass on."""
    environ = os.environ if environ is None else environ
    job_env = {**env}
    if token is not None:
        job_env[wire.TOKEN_VARIABLE] = token
    else:
        job_env.pop(wire.TOKEN_VARIABLE, None)
    handed_log(job_env, environ)
    words = scopes(environ)
    unit = None
    command = list(argv)
    if words:
        unit = f"claude-sandbox-job-{secrets.token_hex(6)}.scope"
        command = [*words, f"--unit={unit}", "--", *argv]
        for name, value in bus(environ).items():  # systemd-run's, to reach the user's systemd: the run's own where it has them
            job_env.setdefault(name, value)
    try:
        proc = subprocess.Popen(command, env=job_env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, start_new_session=True, cwd="/")
    except OSError as e:
        raise Error("failed", f"the job could not start: {e.strerror or e}") from None
    out, err, sizes = bytearray(), bytearray(), {"out": 0, "err": 0}
    deadline = time.monotonic() + timeout
    selector = selectors.DefaultSelector()
    selector.register(proc.stdout, selectors.EVENT_READ, "out")
    selector.register(proc.stderr, selectors.EVENT_READ, "err")
    exited = None
    why = None
    try:
        while selector.get_map():
            now = time.monotonic()
            if proc.poll() is not None and exited is None:
                exited = now
            if exited is not None and now - exited > GRACE:
                break  # what it started holds its pipes: its answer is in
            if now >= deadline:
                why = Error("timeout", f"the job ran longer than {timeout:g} s, and was killed")
                break
            wait = min(deadline - now, 0.2)
            for key, _ in selector.select(wait):
                chunk = os.read(key.fileobj.fileno(), 1 << 16)
                if not chunk:
                    selector.unregister(key.fileobj)
                    continue
                sizes[key.data] += len(chunk)
                if sizes[key.data] > LIMIT:
                    what = "answered" if key.data == "out" else "wrote to its standard error"
                    why = Error("too_large", f"the job {what} more than {LIMIT // (1024 * 1024)} MiB, and was killed")
                    break
                if key.data == "out":
                    out += chunk
                elif len(err) < 1 << 16:
                    err += chunk
            if why is not None:
                break
    finally:
        selector.close()
        if why is None:
            try:
                proc.wait(timeout=GRACE)
            except subprocess.TimeoutExpired:
                why = Error("failed", "the job closed its output but did not exit")
        if why is not None:
            kill(proc.pid, unit, environ)
        proc.stdout.close()
        proc.stderr.close()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            kill(proc.pid, unit, environ)
    if said is not None and err.strip():
        said.append(bytes(err).decode("utf-8", "replace"))
    if why is not None:
        raise why
    if proc.returncode != 0:
        if first_line(err):
            raise Failed("failed", first_line(err))
        raise Error("failed", f"the job exited with status {proc.returncode}")
    try:
        return json.loads(bytes(out).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise Error("failed", first_line(err) or "the job printed no answer") from None


def start(argv: list[str], env: dict, token: str | None, stdout: int | None = None, stderr: int | None = None,
          environ=None) -> tuple[int, str | None]:
    """Job `argv` started and left to run: a run's job, which lasts as long as its run, whatever
    becomes of the daemon (SVC-38). As run() starts one (a session of its own, a systemd scope of its
    own where the user's systemd answers, `env`, `token` in SANDBOX_SERVICE_TOKEN), its standard
    output and error `stdout` and `stderr` (descriptors: the run's own) or nowhere, its standard
    input nothing. (Its pid, its scope's unit or None.) Error where it cannot start."""
    environ = os.environ if environ is None else environ
    job_env = {**env}
    if token is not None:
        job_env[wire.TOKEN_VARIABLE] = token
    else:
        job_env.pop(wire.TOKEN_VARIABLE, None)
    handed_log(job_env, environ)
    words = scopes(environ)
    unit = None
    command = list(argv)
    if words:
        unit = f"claude-sandbox-job-{secrets.token_hex(6)}.scope"
        command = [*words, f"--unit={unit}", "--", *argv]
        for name, value in bus(environ).items():
            job_env.setdefault(name, value)
    try:
        proc = subprocess.Popen(command, env=job_env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL if stdout is None else stdout,
                                stderr=subprocess.DEVNULL if stderr is None else stderr, start_new_session=True, cwd="/")
    except OSError as e:
        raise Error("failed", f"the job could not start: {e.strerror or e}") from None
    threading.Thread(target=proc.wait, daemon=True).start()  # reaped as it ends: no zombie while the daemon runs
    return proc.pid, unit


class Worker:
    """A long-lived job: a polling source's job worker (POLL-10), which runs many calls of one source
    in turn. As run() starts a job (a session of its own, a systemd scope of its own where the user's
    systemd answers, `env`, `token` in SANDBOX_SERVICE_TOKEN), it is `argv` with its standard input,
    output and error piped: it reads a call a line on its input and answers each with one JSON line on
    its output, {"ok": value} or {"error": why}, after a first line {"ready": true} once it is ready
    (or {"error": why}, and its end, where it cannot be).

        w = Worker(argv, env, token, ready)     started; Error where it did not get ready in `ready` s
        w.call(request, timeout)                its answer's value; Error where the call failed: the
                                                worker killed where it ran past `timeout` (timeout), wrote
                                                past 64 MiB to its output or standard error during the
                                                call (too_large, SVC-43: counted anew from each call) or
                                                ended (failed)
        w.stop()                                it and every process it started, killed (kill())

    One call at a time; a call that fails other than by the call's own error ends the worker."""

    def __init__(self, argv: list[str], env: dict, token: str | None, ready: float, environ=None):
        self.environ = os.environ if environ is None else environ
        job_env = {**env}
        if token is not None:
            job_env[wire.TOKEN_VARIABLE] = token
        else:
            job_env.pop(wire.TOKEN_VARIABLE, None)
        handed_log(job_env, self.environ)
        words = scopes(self.environ)
        self.unit = None
        command = list(argv)
        if words:
            self.unit = f"claude-sandbox-job-{secrets.token_hex(6)}.scope"
            command = [*words, f"--unit={self.unit}", "--", *argv]
            for name, value in bus(self.environ).items():
                job_env.setdefault(name, value)
        self.lock = threading.RLock()  # one call at a time
        self.killing = threading.Lock()
        self.dead = False      # killed, or found ended
        self.why = None        # what the standard error's reader killed it for (too_large)
        self.err_size = 0      # bytes it wrote to its standard error since its call began
        self.err = bytearray()  # their first 64 KiB
        self.exited = None     # its exit status, where it ended on its own (LOG-25)
        self.buffer = b""      # what it answered past its last line
        try:
            self.proc = subprocess.Popen(command, env=job_env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.PIPE, start_new_session=True, cwd="/")
        except OSError as e:
            raise Error("failed", f"the job worker could not start: {e.strerror or e}") from None
        self.pid = self.proc.pid
        self.stopped = threading.Event()
        self.reader = threading.Thread(target=self._read_err, daemon=True)
        self.reader.start()
        try:
            said = self._answer(time.monotonic() + ready, f"get ready within {ready:g} s")
        except Error:
            self.stop()
            raise
        if said != {"ready": True}:
            self.stop()
            raise Error("failed", str(said.get("error")) if isinstance(said, dict) and "error" in said
                        else "the job worker said no ready")

    @property
    def alive(self) -> bool:
        return not self.dead and self.proc.poll() is None

    def _read_err(self) -> None:
        """Its standard error, read as it comes (it never blocks on a full pipe), counted for the
        call it is in (SVC-43); the pipe closed here, once the worker is stopped or it ends."""
        fd = self.proc.stderr.fileno()
        try:
            while not self.stopped.is_set():
                ready, _, _ = select.select([fd], [], [], 0.5)
                if not ready:
                    continue
                chunk = os.read(fd, 1 << 16)
                if not chunk:
                    break
                with self.killing:
                    self.err_size += len(chunk)
                    if len(self.err) < 1 << 16:
                        self.err += chunk
                    over = self.err_size > LIMIT and self.why is None
                    if over:
                        self.why = Error("too_large", f"the job worker wrote to its standard error more than "
                                                      f"{LIMIT // (1024 * 1024)} MiB in one call, and was killed")
                if over:
                    self.kill()
        except (OSError, ValueError):
            pass
        finally:
            self.proc.stderr.close()

    def _answer(self, deadline: float, what: str):
        """Its next line's value, read by `deadline` and at most 64 MiB: Error otherwise (it killed)."""
        out = self.proc.stdout.fileno()
        data = self.buffer
        while b"\n" not in data:
            now = time.monotonic()
            if self.why is not None:
                raise self.why
            if now >= deadline:
                self.kill()
                raise Error("timeout", f"the job worker did not {what}, and was killed")
            ready, _, _ = select.select([out], [], [], min(deadline - now, 0.2))
            if not ready:
                continue
            chunk = os.read(out, 1 << 16)
            if not chunk:
                if not self.dead:  # it ended on its own: its status, for whoever logs it (LOG-25)
                    try:
                        self.exited = self.proc.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        pass
                self.kill()
                if self.why is not None:
                    raise self.why
                raise Error("failed", first_line(bytes(self.err)) or f"the job worker ended before it could {what}")
            data += chunk
            if len(data) > LIMIT + 1:
                self.kill()
                raise Error("too_large", f"the job worker answered more than {LIMIT // (1024 * 1024)} MiB, and was killed")
        line, _, self.buffer = data.partition(b"\n")
        try:
            return json.loads(line.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            self.kill()
            raise Error("failed", "the job worker answered what is not JSON") from None

    def call(self, request, timeout: float):
        """One call: `request` sent as a line, its answer's value (see the class)."""
        with self.lock:
            if not self.alive:
                raise Error("failed", "the job worker has ended")
            with self.killing:
                self.err_size, self.err = 0, bytearray()  # SVC-43: counted anew from each call
            try:
                self.proc.stdin.write(json.dumps(request).encode() + b"\n")
                self.proc.stdin.flush()
            except (OSError, ValueError):
                self.kill()
                raise Error("failed", first_line(bytes(self.err)) or "the job worker ended") from None
            said = self._answer(time.monotonic() + timeout, f"answer within {timeout:g} s")
            if isinstance(said, dict) and "ok" in said:
                return said["ok"]
            if isinstance(said, dict) and "error" in said:
                raise Error("failed", str(said["error"]))
            self.kill()
            raise Error("failed", "the job worker answered no verdict")

    def kill(self) -> None:
        """It and every process it started, killed (once)."""
        with self.killing:
            if self.dead:
                return
            self.dead = True
        kill(self.pid, self.unit, self.environ)

    def stop(self) -> None:
        """It and every process it started, killed; its pipes closed once no call reads them."""
        self.kill()
        self.stopped.set()
        with self.lock:
            for pipe in (self.proc.stdin, self.proc.stdout):
                try:
                    pipe.close()
                except OSError:
                    pass
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass
        self.reader.join(5)
