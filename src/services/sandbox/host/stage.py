"""A host stage as a process: one bash running a stage script, which lives as long as the run does.

Whoever composes a run (the driver interface, layer 5) names the script; this service holds the
process, reads what it reports and does what it asks. The script is sourced with spec.sh's
helpers, which write the report (files in a directory: NUL-separated lists `spec`, `build`, `env`)
and talk with this side in records (spec.sh says how): the stage's `ok` once it is done, and on
the way its `callback`s, each the Python this side was handed or registered under that id. A callback runs here, in this process, and may ask the
stage's shell for what its helpers do meanwhile (call, get, out), so that whatever it hands the
sandbox is in the stage's one spec: a run's plugin.py hooks run so, all of the run's together, in
the run's own process (SEC-29).

For a run, that bash outlives the stage: what was registered with `on_exit` (and whatever a stage
left running: a credentials refresher, a proxy) must last as long as the container does. It does
what this side asks until finish(), which has it run the exit hooks (their Python ones here) and
go; this process dying, for any reason, lets it run them too, all but the Python ones: on a
SIGKILL of this process no Python exit hook runs, so a plugin's is best-effort and what it would
clean up must be bounded or expire by itself (PLG-20's note).
"""
from __future__ import annotations

import os
import select
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from common.host import SANDBOX, Die

# What bash itself puts in its environment, not anything a plugin exported.
SHELL_NOISE = {"_", "SHLVL", "PWD", "OLDPWD"}


@dataclass
class Report:
    files: dict = field(default_factory=dict)   # everything the stage wrote, by file name

    def _list(self, name: str) -> list[str]:
        data = self.files.get(name, b"").decode("utf-8", "surrogateescape")
        return data.split("\0")[:-1] if data else []

    @property
    def spec(self) -> list[str]:
        """What the stage hands the sandbox (spec.sh's SANDBOX_SPEC)."""
        return self._list("spec")

    @property
    def build(self) -> list[str]:
        """Its build args (BUILD_ARGS)."""
        return self._list("build")

    @property
    def env(self) -> dict:
        """Its exported environment, for docker build and run."""
        pairs = (item.split("=", 1) for item in self._list("env") if "=" in item)
        return {k: v for k, v in pairs if k not in SHELL_NOISE}


def with_python(env: dict) -> dict:
    """`env` with this Python first on PATH: the stages' python3 is this one, in the checkout's uv
    environment, with its packages."""
    path = os.pathsep.join(filter(None, [str(Path(sys.executable).parent), env.get("PATH")]))
    return {**env, "PATH": path}


