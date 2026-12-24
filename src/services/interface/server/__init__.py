"""The service interface's server half (REQUIREMENTS.md › Services): what every service daemon is
built on. A service declares its ops, each with its args (a JSON type each, required or not) and
the callers that may call it, and has `serve()` do the rest:

    service = Service("credentials")

    @service.op("put", args={"name": "string", "data": "string"}, callers=("plugin", "agent"))
    def put(call, name, data):        # call.caller: who asks (Caller); call.run: their run (Run)
        ...                           # return the result, or raise Error(kind, message)

    service.main()                    # the environment file, the directories, the key; then serves

What it does for every service:

  - starts only where the host services' environment file (SVC-07), its directory and the state
    directory above it (SVC-11) and the user's service key (SVC-30) are safe, and listens on its
    address alone (SVC-71, SVC-12), a loopback one (SEC-96) that nothing else uses (SVC-74);
  - answers a connection's requests in their order, hello first (SVC-14, SVC-15), with the proof that it
    holds the service key where one is asked for (SEC-97), ping (SVC-16), a request that is not of the
    wire's form (SVC-19), an op it has not (SVC-20) or a line longer than 1 MiB (SVC-22) with the error's kind;
  - takes a request as the caller its token names (SVC-24, SVC-25, SVC-29), whatever address it comes from
    (SEC-103), and refuses one without a token (SVC-75), a token that is not valid (SVC-28), a caller its op
    does not declare (SVC-27) and a run's or a session's caller that asks about another, or whose run is not
    open (SVC-31); a connection that brings no valid token within 10 s is ended (SEC-102);
  - keeps the runs the driver opens (open_run, hold_run, close_run, forget_run: SVC-34..SVC-37), each a record
    `runs` of the service's namespace of the storage port (`namespace`, which the service opens itself,
    naming its own collections), closing one that no connection holds open any more, and taking back, when it
    starts again, those a run's process takes hold of again. The working files it has of a run (`working`) are in a
    directory of the run's own (runs/<id>), and go as it closes.

Plugin or agent code it starts none of: jobs.py hands each such call to a job executor (SVC-41..SVC-46).
"""
from __future__ import annotations

import errno
import ipaddress
import json
import os
import shutil
import signal
import socket
import stat
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from common.host import SANDBOX, get_logger

from .. import wire
from ..wire import Error
from .jobs import Jobs

ENVIRONMENT = ".config/claude-sandbox/environment"  # the host services' environment file (INST-88)
ENVIRONMENT_NAMES = ("PATH", "SANDBOX_SETTINGS_DIR", wire.ADDRESSES, "CLAUDE_SANDBOX_LOG")
CALLERS = ("driver", "plugin", "agent", "poll", "container", "executor", "holder")  # `poll`: a plugin's or an agent's code without a run
WATCH = 0.25  # seconds between two looks at whether each open run is still held
UNHELD = 9.0  # seconds a run stays open that no connection holds (SVC-34: 8 to 10)
RESTARTED = 30.0  # seconds it does after the daemon started (SVC-37)
KNOWN = 10.0  # seconds a connection has to bring a request with a valid token (SEC-102)
IN_USE = 5.0  # seconds an address that is in use is tried for (SVC-74)
LOOK = 0.2  # seconds between two looks of a stream at whether its client or its run is gone
HELLO = {"identity": ("string", False), "nonce": ("string", False)}  # what hello takes: a proof asked for (SEC-97)
RUNS = {"runs": ("record", 1)}  # the open runs, by id, in the namespace of each service that keeps something (SVC-37)


class Refused(Exception):
    """Why a service daemon does not start (SVC-07, SVC-11, SVC-30)."""


class Ending(Error):
    """An error the connection ends with: answered, then nothing more is read from it (the polling
    service's client of another settings directory, POLL-22)."""


@dataclass
class Caller:
    """Who sends a request (SVC-25, SVC-26): its kind (of CALLERS), its identity as a refusal names
    it, and for a plugin's or an agent's code its name, for a run's caller the run, for a holder its session."""
    kind: str
    identity: str
    name: str | None = None
    run: str | None = None
    session: str | None = None


    def plugin_only(self, op: str) -> None:
        """Refused where it is an agent's code: what `poll` (code without a run) may ask of a plugin's alone."""
        if not self.identity.startswith("plugin:"):
            raise Error("refused", f"{self.identity} may not call {op}: it is a plugin's")


DRIVER = Caller("driver", "the driver")


def caller_of(identity: str) -> Caller:
    """The caller a valid token's identity names (SVC-25)."""
    m = wire.IDENTITY.fullmatch(identity)
    if m["driver"]:
        return DRIVER
    if m["code"]:
        return Caller(m["code"] if m["of"] else "poll", identity, m["name"], m["of"])
    if m["session"]:
        return Caller("holder", identity, session=m["session"])
    return Caller("container" if m["container"] else "executor", identity, run=m["container"] or m["ran"])


