"""The storage port (REQUIREMENTS.md › Storage port, ARCHITECTURE.md › The storage port) as its callers use it,
for its acceptance tests: a Python module, `orchestration.host.storage`, shaped as the runtime port's is.

    Storage(service, collections, env=None)    the namespace of `service` (its name: "sandbox", "agent",
                                               "credentials", "plugin-data", "credproxy", "delegation"), its
                                               collections named: {name: (shape, parts)}, `shape` "record",
                                               "log" or "blob", `parts` how many parts a key has; `env` the
                                               environment whose HOME counts (this process's, by default)
    Storage.over(backend, service, collections, env=None)
                                               the same over the backend `src/storage/<backend>.py`: the
                                               contract test's alone (STO-13), no service's (STO-03)
    .ask(op, args)                             an operation of the vocabulary with its fields, a dict:
                                               collection, key and under (lists of texts), value, expect (a
                                               version; None: that there is no such record yet), data (bytes),
                                               limit, start, most

    its answers     {"value", "version"} · a version (a text) · True/False · [{"key", "value", "version"} |
                    {"key", "error": {"kind", "message"}}, …] · a position (an int) · {"start", "data", "end"}
                    · bytes · None for none
    its refusals    an exception with .kind (refused, conflict, too_large, failed) and .message, as the
                    runtime port's PortError has them

`Store` asks it in this process, `Worker` in a process of its own (this file, run as a program), told what to
do in JSON lines (bytes as {"b64": …}), for what several processes do at once, a process killed, one that
cannot write more, and one whose umask and diagnostics are another's."""
from __future__ import annotations

import base64
import functools
import importlib
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

SRC = Path(__file__).resolve().parents[3]
STATE = ".local/state/claude-sandbox"
MIB = 1024 * 1024
KINDS = {"refused", "conflict", "too_large", "failed"}
# The collections these tests use, of a service whose table in ARCHITECTURE.md has none of these names.
SERVICE = "agent"
COLLECTIONS = {"things": ("record", 1), "pairs": ("record", 2), "lines": ("log", 1), "duos": ("log", 2), "wholes": ("blob", 1)}


def opened(service: str, collections: dict, env, backend: str | None = None):
    """The port, opened; AssertionError where the checkout has none."""
    if str(SRC) not in sys.path:
        sys.path.insert(0, str(SRC))
    assert (SRC / "orchestration/host/storage.py").is_file(), "STO-01: there is no storage port: src/orchestration/host/storage.py is missing"
    Storage = importlib.import_module("orchestration.host.storage").Storage
    collections = {name: (shape, parts) for name, (shape, parts) in collections.items()}
    return Storage(service, collections, env) if backend is None else Storage.over(backend, service, collections, env)


class Store:
    """The namespace of `service` in HOME `home`: `.ok(op, …)` an operation's answer, `.error(op, …)` its refusal,
    {"kind", "message"}. `backend`: over that one (the contract test), else over the port's own choice."""

    def __init__(self, home, service: str = SERVICE, collections: dict | None = None, backend: str | None = None):
        self.home, self.service, self.collections, self.backend = Path(home), service, dict(collections or COLLECTIONS), backend
        self.env = {**os.environ, "HOME": str(home)}
        self.workers: list[Worker] = []

    @functools.cached_property
    def port(self):
        """Opened at the first use, in the test's body: a checkout without a port fails there, in no fixture."""
        return opened(self.service, self.collections, self.env, self.backend)

    def ok(self, op: str, **fields):
        return self.port.ask(op, fields)

    def error(self, op: str, **fields) -> dict:
        try:
            said = self.port.ask(op, fields)
        except Exception as e:  # noqa: BLE001 - which it is, the assertions say
            return refusal(e, op)
        raise AssertionError(f"{op} was answered {str(said)[:300]!r}, not refused")

    def worker(self, **env) -> "Worker":
        """A process of its own on the same namespace (`env`: more of its environment)."""
        assert self.port is not None  # in this process first: what is wrong with it is said here
        self.workers.append(Worker(self, env))
        return self.workers[-1]

    def close(self) -> None:
        for w in self.workers:
            w.close()


def refusal(e: Exception, op: str) -> dict:
    kind, message = getattr(e, "kind", None), getattr(e, "message", None)
    assert kind in KINDS, f"STO-01: {op} raised {type(e).__name__} ({str(e)[:300]}), of none of the port's kinds {sorted(KINDS)}"
    assert isinstance(message, str) and message.strip(), f"STO-01: {op}: its refusal has no message"
    return {"kind": kind, "message": message}


def packed(value):
    if isinstance(value, bytes):
        return {"b64": base64.b64encode(value).decode()}
    if isinstance(value, dict):
        return {k: packed(v) for k, v in value.items()}
    return [packed(v) for v in value] if isinstance(value, (list, tuple)) else value


def unpacked(value):
    if isinstance(value, dict):
        return base64.b64decode(value["b64"]) if set(value) == {"b64"} else {k: unpacked(v) for k, v in value.items()}
    return [unpacked(v) for v in value] if isinstance(value, list) else value