class Stage:
    """One bash running `script` with `args` (its mode first: `host`), until it says it is
    done. `callbacks`: the Python it may ask for by id, each called with this Stage and the
    callback's arguments; what one returns (a list of strings, or None) is its answer, what it
    raises the stage's refusal, with the exception's message. `stdout` and `stderr`: where what it
    says goes (this process's own by default)."""

    def __init__(self, script, *args: str, env: dict, stdout=None, stderr=None, callbacks: dict | None = None):
        self.callbacks = dict(callbacks or {})
        self._exits: dict[str, object] = {}  # the exit hooks registered here and not yet run
        self._ids = 0
        self._buffer = b""
        self._finished = False
        self._closed = False  # finish() closed the pipes: their fd numbers may be another file's now
        self._cut = False  # a record was cut short: the pipe the stage is written on is closed
        self._dir = tempfile.mkdtemp(prefix="sandbox-stage-")
        command_r, command_w = os.pipe()
        report_r, report_w = os.pipe()
        try:
            self.proc = subprocess.Popen(["bash", str(script), *args], cwd=SANDBOX,
                                         env={**env, "SANDBOX_STAGE_REPORT_FD": str(report_w),
                                              "SANDBOX_STAGE_COMMAND_FD": str(command_r),
                                              "SANDBOX_STAGE_REPORT": self._dir},
                                         pass_fds=(report_w, command_r), stdin=subprocess.DEVNULL, stdout=stdout,
                                         stderr=stderr)
        except BaseException:
            for fd in (command_r, command_w, report_r):
                os.close(fd)
            shutil.rmtree(self._dir, ignore_errors=True)
            raise
        finally:
            os.close(report_w)
        os.close(command_r)
        os.set_blocking(command_w, False)  # see _send
        self._in, self._out = report_r, command_w
        try:
            self._serve()
            self.report = self._read()
        except BaseException:
            self.finish()
            raise

    # --- what the stage is asked ---------------------------------------------------------------

    def call(self, function: str, *args) -> None:
        """Runs one of the stage's shell functions (a helper: pass_value, workspace_mirror…) in its
        shell. Where it refuses, the stage is gone, having said why (StageFailed)."""
        self._ask("call", function, *args)

    def get(self, name: str) -> list[str]:
        """A variable of the stage's shell: an array's elements, a scalar alone, nothing if unset."""
        return self._ask("get", name)

    def out(self, function: str, *args) -> list[str]:
        """The lines one of the stage's shell functions prints."""
        return self._ask("out", function, *args)

    def callback(self, fn, *, exit: bool = False) -> str:
        """Registers `fn` (called with no arguments) for the stage to ask for by the id this
        returns (spec.sh's stage_callback_hook). An exit hook (`exit`) the stage never got to run
        is run by finish(), as the run's container is gone all the same."""
        self._ids += 1
        key = str(self._ids)
        if exit:
            self._exits[key] = fn

        def hook(_stage):
            fn()
        self.callbacks[key] = hook
        return key

    def _ask(self, *fields) -> list[str]:
        self._send(*fields)
        return self._serve()

    # --- the conversation ----------------------------------------------------------------------

    def _gone(self) -> None:
        """Refuses I/O once finish() closed the pipes: the stage is gone, and what reuses their fd
        numbers (a file an exit hook opened) is no one's to write to or read from. Nor once a record
        was cut short (_send): the stage was let go."""
        if self._closed or self._cut:
            raise StageFailed(self.proc.returncode or 1)

    def _send(self, *fields) -> None:
        """One record to the stage, whole. A record larger than the pipe holds goes out in parts,
        the stage reading between them. Where that is cut short (a signal: Ctrl-C, runs.py's
        SystemExit) after part of it went out, the rest never will: the stage, which waits for it
        (a signal of its own deferred meanwhile, spec.sh), is let go rather than left waiting while
        this side waits on it (#339). Its end of file is stage.py gone: it stops, its exit hooks run;
        what is asked of it afterwards fails (StageFailed), and finish() waits for it. The pipe is
        written without blocking, and waited on for room in select(): a signal comes there, where
        what went out is known. Not one that comes just as the first write returns (Python acts on
        it before what that wrote is counted): that is taken for nothing sent, and the stage is not
        let go. Where the stage got the signal too (Ctrl-C, the web UI's hang-up to the process
        group), spec.sh bounds how long it waits for the record's rest, and it ends; where only this
        process did (a TERM to it alone), the stage may take what is sent next (finish) for that
        rest, as it could before #339, in a window of a single write's return."""
        self._gone()
        data = [str(f) for f in fields]
        if any("\0" in f for f in data):
            raise Die("A stage takes no NUL in what it is handed.")
        record = memoryview("".join(f + "\0" for f in [str(len(data)), *data]).encode("utf-8", "surrogateescape"))
        whole = len(record)
        try:
            while record:
                try:
                    record = record[os.write(self._out, record):]
                except BlockingIOError:
                    select.select([], [self._out], [])
        except OSError:  # the stage is gone
            raise StageFailed(self.proc.wait() or 1) from None
        except BaseException:
            if 0 < len(record) < whole:
                # Closed, then marked in a finally: a second signal as the close returns still marks
                # it, and finish() does not close its number again (another file's by then).
                try:
                    os.close(self._out)
                finally:
                    self._cut = True
            raise

    def _serve(self) -> list[str]:
        """Answers the stage's callbacks until it says `ok`: what follows it."""
        while True:
            record = self._receive()
            if record[:1] == ["ok"]:
                return record[1:]
            if record[:1] != ["callback"] or len(record) < 3:
                raise Die(f"The stage said {record!r}, which stage.py does not know.")
            self._answer(record[1], record[2], record[3:])

    def _answer(self, request: str, key: str, args: list[str]) -> None:
        """Runs the callback the stage asked for and answers it, always: the stage waits for the
        answer, and a stage left waiting (in its exit hooks, say) would never end. The answer
        carries the request's number: one a signal cut short is not taken for a later one's."""
        fn = self.callbacks.get(key)
        exit_hook = self._exits.pop(key, None) is not None
        try:
            if fn is None:
                raise Die(f"The stage asked for the callback '{key}', which there is none of.")
            answer = [str(a) for a in fn(self, *args) or []]
        except BaseException as e:
            if self.proc.poll() is not None:  # it refused in a helper: it said why, and is gone
                raise StageFailed(self.proc.returncode or 1) from None
            if isinstance(e, Exception):
                if exit_hook:  # the run is over: the other exit hooks run all the same
                    print(f"⚠️  {e or type(e).__name__}", file=sys.stderr, flush=True)
                    self._send("return", request, "ok")
                else:
                    self._send("return", request, "fail", str(e) or type(e).__name__)
                return
            # A signal (the stage has it too, or finish() tells it): the stage stops, but an exit
            # hook's answer lets it run the others.
            try:
                self._send("return", request, *(["ok"] if exit_hook else ["fail", "interrupted"]))
            except StageFailed:
                pass
            raise
        self._send("return", request, "ok", *answer)

    def _receive(self) -> list[str]:
        """One record of the stage's; StageFailed once it is gone without one. Not read to EOF:
        what the stage left running (a proxy, the credentials refresher) holds the pipe open too."""
        self._gone()
        while True:
            record = self._record()
            if record is not None:
                return record
            ready, _, _ = select.select([self._in], [], [], 0.2)
            if not ready and self.proc.poll() is not None:
                ready, _, _ = select.select([self._in], [], [], 0)
                if not ready:
                    raise StageFailed(self.proc.returncode or 1)
            if ready:
                chunk = os.read(self._in, 1 << 16)
                if not chunk and self.proc.poll() is not None:
                    raise StageFailed(self.proc.returncode or 1)
                self._buffer += chunk

    def _record(self):
        """The first whole record in the buffer, taken out of it; None while there is none."""
        fields = self._buffer.split(b"\0")
        if len(fields) < 2:
            return None
        try:
            n = int(fields[0])
        except ValueError:
            raise Die(f"The stage said {self._buffer[:80]!r}, which is not a record.") from None
        if len(fields) < n + 2:
            return None
        self._buffer = b"\0".join(fields[n + 1:])
        return [f.decode("utf-8", "surrogateescape") for f in fields[1:n + 1]]

    def _read(self) -> Report:
        return Report({f.name: f.read_bytes() for f in Path(self._dir).iterdir() if f.is_file()})

    def finish(self) -> int:
        """Lets the stage go: its exit hooks run (the Python ones answered here), its refresher
        stops. Exit hooks of this side the stage never got to run (it was killed) run here. Its exit
        status."""
        if not self._finished:
            self._finished = True
            try:
                if self.proc.poll() is None:
                    try:
                        self._ask("finish")
                    except StageFailed:
                        pass  # it was ending already (a signal): its exit hooks ran on the way
            finally:
                self._closed = True
                if not self._cut:
                    os.close(self._out)
                code = self.proc.wait()
                os.close(self._in)
                shutil.rmtree(self._dir, ignore_errors=True)
                for key in list(self._exits):
                    try:
                        self._exits.pop(key)()
                    except Exception as e:  # the run is over: what is left is still tidied up
                        print(f"⚠️  {e}", file=sys.stderr, flush=True)
            return code
        return self.proc.wait()


class StageFailed(Die):
    """The stage refused (a plugin's `die`, which already said why) with this exit status."""

    def __init__(self, code: int):
        super().__init__("")
        self.code = code