@dataclass
class Op:
    name: str
    fn: object
    args: dict  # name: (JSON type, required)
    callers: tuple
    stream: bool = False

    def describe(self) -> dict:
        return {"args": {a: {"type": t, "required": r} for a, (t, r) in self.args.items()},
                "stream": self.stream, "callers": list(self.callers)}


@dataclass
class Run:
    """A run open on the service (SVC-34): its id, what open_run handed (`args`), what the service keeps
    of it (`state`), its directory, and who holds it open: `holders` connections, or none until `lapse`."""
    id: str
    args: dict
    dir: Path
    state: dict = field(default_factory=dict)
    lock: threading.RLock = field(default_factory=threading.RLock)
    closed: threading.Event = field(default_factory=threading.Event)
    sockets: dict = field(default_factory=dict)  # its run sockets (SVC-39): path: listening socket
    holders: int = 0
    lapse: float = field(default_factory=lambda: time.monotonic() + UNHELD)


@dataclass
class Call:
    """One request, as an op is handed it, and of a stream its client's going (`closed`) and, where the op
    sets `said`, what its client sends after the request, each line's value handed to it (a terminal's keys)."""
    service: "Service"
    caller: Caller
    op: str
    run: Run | None = None
    closed: threading.Event | None = None  # a stream's: set once its client is gone (SVC-21)
    said: object = None
    conn: object = None  # the request's connection (a long one may look whether its client hung up)
    closing: list = field(default_factory=list)  # what is called once its connection has ended (a want's end, POLL-07)
    client: dict = field(default_factory=dict)  # what the service keeps of its connection from one request to the next


def _type_of(value) -> str:
    for name, kinds in wire.TYPES.items():
        if isinstance(value, kinds) and not (isinstance(value, bool) and name in ("integer", "number")):
            return name
    return "unknown"


def _typed(value, kind: str) -> bool:
    if isinstance(value, bool) and kind in ("integer", "number"):
        return False
    return isinstance(value, wire.TYPES[kind])


def check_args(op: Op, args: dict) -> None:
    """SVC-19: no arg the op does not take, each it requires there, each of its declared type."""
    for name in args:
        if name not in op.args:
            raise Error("bad_request", f"{op.name} takes no arg '{name}'")
    for name, (kind, required) in op.args.items():
        if name not in args:
            if required:
                raise Error("bad_request", f"{op.name} needs the arg '{name}' ({kind})")
            continue
        if not _typed(args[name], kind):
            raise Error("bad_request", f"{op.name}'s arg '{name}' is {kind}, not {_type_of(args[name])}")


def hung_up(conn) -> bool:
    """Whether the other end of a request's connection closed it: it sends nothing more before
    its answer (what a long op looks at, to end what it does for it)."""
    try:
        return conn.recv(1, socket.MSG_PEEK | socket.MSG_DONTWAIT) == b""
    except BlockingIOError:
        return False
    except OSError:
        return True


def version() -> str:
    """LOG-20: the commit of the checkout the daemon runs from (`unknown` where git cannot say)."""
    import subprocess
    try:
        done = subprocess.run(["git", "-C", str(SANDBOX), "rev-parse", "--short=12", "HEAD"], capture_output=True,
                              text=True, timeout=10, stdin=subprocess.DEVNULL)
        return done.stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


# --- the checks before it listens ----------------------------------------------------------------------