class Worker:
    """A process that asks the port. `.tell(…)` hands it a job (JOBS) without waiting; `.next()` is the next
    line it says; `.ask(op, **fields)` one operation's {"ok"} or {"error"}."""

    def __init__(self, store: Store, env: dict):
        spec = {"service": store.service, "collections": store.collections, "backend": store.backend}
        self.proc = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), json.dumps(spec)], text=True,
                                     env={**os.environ, "HOME": str(store.home), **env}, stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.noise: list[str] = []
        self.reader = threading.Thread(target=lambda: self.noise.extend(self.proc.stderr), daemon=True)
        self.reader.start()
        self.guard = threading.Timer(300, self.proc.kill)  # a port that never answers fails the test, not the job
        self.guard.daemon = True
        self.guard.start()
        assert self.next() == "up", f"the worker did not start:\n{self.said()}"

    def tell(self, job: str, **given) -> None:
        self.proc.stdin.write(json.dumps({"job": job, **packed(given)}) + "\n")
        self.proc.stdin.flush()

    def next(self):
        """The next thing it says; None once it has ended."""
        line = self.proc.stdout.readline()
        return unpacked(json.loads(line)) if line.endswith("\n") else None

    def rest(self) -> list:
        """What it says until its job is done, or it has ended."""
        said = []
        while (line := self.next()) not in ("done", None):
            said.append(line)
        return said

    def ask(self, op: str, **fields) -> dict:
        self.tell("ask", op=op, args=fields)
        said = self.next()
        assert isinstance(said, dict), f"the worker ended over {op}:\n{self.said()}"
        return said

    def kill(self) -> None:
        self.proc.kill()

    def said(self) -> str:
        """What it wrote on its standard error, its diagnostics."""
        if self.proc.poll() is not None:
            self.reader.join(10)
        return "".join(self.noise)

    def close(self) -> str:
        """The process ended, and what it said on its standard error."""
        if self.proc.poll() is None:
            try:
                self.proc.stdin.close()
                self.proc.wait(30)
            except (subprocess.TimeoutExpired, OSError):
                self.proc.kill()
                self.proc.wait()
        self.guard.cancel()
        self.reader.join(10)
        self.proc.stdout.close()
        return "".join(self.noise)


# --- the process ------------------------------------------------------------------------------------------

def numbered(i: int, size: int) -> str:
    """The i-th text of a series, whole only where each of its 10 characters' lines says i."""
    return f"{i:09d}\n" * (size // 10)


def say(value) -> None:
    sys.stdout.write(json.dumps(packed(value)) + "\n")
    sys.stdout.flush()


def answer(port, op: str, args: dict) -> dict:
    try:
        return {"ok": port.ask(op, args)}
    except Exception as e:  # noqa: BLE001 - told apart by the test
        if getattr(e, "kind", None) in KINDS:
            return {"error": {"kind": e.kind, "message": e.message}}
        return {"error": {"kind": None, "message": f"{type(e).__name__}: {e}"}}


def puts(port, op, args, field, size, first, count, text=False):
    """The texts numbered from `first` put one after another, each number said once its put is answered."""
    for i in range(first, first + count):
        value = numbered(i, size)
        said = answer(port, op, {**args, field: value if text else value.encode()})
        say({"i": i, **said})
    say("done")


def appends(port, args, tag, count, sizes):
    """Texts `<tag><i>:xxx…>` appended one after another, each answer said."""
    for i in range(count):
        data = f"<{tag}{i}:{'x' * sizes[i % len(sizes)]}>".encode()
        say({"data": data, **answer(port, "log.append", {**args, "data": data})})
    say("done")


def counts(port, args, times):
    """1 added to a record `times` times, read and put by its version, over again on a conflict."""
    for _ in range(times):
        while True:
            read = port.ask("record.get", args)
            said = answer(port, "record.put", {**args, "value": read["value"] + 1, "expect": read["version"]})
            if "ok" in said:
                break
            if said["error"]["kind"] != "conflict":
                say(said)
                return say("done")
    say("done")


def starve(port, size):
    """From here on this process writes no file beyond `size` bytes (EFBIG): a disk that is full."""
    import resource
    resource.setrlimit(resource.RLIMIT_FSIZE, (size, resource.getrlimit(resource.RLIMIT_FSIZE)[1]))
    say("done")


JOBS = {"ask": lambda port, op, args: say(answer(port, op, args)), "puts": puts, "appends": appends, "counts": counts,
        "starve": starve, "umask": lambda port, mask: say({"was": os.umask(mask)})}


def main() -> None:
    sys.path.insert(0, str(SRC))
    spec = json.loads(sys.argv[1])
    port = opened(spec["service"], spec["collections"], None, spec["backend"])
    say("up")
    for line in sys.stdin:
        job = unpacked(json.loads(line))
        JOBS[job.pop("job")](port, **job)


if __name__ == "__main__":
    main()