def read_environment(home: Path) -> dict:
    """The host services' environment file's names (INST-90): Refused where it is missing (INST-91),
    a link, not the user's own or writable by its group or others (INST-94)."""
    file = home / ENVIRONMENT
    try:
        fd = os.open(file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except FileNotFoundError:
        raise Refused(f"{file} is missing: run ./install.sh to write it") from None
    except OSError as e:
        if e.errno == errno.ELOOP:
            raise Refused(f"{file} is a symbolic link: remove it and run ./install.sh") from None
        raise Refused(f"{file}: {e.strerror}") from None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise Refused(f"{file} is not a regular file: remove it and run ./install.sh")
        if st.st_uid != os.geteuid():
            raise Refused(f"{file} is not yours (owner uid {st.st_uid}): remove it and run ./install.sh")
        if st.st_mode & 0o022:
            raise Refused(f"{file} is writable by others (mode {stat.S_IMODE(st.st_mode):04o}): run ./install.sh")
        with os.fdopen(os.dup(fd), "rb") as f:
            data = f.read().decode("utf-8", "surrogateescape")
    finally:
        os.close(fd)
    values = {}
    for line in data.split("\n"):
        name, eq, value = line.partition("=")
        if eq and name in ENVIRONMENT_NAMES:
            values[name] = value
    return values


def take_environment(home: Path, environ=None) -> dict:
    """SVC-07 (as INST-90): the file's PATH and settings over those inherited; a setting the file
    lacks unset."""
    environ = os.environ if environ is None else environ
    values = read_environment(home)
    for name in ENVIRONMENT_NAMES[1:]:
        if name not in values:
            environ.pop(name, None)
    environ.update(values)
    return values


def _safe_directory(path: Path, own: bool) -> None:
    """SVC-11: not a link, a directory, the user's own; the service's own (`own`) closed to its
    group and others."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        raise Refused(f"{path} is missing") from None
    if stat.S_ISLNK(st.st_mode):
        raise Refused(f"{path} is a link: remove it")
    if not stat.S_ISDIR(st.st_mode):
        raise Refused(f"{path} is not a directory: remove it")
    if st.st_uid != os.geteuid():
        raise Refused(f"{path} is not yours (owner uid {st.st_uid})")
    if own and st.st_mode & 0o077:
        raise Refused(f"{path} is open to its group or others (mode {stat.S_IMODE(st.st_mode):04o}): chmod 700 it")


def prepare_directories(home: Path, name: str) -> Path | None:
    """The state directory and the service's own in it (SVC-10), made where missing, then held to
    SVC-11: the service's directory, None for one that keeps nothing."""
    top = home / wire.STATE
    if name not in wire.DIRECTORIES:
        return None
    for parent in (home / ".local", home / ".local/state"):
        if not parent.is_symlink() and not parent.exists():
            parent.mkdir(mode=0o700, exist_ok=True)
    if not top.is_symlink() and not top.exists():
        top.mkdir(mode=0o700)
    _safe_directory(top, own=False)
    own = top / wire.DIRECTORIES[name]
    if not own.is_symlink() and not own.exists():
        own.mkdir(mode=0o700)
    _safe_directory(own, own=True)
    return own


def read_key(home: Path) -> bytes:
    """SVC-30: the user's service key, which install.sh writes."""
    try:
        return wire.secret(home / wire.STATE / wire.KEY)
    except wire.Unsafe as e:
        raise Refused(str(e)) from None


def loopback(address: wire.Address) -> list[str]:
    """SEC-96: what the address's host is or resolves to, loopback addresses alone; Refused otherwise."""
    try:
        found = list(dict.fromkeys(info[4][0] for info in socket.getaddrinfo(address.host, address.port, type=socket.SOCK_STREAM)))
    except OSError as e:
        raise Refused(f"{address} ({wire.ADDRESSES}) is no address of this machine: {e.strerror or e}") from None
    if not all(ipaddress.ip_address(ip.partition("%")[0]).is_loopback for ip in found):
        raise Refused(f"{address} ({wire.ADDRESSES}) is no loopback address: a service listens on this machine's own alone")
    return found


# --- the service ---------------------------------------------------------------------------------------

class Service:
    """A service daemon: its name (its directory's, SVC-10), its ops and its runs.

    `run_args` are what its open_run takes besides the run's id and its environment; a service
    subclasses it, or sets `opened`, `closing` and `forgetting`, to act on a run's opening (or its taking
    back after a restart: `restored`), its closing (SVC-35) and its deletion for good (SVC-36). What it keeps
    it keeps in its `namespace`, asked through `kept`; one with `has_jobs` has a job executor run them (`jobs`)."""

    def __init__(self, name: str, run_args: dict | None = None, log=None, has_jobs: bool = False):
        self.name = name
        self.log = log or get_logger("service")  # its diagnostics, named as the user knows it (LOG-08)
        self.ops: dict[str, Op] = {}
        self.runs: dict[str, Run] = {}
        self.lock = threading.RLock()
        self.leaving: dict[str, Run] = {}  # the runs nobody holds any more, until they are closed
        self.turns: dict[str, threading.RLock] = {}  # by run: held as it is opened, closed or forgotten, one after the other
        self.key = b""
        self.home = wire.home()
        self.dir: Path | None = None
        self.address: wire.Address | None = None
        self.store = None  # its namespace of the storage port, once it starts (namespace)
        self.server: socket.socket | None = None
        self.stopping = threading.Event()
        self.why = "asked to"  # why it stops (LOG-20)
        self.op("hello", args=HELLO, callers=CALLERS)(lambda call, **asked: self.hello(**asked))
        self.op("ping", callers=CALLERS)(lambda call: "pong")
        self.op("open_run", args={"run": "string", "env": "object", **(run_args or {})}, callers=("driver",))(self._open_run)
        self.op("hold_run", args={"run": "string"}, callers=("driver",), stream=True)(self._hold_run)
        self.op("close_run", args={"run": "string", "why": ("string", False)}, callers=("driver",))(self._close_run)
        self.op("forget_run", args={"run": "string"}, callers=("driver",))(self._forget_run)
        self.jobs = Jobs(self) if has_jobs else None

    # --- declaring ops ----------------------------------------------------------------------------

    def op(self, name: str, args: dict | None = None, callers=("driver",), stream: bool = False):
        """Declares op `name`: its args ({name: "type"} required, or {name: ("type", False)} not),
        the callers that may call it (of CALLERS), whether it streams. `fn(call, **args)` answers it."""
        declared = {}
        for arg, kind in (args or {}).items():
            kind, required = (kind, True) if isinstance(kind, str) else kind
            if kind not in wire.TYPES:
                raise ValueError(f"{name}: '{arg}' is of no JSON type: {kind}")
            declared[arg] = (kind, required)
        if not set(callers) <= set(CALLERS):
            raise ValueError(f"{name}: callers are of {CALLERS}, not {callers}")

        def register(fn):
            self.ops[name] = Op(name, fn, declared, tuple(c for c in CALLERS if c in callers), stream)
            return fn
        return register

    def hello(self, identity: str | None = None, nonce: str | None = None) -> dict:
        """What the service says of itself (SVC-15), with the proof a client asked for (SEC-97)."""
        said = {"service": self.name, "v": wire.VERSION, "ops": {n: op.describe() for n, op in self.ops.items()}}
        if identity is None and nonce is None:
            return said
        if identity is None or not wire.IDENTITY.fullmatch(identity) or nonce is None or not wire.NONCE.fullmatch(nonce):
            raise Error("bad_request", "hello: a proof is asked for with a caller's identity and a nonce of 64 lowercase hexadecimal digits")
        return {**said, "proof": wire.proof(self.sign(identity), self.name, nonce)}

    def sign(self, identity: str) -> str:
        """The token of a caller it hands one: a job's (SVC-45), an executor's (JOB-02), a holder's (SBX-27)."""
        return wire.sign(identity, self.key)

    # --- what it keeps (STO-01) -------------------------------------------------------------------

    def namespace(self, env: dict):
        """The service's own namespace of the storage port, for the HOME of `env`, its open runs (RUNS) and
        whatever else it keeps in it; None for a service that keeps nothing (overridden)."""
        return None

    def kept(self, op: str, /, **fields):
        """The storage port's answer to `op` in the service's namespace, or its refusal as the wire's Error:
        its kinds are the wire's too."""
        try:
            return self.store.ask(op, fields)
        except Exception as e:  # noqa: BLE001 - only the port's own refusals are turned
            if getattr(e, "kind", None) not in wire.KINDS:
                raise
            raise Error(e.kind, str(e)) from None

    # --- what a service does with its runs (overridden) -----------------------------------------

    def opened(self, run: Run, restored: bool) -> dict | None:
        """A run opened (or taken back after a restart: `restored`); what open_run answers besides its directory."""
        return None

    def closing(self, run: Run) -> None:
        """A run closes (SVC-35): what the service keeps of it, gone, but what it keeps until the run
        is deleted for good."""

    def forgetting(self, run_id: str):
        """A run is deleted for good (SVC-36): what forget_run answers."""

    def working(self, run_id: str) -> list:
        """The names in a run's directory of the service's working files, gone as the run closes (SVC-35) or is
        forgotten (SVC-36): asked of a run that is not open too, whose record may not be readable or there."""
        return []

    def run_of(self, run_id: str, op: str) -> Run | None:
        """The open run a caller's `op` is about (SVC-31), None where it is not open."""
        return self.runs.get(run_id)

    # --- the runs -----------------------------------------------------------------------------

    def turn_of(self, run_id: str) -> threading.RLock:
        with self.lock:
            return self.turns.setdefault(run_id, threading.RLock())

    def run_dir(self, run_id: str) -> Path | None:
        """The directory of the run's working files in the service's; None for a service that has none."""
        return self.dir and self.dir / "runs" / run_id

    def save(self, run: Run) -> None:
        """What the service keeps of an open run, put where a restarted daemon finds it (SVC-37)."""
        with run.lock:
            if not run.closed.is_set() and self.store is not None:
                self.kept("record.put", collection="runs", key=[run.id],
                          value={"run": run.id, "args": run.args, "state": run.state})

    def _open_run(self, call, run, env, **args):
        if not wire.RUN_ID.fullmatch(run):
            raise Error("bad_request", f"open_run: '{run}' is no run's id (letters, digits, '_' and '-')")
        if not all(isinstance(k, str) and isinstance(v, str) for k, v in env.items()):
            raise Error("bad_request", "open_run: env maps names to strings")
        with self.turn_of(run):
            with self.lock:
                open_ = self.runs.get(run)
                if open_ is not None and open_.holders:  # SVC-77
                    raise Error("conflict", f"run {run} is open already: a process holds it on the {self.name} service")
                self.runs.pop(run, None)  # none takes hold of it any more
                open_ = open_ or self.leaving.get(run)
            if open_ is not None:
                self.close(open_)
            directory = self.run_dir(run)
            if directory is not None:
                directory.mkdir(mode=0o700, parents=True, exist_ok=True)
                os.chmod(directory, 0o700)
            opened = Run(run, {"env": env, **args}, directory, lapse=float("inf"))
            with self.lock:
                self.runs[run] = opened
            try:
                said = self.opened(opened, restored=False) or {}
                self.save(opened)
            except BaseException:
                self.close(opened)
                raise
            opened.lapse = time.monotonic() + UNHELD
        self.log.info(f"run {run}: opened")  # LOG-21
        return {**({"dir": str(directory)} if directory is not None else {}), **said}

    def _hold_run(self, call, run):
        """SVC-76: the run held open for as long as the connection lasts; what it is told meanwhile: holding()."""
        with self.lock:
            found = self.runs.get(run)
            if found is None or found.closed.is_set():  # SVC-78
                raise Error("not_found", f"hold_run: run {run} is not open on the {self.name} service")
            found.holders += 1
        try:
            yield {}
            yield from self.holding(call, found)
        finally:
            with self.lock:
                found.holders -= 1
                found.lapse = time.monotonic() + UNHELD

    def holding(self, call, run: Run):
        """What a connection that holds the run is told, until it goes or the run closes (overridden)."""
        while not (self.stopping.is_set() or call.closed.is_set() or run.closed.wait(LOOK)):
            pass
        yield from ()

    def _close_run(self, call, run, why=None):
        """SVC-35; `why`: the run's start was abandoned, and why (LOG-18): logged once, here."""
        if why:
            self.log.error(f"run {run}: its start is abandoned: {why}")
        found = self.runs.get(run)
        if found is not None:
            self.close(found)
        return None

    def _forget_run(self, call, run):
        if not wire.RUN_ID.fullmatch(run):
            raise Error("bad_request", f"forget_run: '{run}' is no run's id (letters, digits, '_' and '-')")
        with self.turn_of(run):
            found = self.runs.get(run)
            if found is not None:
                self.close(found)
            left = None
            try:
                self._clear(run)  # of a run that is not open here too: one that could not be taken back
            except Error as e:
                left = e  # said once the rest is gone
            said = self.forgetting(run)
            self._leave(run)
        if left is not None:
            raise left
        return said

    def _clear(self, run_id: str) -> None:
        """The run's working files gone; Error where one is left."""
        for name in self.working(run_id):
            try:
                shutil.rmtree(self.run_dir(run_id) / name)
            except FileNotFoundError:
                pass
            except OSError as e:
                raise Error("failed", f"not everything of run {run_id} could be removed: {e.strerror}") from None

    def _leave(self, run_id: str) -> None:
        """What the service keeps of an open run gone, and the directory of its working files, once empty."""
        if self.store is not None:
            self.kept("record.remove", collection="runs", key=[run_id])
        try:
            if self.dir is not None:
                self.run_dir(run_id).rmdir()
        except OSError:
            pass  # gone already, or something of the run is kept until it is deleted for good

    def close(self, run: Run) -> None:
        """SVC-35: the run closed: its jobs, the service's own (closing), its working files, its record."""
        with self.turn_of(run.id):
            with run.lock:
                if run.closed.is_set():
                    return
                run.closed.set()
            try:
                self.closes(run)
            except Exception as e:  # noqa: BLE001 - logged, and the run closed all the same
                self.log.warning(f"run {run.id}: that it closes could not be kept: {e}; the run is closed all the same")
            with self.lock:
                for of in (self.runs, self.leaving):
                    if of.get(run.id) is run:
                        del of[run.id]
            for path in list(run.sockets):
                self.unlisten(run, path)
            for step in (lambda: self.end_jobs(run), lambda: self.closing(run), lambda: self._clear(run.id), lambda: self._leave(run.id)):
                try:
                    step()
                except Exception as e:  # noqa: BLE001 - logged, and the run closed all the same
                    self.log.warning(f"run {run.id}: closing it failed: {e}; the run is closed all the same")
        self.log.info(f"run {run.id}: closed")  # LOG-21

    def closes(self, run: Run) -> None:
        """The run is about to close: nobody was told so yet (overridden)."""

    def end_jobs(self, run: Run) -> None:
        if self.jobs is not None:
            self.jobs.close(run)

    def restore(self) -> None:
        """SVC-37: each run open when the daemon went, taken back, for its process to hold it again within 30 s."""
        if self.store is None:
            return
        until = time.monotonic() + RESTARTED
        for found in self.kept("record.list", collection="runs"):
            [run_id] = found["key"]
            try:
                if "error" in found:
                    raise ValueError(found["error"]["message"])
                saved = found["value"]
                if saved.get("closing"):  # the sandbox service's: it has closed, and its job is still ending
                    continue
                run = Run(saved["run"], saved["args"], self.run_dir(run_id), saved.get("state") or {}, lapse=until)
            except (ValueError, KeyError, TypeError, AttributeError) as e:
                why = str(e) if isinstance(e, ValueError) else "its record is not one of an open run"
                self.log.warning(f"run {run_id}: it cannot be taken back: {why}; it is left as it is")
                continue
            self.runs[run.id] = run
            try:
                self.opened(run, restored=True)
            except Exception as e:  # noqa: BLE001
                self.log.warning(f"run {run.id}: taking it back failed: {e}; the run is closed")
                self.close(run)
                continue
            self.log.info(f"run {run.id}: taken back")  # LOG-21

    def watch(self) -> None:
        """SVC-34, SVC-37: a run no connection has held open for long enough is closed; look()."""
        while not self.stopping.wait(WATCH):
            now = time.monotonic()
            with self.lock:
                lapsed = [run for run in self.runs.values() if not run.holders and now >= run.lapse]
                for run in lapsed:  # out of the open ones at once: none takes hold of it any more
                    self.leaving[run.id] = self.runs.pop(run.id)
            for run in lapsed:
                self.log.info(f"run {run.id}: no process holds it any more")
                threading.Thread(target=self.close, args=(run,), daemon=True, name=f"close {run.id}").start()
            try:
                self.look()
            except Exception as e:  # noqa: BLE001 - logged; it is looked at again
                self.log.warning(f"looking after what it has open failed: {e}; it looks again")

    def connected(self, identity: str) -> None:
        """A job executor of that identity is connected (overridden)."""

    def look(self) -> None:
        """What a service looks at every WATCH seconds."""
        if self.jobs is not None:
            self.jobs.look()

    # --- a request ------------------------------------------------------------------------------

    def caller(self, request: dict) -> Caller:
        token, op = request.get("token"), request.get("op")
        if token is None:  # SVC-75
            raise Error("refused", f"{op}: the request has no token, so it names no caller")
        identity = wire.verify(token, self.key)
        if identity is None:
            raise Error("refused", f"{op}: the token is not valid")
        return caller_of(identity)

    def handle(self, request, helloed: bool, on_run: str | None = None, known=lambda: None):
        """One request's op, its call and its args, or the Error it is answered with. `on_run`: the run whose
        run socket it came on (SVC-26: its caller is that run's container, whatever token it carries);
        `known`, called once the request has shown a valid token."""
        if not isinstance(request, dict):
            raise Error("bad_request", "a request is one JSON object: {\"v\":1,\"op\":…,\"args\":{…}}")
        if request.get("v") != wire.VERSION or isinstance(request.get("v"), bool):
            raise Error("bad_request", f"the wire's version is {wire.VERSION}, not {json.dumps(request.get('v'))}")
        op_name, args = request.get("op"), request.get("args", {})
        if not isinstance(op_name, str) or not op_name:
            raise Error("bad_request", "a request names its op (\"op\": a string)")
        if not isinstance(args, dict):
            raise Error("bad_request", f"{op_name}: args is an object, not {_type_of(args)}")
        if "token" in request and not isinstance(request["token"], str):
            raise Error("bad_request", f"{op_name}: a token is a string")
        unknown = set(request) - {"v", "op", "args", "token"}
        if unknown:
            raise Error("bad_request", f"{op_name}: a request has no {', '.join(sorted(unknown))}")
        if not helloed and op_name != "hello":
            raise Error("bad_request", f"a connection's first request is hello, not {op_name}")
        op = self.ops.get(op_name)
        if op is None:
            raise Error("unknown_op", f"the {self.name} service has no op '{op_name}'")
        if op_name in ("hello", "ping"):  # whoever asks: no caller of its own to be (SVC-15, SVC-16)
            check_args(op, args)
            return op, Call(self, DRIVER, op_name), args
        if on_run is not None:
            caller = Caller("container", f"container@{on_run}", None, on_run)
        else:
            caller = self.caller(request)
            known()
        if caller.kind not in op.callers:
            raise Error("refused", f"{caller.identity} may not call {op_name}")
        check_args(op, args)
        for named, its in (("run", caller.run), ("session", caller.session)):  # SVC-31
            if its is not None and isinstance(args.get(named), str) and args[named] != its:
                raise Error("refused", f"{caller.identity} may not call {op_name} about {named} {args[named]}")
        run = None
        # What an executor says of a job it was handed is taken until the job has ended, its run closed or not (JOB-05).
        if caller.run is not None and not (caller.kind == "executor" and op_name == "job"):
            run = self.run_of(caller.run, op_name)
            if run is None:
                raise Error("refused", f"{caller.identity} may not call {op_name}: its run is not open on the {self.name} service")
        return op, Call(self, caller, op_name, run), args

    def connection(self, conn: socket.socket, on_run: str | None = None) -> None:
        """A connection's requests, answered one at a time, in their order (SVC-14); on a run socket
        (`on_run`: its run's id), each as that run's container's (SVC-26). One at the service's address that has
        brought no valid token by KNOWN seconds is ended (SEC-102)."""
        reader = wire.Lines(conn)
        known = threading.Event()
        if on_run is None:
            threading.Thread(target=self._unknown, args=(conn, known), daemon=True).start()
        helloed = False
        closing: list = []  # what the ops asked to be called once the connection ends (Call.closing)
        client: dict = {}
        try:
            while not self.stopping.is_set():
                line = reader.readline(wire.MAX_LINE + 2)
                if not line:
                    return
                if not line.endswith(b"\n") and len(line) > wire.MAX_LINE:
                    self._send(conn, Error("too_large", f"a request is a line of at most {wire.MAX_LINE} bytes").answer())
                    self._end(conn, reader)
                    return
                call = None
                ending = False
                try:
                    try:
                        request = wire.decode(line)
                    except (ValueError, UnicodeDecodeError):
                        raise Error("bad_request", "a request is one line of JSON in UTF-8") from None
                    op, call, args = self.handle(request, helloed, on_run, known.set)
                    call.conn, call.closing, call.client = conn, closing, client
                    if op.stream:
                        self._stream(conn, reader, op, call, args)
                        return
                    result = op.fn(call, **args)
                    if op.name == "hello":
                        helloed = True
                    answer = {"ok": result}
                except Error as e:
                    answer, ending = e.answer(), isinstance(e, Ending)
                except Exception as e:  # noqa: BLE001 - whatever it was, the client hears of it
                    self.log.debug(f"{getattr(call, 'op', '?')} failed", exc_info=True)  # LOG-06: a stack trace at debug alone
                    answer = Error("failed", f"{type(e).__name__}: {e}").answer()
                self._send(conn, answer)
                if ending:
                    return
        except OSError:
            return
        finally:
            known.set()  # nobody waits for its token any more
            for fn in closing:
                try:
                    fn()
                except Exception as e:  # noqa: BLE001 - logged; the others are called all the same
                    self.log.warning(f"what a connection's end calls failed: {e}; the others are called all the same")
            try:
                conn.shutdown(socket.SHUT_WR)  # seen at once: a stream's hangup() may still read from it, which keeps it open
            except OSError:
                pass
            conn.close()

    @staticmethod
    def _unknown(conn, known: threading.Event) -> None:
        if not known.wait(KNOWN):
            try:
                conn.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def _stream(self, conn, reader, op: Op, call: Call, args: dict) -> None:
        """SVC-17, SVC-21: {"ok": snapshot}, an {"event"} a change, {"end": true}; the client gone,
        the stream ends (call.closed), and what the op kept for it goes with its generator. A daemon that
        stops says no end: the stream has not ended, the service has."""
        call.closed, call.conn = threading.Event(), conn

        def hangup():
            """What the client sends after its request, each line handed to the op's `said` (where
            it set one; dropped otherwise), until it hangs up."""
            try:
                while line := reader.readline(wire.MAX_LINE + 2):
                    said = call.said
                    if callable(said) and line.endswith(b"\n"):
                        try:
                            said(wire.decode(line))
                        except Exception:  # noqa: BLE001 - a line it cannot take is dropped
                            pass
            except OSError:
                pass
            call.closed.set()
        events = op.fn(call, **args)
        try:
            try:
                first = next(events)
            finally:  # what it sets for its client's lines is set by now
                threading.Thread(target=hangup, daemon=True).start()
            self._send(conn, {"ok": first})
            for event in events:
                if call.closed.is_set():
                    return
                self._send(conn, {"event": event})
            if not call.closed.is_set() and not self.stopping.is_set():  # a client gone is sent nothing more
                self._send(conn, {"end": True})
        except Error as e:
            self._send(conn, e.answer())
        finally:
            events.close()

    @staticmethod
    def _send(conn, value) -> None:
        conn.sendall(wire.encode(value))

    @staticmethod
    def _end(conn, reader) -> None:
        """SVC-22: the connection ended: nothing more sent, what the client still sends read away
        (a little while) so that the answer reaches it."""
        try:
            conn.shutdown(socket.SHUT_WR)
            conn.settimeout(2)
            budget = 64 * wire.MAX_LINE
            while budget > 0:
                chunk = reader.read1(1 << 16)
                if not chunk:
                    break
                budget -= len(chunk)
        except OSError:
            pass

    # --- a run's sockets (SVC-26, SVC-39) ------------------------------------------------------------

    def listen(self, run: Run, folder: Path, name: str) -> Path:
        """A run socket: `name` (0600) in `folder`, a directory of the run's own in the service's (made
        0700 where missing), whose every request is taken as the run's container's (container@<run>,
        SVC-26), until unlisten() or the run's close (SVC-35). One of that name there before (a
        restart's) is replaced. Its path."""
        folder.mkdir(mode=0o700, exist_ok=True)
        os.chmod(folder, 0o700)
        path = folder / name
        self.unlisten(run, path)
        fd = os.open(folder, os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            try:
                os.unlink(name, dir_fd=fd)
            except FileNotFoundError:
                pass
            server = socket.socket(socket.AF_UNIX)
            old = os.umask(0o177)
            try:
                server.bind(f"/proc/self/fd/{fd}/{name}")  # a path in an AF_UNIX address is at most 108 bytes
            finally:
                os.umask(old)
            server.listen(16)
        finally:
            os.close(fd)
        with run.lock:
            if run.closed.is_set():
                server.close()
                path.unlink(missing_ok=True)
                raise Error("conflict", f"run {run.id} is closed")
            run.sockets[path] = server

        def accept():
            while True:
                try:
                    conn, _ = server.accept()
                except OSError:
                    return  # closed: unlisten()
                threading.Thread(target=self.connection, args=(conn, run.id), daemon=True).start()
        threading.Thread(target=accept, daemon=True, name=f"run {run.id}").start()
        return path

    def unlisten(self, run: Run, path: Path) -> None:
        """The run socket at `path` closed and its file gone."""
        with run.lock:
            server = run.sockets.pop(path, None)
        if server is None:
            return
        try:
            server.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        server.close()
        try:
            path.unlink()
        except OSError:
            pass

    # --- the daemon -------------------------------------------------------------------------------

    def bind(self) -> None:
        """SVC-12, SVC-74: the service's address alone taken, tried for IN_USE seconds where something else listens
        there; nobody is answered there before listen()."""
        until = time.monotonic() + IN_USE
        hosts = loopback(self.address)
        while True:
            for host in hosts:
                server = socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET)
                try:
                    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # what a daemon before it left closing is no use of it
                    server.bind((host, self.address.port))
                    self.server = server
                    return
                except OSError as e:
                    server.close()
                    why = e
                    if e.errno == errno.EADDRINUSE:  # not to be had on its other address: a client may reach this one first
                        break
            if why.errno != errno.EADDRINUSE:
                raise Refused(f"it cannot listen on {self.address} ({wire.ADDRESSES}): {why.strerror}")
            if time.monotonic() >= until:
                raise Refused(f"{self.address} is in use: end what listens there, or give the {self.name} service another "
                              f"address in {wire.ADDRESSES} (./install.sh writes it for every service)")
            time.sleep(0.1)

    def start(self, environ=None) -> None:
        """The checks of SVC-07, SVC-11, SVC-30, SVC-72 and SEC-96, then its address and its runs taken back."""
        self.home = wire.home(environ)
        take_environment(self.home, environ)
        self.dir = prepare_directories(self.home, self.name)
        self.key = read_key(self.home)
        self.address = wire.address(self.name, environ)
        loopback(self.address)
        self.store = self.namespace({"HOME": str(self.home)})
        self.bind()
        self.restore()  # before anybody is answered: a run's process or executor finds the run there (JOB-13)
        try:
            self.server.listen(128)
        except OSError as e:
            raise Refused(f"it cannot listen on {self.address} ({wire.ADDRESSES}): {e.strerror}") from None

    def serve(self) -> None:
        """Until stop(): a thread per connection, and the runs watched."""
        threading.Thread(target=self.watch, daemon=True, name="runs").start()
        while not self.stopping.is_set():
            try:
                conn, _ = self.server.accept()
                conn.settimeout(None)
                wire.kept_alive(conn)  # SVC-79
            except socket.timeout:
                continue
            except OSError:
                if self.stopping.is_set():
                    break
                time.sleep(0.05)
                continue
            threading.Thread(target=self.connection, args=(conn,), daemon=True).start()

    def stop(self, why: str = "asked to"):
        if not self.stopping.is_set():
            self.why = why
        self.stopping.set()
        if self.server is not None:
            try:
                self.server.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            self.server.close()

    def listening(self) -> str:
        """The line the daemon logs once it listens (LOG-20): its version and its address."""
        return f"serving (version {version()}), listening on {self.address}"

    def main(self) -> int:
        """The daemon: refuses to start (exit status 1, saying why) or serves until SIGTERM or SIGINT.
        Its environment is the environment file's (SVC-07): where that differs from what it was
        started with, it runs itself again with it (what /proc shows of it is then the file's)."""
        os.umask(0o077)
        try:
            taken = dict(os.environ)
            take_environment(wire.home(), taken)
            if taken != dict(os.environ):
                sys.stdout.flush()
                os.execve(sys.executable, [sys.executable, *sys.orig_argv[1:]], taken)
            self.start()
        except (Refused, Error) as e:  # Error: what it keeps cannot be read at all
            self.log.error(f"cannot start: {e}")  # LOG-17
            return 1

        def stopped(signum, _frame):
            why = f"on {signal.Signals(signum).name}"
            threading.Thread(target=self.stop, args=(why,), daemon=True).start()
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, stopped)
        # A handler runs in the main thread alone, once it is back in Python: a signal another thread
        # took interrupts no accept(), so the main thread is back from it every half second.
        self.server.settimeout(0.5)
        self.log.info(self.listening())  # LOG-20
        self.serve()
        self.log.info(f"stops {self.why}")  # LOG-20
        return 0
