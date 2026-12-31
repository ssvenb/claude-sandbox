"""The sandbox's service daemons for acceptance tests (REQUIREMENTS.md › Services): a service started
as its container starts it (the command its `src/services/<name>/service.json` gives, SVC-02, STK-01), but as a
process straight from the test: what a service answers needs no container, and hundreds of tests start one
each; what needs its container is checked in one (tests/acceptance/stack_host.py);
and the service interface's wire spoken as any client would (SVC-14, SVC-23): one JSON line a request,
over TCP to the service's address (SVC-71), inside a TLS 1.3 connection whose key both make from the caller's
token (SEC-97: sealed.py). What a tunnel op carries after its answer is no JSON (SVC-87): acceptance/credproxy.py's Tunnel.

    service.json        {"name": "<the service's name: sandbox, agent, …, SVC-71>", "description": "…", "command": "<path in src/services/<name>/>",
                        "port": <its port where CLAUDE_SANDBOX_SERVICES gives no address, SVC-73>}
    a request           {"v": 2, "op": <name>, "args": {…}}, no token (SVC-14): its caller is the connection's (SVC-25)
    hello's answer      {"ok": {"service": <name>, "v": 2, "ops": {<op>: {"args": {<arg>: {"type": <JSON
                        type>, "required": <bool>}}, "stream": <bool>, "tunnel": <bool>, "callers": [<CALLERS>…]}}}}
    open_run            {"run", "env", …}, no process ID (SVC-82); hold_run {"run"}: a stream, the driver's
                        alone, that holds it open (SVC-76), `not_found` where the run is not open (SVC-78)
    jobs                a stream of each service that has jobs, a job executor's alone (JOB-05): its args
                        {"running": [<id of a job it kept, JOB-08>…]}, not required; its events
                        {"start": {"id", "kind", "args", "input"?, "env"?, "tokens", "timeout"?}},
                        {"say": {"id", "line"}}, {"end": <id>}
    job                 what a job printed and how it ended, a job executor's alone: {"id", "out"?, "err"?
                        (base64), "exit"? (an integer, -N for signal N) or "error"? ({"kind", "message"}, a
                        job killed or not started), "last"? (true: the job is over)}
    a client's error    an exception with .kind (SVC-18) and .message (SVC-48)

**Ports.** No two tests share one, side by side or one after the other: each test has a block of seven
ports of its own (`Block`), one for each service, handed to every caller it starts as CLAUDE_SANDBOX_SERVICES
(SVC-71), in this process's environment, in `sb`'s, and in the environment file `prepare` writes in HOME
(INST-88), which is what the host's processes go by (INST-90) and `address_of` reads. A daemon listens at the port its
manifest declares, whatever that variable says (SVC-71): so each runs from a checkout whose manifests declare the block's
ports (`Block.tree`, a copy of this one; a test's own checkout has its manifests rewritten: `with_ports`). A block lies below 32768, where the
kernel gives no outgoing connection its port, and is held by a lock on a file (kept for as long as the test
runs, whichever pytest process it is in), so none is taken between its being found free and a daemon's
listening there.

`credentials_service` (an autouse fixture each acceptance folder whose tests run runs imports into its
conftest.py) has the test's block, and the credentials service's daemon, the plugin data service's, the sandbox
service's, the agent service's, the polling service's and the credential proxy's where the checkout
has them (DATA_FOLDERS, SANDBOX, AGENT, POLL, CREDPROXY), and the user's job executor (JOB-01), answer
in the HOME of a test that uses `sb`, as
install.sh and the stack have it answer on a user's machine (STK-06, JOB-03): its environment file, service
key and tokens laid where the stack's containers have them (INST-88, STK-29, SEC-99, SEC-124), the daemon started just before the test's
body runs (with the test's environment as its fixtures left it), answering by then, and stopped after it, with
every process the test left behind that was handed its block (a run's executor, a session's holder). A checkout without
the service, or whose service has no port in its manifest and so listens at no address, starts none.
"""
from __future__ import annotations

import atexit
import base64
import contextlib
import errno
import fcntl
import hashlib
import hmac
import json
import os
import queue
import random
import re
import secrets
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest

from acceptance import entered, sealed
from acceptance.guard import BLOCK, Guard
from support.harness import REPO, host_environment as harness_environment

STATE = ".local/state/claude-sandbox"  # SVC-10: under $HOME, whatever XDG_STATE_HOME says
ENVIRONMENT = ".config/claude-sandbox/environment"  # INST-88
KEY = f"{STATE}/service.key"  # SVC-29
TOKENS = {"driver": f"{STATE}/driver.token", "executor": f"{STATE}/executor.token"}  # SEC-99
ADDRESSES = "CLAUDE_SANDBOX_SERVICES"  # SVC-71
PORTS = {"sandbox": 17810, "agent": 17811, "credentials": 17812, "plugin-data": 17813, "credproxy": 17814,
         "delegation": 17815, "poll": 17816}  # each service's name and its manifest's port (ARCHITECTURE.md)
CALLERS = {"driver", "plugin", "agent", "poll", "container", "sibling", "executor", "stack-executor", "holder"}  # SVC-25, SVC-27; `poll`: code without a run; `executor`: a run's
DATA = "plugin-data"  # the plugin data service's directory (SVC-10)
DATA_FOLDERS = ("plugin_data", "plugin-data")  # its folder in src/services/ (SVC-02): the first is expected
SANDBOX = ("sandbox", "sessions")  # the sandbox service (part 3): its folder in src/services/, its directory (SVC-10)
AGENT = ("agent", "agent")  # the agent service (part 3): its folder, its directory
POLL = ("poll", "poll")  # the polling service (part 4): its folder in src/services/, its name (it keeps no directory, SVC-10)
CREDPROXY = ("credproxy", "credproxy")  # the credential proxy (part 4): its folder, its directory (CPX-01)
EXECUTOR = "src/interfaces/driver/host/executor.py"  # the job executor (JOB-01): the user's, or the run's its token names
EXECUTORS_LINES = "sudo journalctl -t claude-sandbox-jobs"  # what an error message names where the stack's executor is not there (JOB-06): its container's lines (STK-11, STK-30)
WATCHES = ("watch", "user-files")  # the worker by which the stack's executor tells a service of what changed (ARCHITECTURE.md, Step 6.2): the second its name until then


def where_to_look(name: str) -> list[str]:
    """The commands an error message names that say more of the service `name` (SVC-08): what Docker Compose says of the stack's containers, and the service's own lines in the host's journal (STK-11)."""
    return ["sudo docker compose -f /etc/claude-sandbox/compose.yml ps --all", f"sudo journalctl -t claude-sandbox-{name}"]


# --- the services' addresses -------------------------------------------------------------------------

GUARD = Guard()  # ends what this process leaves behind, killed itself or not


class Block:
    """Seven ports nobody else has while this object holds them (its file's lock): `.value`, what
    CLAUDE_SANDBOX_SERVICES says of them."""
    FIRST, LAST, SIZE = 18000, 32000, 10
    LOCKS = Path(tempfile.gettempdir()) / f"claude-sandbox-test-ports-{os.getuid()}"

    def __init__(self):
        self.LOCKS.mkdir(mode=0o700, exist_ok=True)
        starts = list(range(self.FIRST, self.LAST, self.SIZE))
        random.SystemRandom().shuffle(starts)
        for first in starts:
            lock = open(self.LOCKS / str(first), "w")
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                lock.close()
                continue
            if all(free(first + i) for i in range(len(PORTS))):
                self.lock, self.first = lock, first
                break
            lock.close()
        else:
            raise AssertionError(f"no {len(PORTS)} free ports in a row from {self.FIRST} to {self.LAST}")
        self.ports = {name: first + i for i, name in enumerate(PORTS)}
        self.value = value_of(self.ports)
        GUARD.holds(BLOCK, self.value, self.lock)
        self.trees: dict = {}

    def tree(self) -> Path:
        """This checkout as the host image has it (ARCHITECTURE.md, The host image), its manifests declaring this block's ports: a copy, made at its
        first use; beside it, in `<it>.commit`, the commit it was built from (LOG-20)."""
        if REPO not in self.trees:
            self.trees[REPO] = copied(self.ports)
        return self.trees[REPO]

    def release(self) -> None:
        GUARD.drops(BLOCK, self.value)
        self.lock.close()
        for tree in self.trees.values():
            shutil.rmtree(tree.parent, ignore_errors=True)


def commit() -> str:
    """This checkout's commit (LOG-20)."""
    return subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()


def copied(ports: dict) -> Path:
    """A copy of this checkout, its services' manifests declaring `ports`, in a directory of its own."""
    from acceptance.checkout import checkout
    tree = Path(tempfile.mkdtemp(prefix="cs-", dir="/tmp")) / "claude-sandbox"
    GUARD.removes(tree.parent)
    checkout(tree).with_the_pages_driver()  # as this one is
    with_ports(tree, ports)
    Path(f"{tree}.commit").write_text(commit() + "\n")
    return tree


def with_ports(root: Path, ports: dict) -> None:
    """The services' manifests of the checkout `root`, a test's own, declaring `ports` (SVC-73)."""
    assert Path(root).resolve() != REPO.resolve(), "never this checkout's own manifests"
    for file in Path(root).glob("src/services/*/service.json"):
        found = json.loads(file.read_text())
        mine = ports.get(file.parent.name.replace("_", "-"))
        if mine is not None and "port" in found and found["port"] != mine:
            new = file.with_name(".service.json")
            new.write_text(json.dumps({**found, "port": mine}, indent=2))
            os.replace(new, file)


def value_of(ports: dict) -> str:
    """CLAUDE_SANDBOX_SERVICES for {service: its port on loopback}."""
    return ",".join(f"{name}=127.0.0.1:{port}" for name, port in ports.items())


def free(port: int) -> bool:
    """Whether nothing listens on `port` of loopback."""
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def reachable() -> str:
    """The address of this machine that its default route leaves by: where a test's own upstream or token server listens, for the credential proxy,
    which refuses one on the host's loopback (CPX-10), to be asked to relay to. Not any address the machine has: one may be a Docker network's
    of another test, and go with it."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))  # a documentation address (RFC 5737); nothing is sent: the kernel picks the route alone
        except OSError as e:
            raise AssertionError(f"this machine has no default route, so no address for a test's own upstream: {e}") from e
        found = s.getsockname()[0]
    assert not found.startswith("127."), f"this machine's default route leaves by loopback: {found}"
    return found


BLOCKS: list[Block] = []  # the last is this process's now; the first, the one it began with (a session's fixtures')


def new_block() -> Block:
    """A block of its own for what comes now (a test), in this process's environment."""
    BLOCKS.append(Block())
    os.environ[ADDRESSES] = BLOCKS[-1].value
    return BLOCKS[-1]


def drop_block(block: Block) -> None:
    """The test's block given back, what the test left running with it killed first."""
    end_strays(block.value)
    if block in BLOCKS:
        BLOCKS.remove(block)
    if BLOCKS:
        os.environ[ADDRESSES] = BLOCKS[-1].value
    block.release()


def strays(value: str) -> list[int]:
    """The processes started with the addresses `value` in their environment, but this one."""
    found = []
    needle = f"{ADDRESSES}={value}".encode()
    for file in Path("/proc").glob("[0-9]*/environ"):
        try:
            if int(file.parent.name) != os.getpid() and needle in file.read_bytes().split(b"\0"):
                found.append(int(file.parent.name))
        except (OSError, ValueError):
            continue
    return found


def end_strays(value: str) -> None:
    for _ in range(20):
        left = [p for p in strays(value) if alive(p)]
        if not left:
            return
        for pid in left:
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGKILL)
        time.sleep(0.05)


def addresses(value: str) -> dict:
    """{service: (host, port)} of a value of CLAUDE_SANDBOX_SERVICES."""
    found = {}
    for entry in filter(None, value.split(",")):
        name, _, where = entry.partition("=")
        host, _, port = where.rpartition(":")
        found[name] = (host, int(port))
    return found


def service_name(name: str) -> str:
    """A service's name (SVC-71) by its directory's (SVC-10): the sandbox service's is `sessions`."""
    return "sandbox" if name == SANDBOX[1] else name


class Address(tuple):
    """(host, port), and whose it is: `.service` (SVC-71), which a connection's key is made of (SEC-97)."""
    service: str

    def __new__(cls, where, service: str):
        made = super().__new__(cls, where)
        made.service = service
        return made


def address_of(home, name: str = "credentials") -> Address:
    """Where the service `name` (its name, or its directory's) of HOME `home` answers (SVC-71): what the
    environment file there says, else this process's environment, else its manifest's port on loopback."""
    said = os.environ.get(ADDRESSES, "")
    with contextlib.suppress(OSError):
        for line in (Path(home) / ENVIRONMENT).read_text().splitlines():
            if line.startswith(f"{ADDRESSES}="):
                said = line.partition("=")[2]
    name = service_name(name)
    return Address(addresses(said).get(name, ("127.0.0.1", PORTS[name])), name)


def shown(address) -> str:
    """An address as a user reads it: <host>:<port>."""
    return "%s:%s" % tuple(address)


def data_folder(root: Path = REPO) -> str:
    """The plugin data service's folder in src/services/ of the checkout `root`: the one with a
    service.json, else the expected one (named in a failure)."""
    return next((f for f in DATA_FOLDERS if manifest_file(f, root).is_file()), DATA_FOLDERS[0])


def manifest_file(name: str = "credentials", root: Path = REPO) -> Path:
    return Path(root) / "src/services" / name / "service.json"


def manifest(name: str = "credentials", root: Path = REPO) -> dict | None:
    """The service's service.json (SVC-02), or None where the checkout has none."""
    file = manifest_file(name, root)
    return json.loads(file.read_text()) if file.is_file() else None


def job_command(root: Path = REPO) -> list[str]:
    """The driver interface's job command of the checkout `root` (views.JOB of its own), which its job
    executors start each job with (JOB-01): `<it> KIND ARG…`."""
    return [sys.executable, "-I", str(Path(root) / "src/interfaces/driver/host/views.py"), "job"]


def command(name: str = "credentials", root: Path = REPO) -> list[str]:
    """The service's command, as its unit runs it in the checkout `root`: service.json's `command`, a
    path in the service's folder (as a driver.json unit's command is in the driver's), and nothing after it:
    a service names a job by its kind and never by a command (SVC-41)."""
    found = manifest(name, root)
    assert found is not None, f"SVC-02: {manifest_file(name, root)} is missing"
    words = shlex.split(found["command"]) if isinstance(found["command"], str) else list(found["command"])
    program = Path(root) / "src/services" / name / words[0]
    if program.is_file() and not os.access(program, os.X_OK) and program.suffix == ".py":
        return [sys.executable, str(program), *words[1:]]
    return [str(program) if program.exists() else words[0], *words[1:]]


def over_tcp(name: str = "credentials", root: Path = REPO) -> bool:
    """Whether the checkout `root` has the service, and at an address (SVC-71): its manifest declares its port (SVC-73). One
    without listens on no address: nothing is started and waited for."""
    return isinstance((manifest(name, root) or {}).get("port"), int)


def at_an_address(name: str, root: Path = REPO) -> None:
    """The service of the folder `name` is one that can answer at an address: else its first use fails, saying so."""
    file = manifest_file(name, root)
    assert file.is_file(), f"SVC-02: {file} is missing"
    assert over_tcp(name, root), f"SVC-71, SVC-73: {file} declares no port: the {name} service listens at no address"


def needs_services(root: Path = REPO) -> None:
    """For a test that starts a run or a server of the sandbox's: fails at once, not after every wait of its own (SVC-08: 10 s
    a service), in a checkout whose services listen at no address, or that has no job executor to run their jobs."""
    for name in ("sandbox", "agent", "credentials", data_folder(root), "credproxy", "poll"):
        at_an_address(name, root)
    assert has_executor(root), f"JOB-01, JOB-03: there is no job executor at {Path(root) / EXECUTOR}"


def executor_command(root: Path = REPO) -> list[str]:
    """The job executor's command in the checkout `root`: the user's, or, with the token of
    `executor@<run>` in SANDBOX_SERVICE_TOKEN, that run's (JOB-01, JOB-02)."""
    program = Path(root) / EXECUTOR
    return [str(program)] if os.access(program, os.X_OK) else [sys.executable, str(program)]


def state_dir(home, name: str = "credentials") -> Path:
    return Path(home) / STATE / name


def prepare(home, env: dict) -> None:
    """What install.sh leaves in HOME for the services: the environment file (PATH and, where `env`
    has it, SANDBOX_SETTINGS_DIR, CLAUDE_SANDBOX_SERVICES (else this process's: the test's block), and
    CLAUDE_SANDBOX_LOG where it is `debug`, INST-88), the service
    key (32 random bytes, SVC-29) and the driver's and the stack's executor's tokens (SEC-99), each the user's
    alone; each kept where it is there already, but that a file without the services' addresses gets the test's."""
    home = Path(home)
    GUARD.home(home)
    file = home / ENVIRONMENT
    where = env.get(ADDRESSES) or os.environ.get(ADDRESSES)
    if not file.exists() and not file.is_symlink():
        file.parent.mkdir(parents=True, exist_ok=True)
        lines = [f"{n}={env[n]}\n" for n in ("PATH", "SANDBOX_SETTINGS_DIR") if n in env]
        if env.get("CLAUDE_SANDBOX_LOG") == "debug":
            lines.append("CLAUDE_SANDBOX_LOG=debug\n")
        file.write_text("".join(lines))
        file.chmod(0o600)
    if where and file.is_file() and not file.is_symlink() and f"{ADDRESSES}=" not in (text := file.read_text()):
        file.write_text(f"{text}{'' if text.endswith(chr(10)) or not text else chr(10)}{ADDRESSES}={where}\n")
    key = home / KEY
    if not key.exists() and not key.is_symlink():
        key.parent.mkdir(parents=True, exist_ok=True)
        key.parent.chmod(0o700)
        key.write_bytes(secrets.token_bytes(32))
        key.chmod(0o600)
    write_tokens(home)


def write_tokens(home) -> None:
    """The driver's and the stack's executor's tokens beside the service key (SEC-99), where missing."""
    for identity, rel in TOKENS.items():
        file = Path(home) / rel
        if not file.exists() and not file.is_symlink():
            file.write_text(token(home, identity))
            file.chmod(0o600)


def token(home, identity: str) -> str:
    """A caller's token (SVC-29): its identity, `.`, and the HMAC-SHA256 of the identity under the
    user's service key, in lowercase hexadecimal."""
    return signed((Path(home) / KEY).read_bytes(), identity)


def signed(key: bytes, identity: str) -> str:
    return identity + "." + hmac.new(key, identity.encode(), hashlib.sha256).hexdigest()


def kill_each(*pids: int) -> None:
    """Each killed at once (SIGKILL), in the order given. One that is gone by then is as it should be: a session's or a run's
    processes end by themselves once another of them is gone."""
    for pid in pids:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.kill(pid, signal.SIGKILL)


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:  # a zombie is no process that runs
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False


def until(test, within: float, every: float = 0.1):
    end = time.monotonic() + within
    while time.monotonic() < end:
        found = test()
        if found:
            return found
        time.sleep(every)
    return test()


SEALED: dict = {}  # (a checkout) whether its services do the handshake of SEC-97, once a service of it was asked


def unsealed(address, root: Path = REPO) -> bool:
    """Whether what listens at `address`, a service of the checkout `root`, answers plain JSON, as every service did before the
    handshake: found out once, so that a test on such a checkout fails at once and not after each of its waits; of one that is not up
    yet, no."""
    if SEALED.get(root):
        return False
    try:
        with socket.create_connection(tuple(address), 5) as sock:
            if root not in SEALED:
                sock.sendall(b'{"v":1,"op":"hello","args":{}}\n')
                SEALED[root] = not sock.recv(1).startswith(b"{")
    except ConnectionRefusedError:
        return False
    except OSError:
        SEALED.setdefault(root, True)  # ended without an answer
    return not SEALED[root]


class Daemon:
    """A service's daemon, started as its container would start it, in HOME `home`, with `env` (else this
    process's environment with HOME `home`): `name` its directory's (SVC-10), `folder` its folder's in
    src/services/ where that is another (the plugin data service's: data_folder())."""

    def __init__(self, home, env: dict | None = None, name: str = "credentials", root: Path = REPO,
                 folder: str | None = None):
        self.home, self.name, self.root = Path(home), name, Path(root)
        self.folder = folder or name
        self.env = dict(env if env is not None else {**os.environ, "HOME": str(home)})
        self.env["HOME"] = str(home)
        self.env.setdefault(ADDRESSES, os.environ.get(ADDRESSES, ""))
        for k in ("INVOCATION_ID", "XDG_CONFIG_HOME"):  # not in a unit; HOME's own config directory
            self.env.pop(k, None)
        self.proc: subprocess.Popen | None = None
        self.own: Path | None = None  # a checkout of its own, where no block has its ports
        self.beside: Daemon | None = None  # what stops with it: the stack's executor service_daemon() started
        fd, out = tempfile.mkstemp(prefix="daemon-", suffix=".log")
        os.close(fd)  # its path alone: a descriptor kept per daemon would pile up over a test run
        self.out = Path(out)
        GUARD.removes(self.out)

    @property
    def address(self) -> tuple[str, int]:
        return address_of(self.home, self.name)

    @property
    def service(self) -> str:
        return service_name(self.name)

    @property
    def directory(self) -> Path:
        return state_dir(self.home, self.name)

    def place(self) -> Path:
        """The checkout it runs from: one whose manifest declares the port where this HOME's callers look for the service (SVC-71)."""
        try:
            ports = {n: address_of(self.home, n)[1] for n in PORTS}
        except ValueError:  # a test's malformed entry (SVC-72)
            ports = BLOCKS[-1].ports
        if self.root.resolve() != REPO.resolve():
            with_ports(self.root, ports)
            return self.root
        for block in BLOCKS:
            if block.ports == ports:
                return block.tree()
        if self.own is None:
            self.own = copied(ports)
            atexit.register(shutil.rmtree, self.own.parent, True)
        return self.own

    def argv(self) -> list[str]:
        return command(self.folder, self.place())

    def ready(self) -> None:
        """Said at once of a checkout whose service cannot answer at an address, not after a wait for it."""
        at_an_address(self.folder, self.root)

    def start(self, wait: bool = True, **extra) -> "Daemon":
        beside, self.beside = self.beside, None  # one that is started again leaves the stack's executor as it is, which connects anew (JOB-05)
        self.stop()
        self.beside = beside
        self.ready()
        with open(self.out, "w") as out:
            self.proc = subprocess.Popen(self.argv(), env={**self.env, **extra}, cwd="/",
                                         stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                                         start_new_session=True)
        if wait:
            up = until(lambda: self.unsealed() or self.answers(), 20, 0.2)
            assert not self.unsealed(), f"SVC-75, SEC-97: the {self.name} service answers plain JSON at {shown(self.address)}: it does no handshake"
            assert up, f"the {self.name} service did not answer at {shown(self.address)}:\n{self.said()}"
        return self

    def said(self) -> str:
        return self.out.read_text(errors="replace") if self.out.exists() else ""

    def unsealed(self) -> bool:
        return self.name != "executor" and unsealed(self.address, self.root)

    def answers(self) -> bool:
        if self.proc is not None and self.proc.poll() is not None or self.unsealed():
            return False
        try:
            with self.wire() as w:
                return w.call("hello").get("ok") is not None
        except OSError:
            return False

    def wire(self, tok: str = "the driver's") -> "Wire":
        """A connection to it made with the key of the token `tok`: the driver's (SVC-24) unless named."""
        return Wire(self.address, self.token("driver") if tok == "the driver's" else tok)

    def token(self, identity: str) -> str:
        return token(self.home, identity)

    def kill(self, sig=signal.SIGKILL) -> None:
        if self.proc is not None and self.proc.poll() is None:
            os.kill(self.proc.pid, sig)
            self.proc.wait(10)

    def stop(self) -> None:
        if self.beside is not None:
            self.beside.stop()
            self.beside = None
        if self.proc is None:
            return
        if self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, signal.SIGTERM)
                self.proc.wait(10)
            except (ProcessLookupError, subprocess.TimeoutExpired):
                try:
                    os.killpg(self.proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                self.proc.wait(10)
        self.proc = None


class Wire:
    """One connection to a service's address (address_of's), sealed with the key of the token `tok` (SEC-97), whose identity is the
    caller of all its requests (SVC-25). A service that refuses the handshake is an
    OSError here. `.send` writes a request (a dict, as one JSON line, or raw bytes as they are); `.recv` reads one line, as
    JSON (None at the connection's end)."""

    def __init__(self, where, tok: str | None = None, timeout: float | None = 30):
        assert tok, "SEC-97: a connection to a service's address is made with a caller's key"
        self.sock = socket.socket()
        self.sock.settimeout(timeout)
        try:
            if SEALED.get(REPO) is False:
                raise ConnectionError(f"SVC-75, SEC-97: the {where.service} service answers plain JSON: it does no handshake")
            self.sock.connect(tuple(where))
            self.sock = sealed.client(self.sock, tok, where.service)
        except OSError:
            self.close()
            raise
        self.file = self.sock.makefile("rb")

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    def close(self):
        with contextlib.suppress(OSError):
            self.sock.shutdown(socket.SHUT_RDWR)  # the other end hears of it though a thread still reads here
        file = getattr(self, "file", None)
        if file is not None:
            with contextlib.suppress(OSError):
                file.close()  # the socket's descriptor goes once its file is closed too
        self.sock.close()

    def request(self, op: str, args: dict | None = None, **extra) -> dict:
        return {"v": 2, "op": op, "args": args or {}, **extra}

    def send(self, data) -> None:
        if isinstance(data, dict):
            data = json.dumps(data).encode() + b"\n"
        self.sock.sendall(data)

    def recv_raw(self) -> bytes:
        return self.file.readline()

    def recv(self):
        line = self.recv_raw()
        if not line:
            return None
        assert line.endswith(b"\n"), f"SVC-14: an answer is one line: {line[:200]!r}"
        return json.loads(line.decode("utf-8"))

    def call(self, op: str, args: dict | None = None, **extra):
        self.send(self.request(op, args, **extra))
        return self.recv()


def driver_token(home) -> str:
    """The driver's token in HOME `home`; where there is no key yet, one no service has a key of."""
    return token(home, "driver") if (Path(home) / KEY).is_file() else "driver." + "0" * 64


def greeted(where, tok: str | None = None, timeout: float = 30) -> Wire:
    """A connection to `where`, its hello answered (SVC-15)."""
    w = Wire(where, tok, timeout)
    try:
        said = w.call("hello")
        assert isinstance(said, dict) and "ok" in said, f"SVC-15: hello answered {said}"
        return w
    except BaseException:
        w.close()
        raise


# --- a run open on a service, and held (SVC-34, SVC-76) ------------------------------------------------

class Hold:
    """What a run's process does while it runs: a connection that holds the run `run` open on the service
    `name` of `home` (`hold_run`). `.first` its answer; `.events()` what came on it since (the sandbox service's
    {"out" | "err": base64}, SBX-20), read by a thread of its own; `.text(which)` those joined; `.let_go()` the
    connection ended, as with the process."""

    def __init__(self, home, run: str, name: str = "credentials"):
        self.wire = greeted(address_of(home, name), token(home, "driver"))
        self.first = self.wire.call("hold_run", {"run": run})
        self.wire.sock.settimeout(None)
        self.got: list = []
        self.ended = threading.Event()
        threading.Thread(target=self._read, daemon=True).start()

    def ok(self) -> "Hold":
        assert isinstance(self.first, dict) and "ok" in self.first, f"SVC-76: hold_run answered {self.first}"
        return self

    def _read(self) -> None:
        try:
            while (said := self.wire.recv()) is not None:
                self.got.append(said)
        except (OSError, ValueError, AssertionError):
            pass
        self.ended.set()

    def events(self) -> list:
        return [m["event"] for m in list(self.got) if isinstance(m, dict) and "event" in m]

    def text(self, which: str = "out") -> str:
        return b"".join(base64.b64decode(e[which]) for e in self.events() if isinstance(e, dict) and which in e).decode()

    def let_go(self) -> None:
        self.wire.close()


HOLDS: dict = {}  # (home, service, run): the Hold of a run open_run() opened, until close_run() or the test's end


def open_run(home, run: str, env: dict | None = None, name: str = "credentials", hold: bool = True, **args):
    """The run `run` opened on the service `name` as the driver (`open_run`, no process ID in it: SVC-82) and, unless
    `hold` is false, held open from then on as a run's process holds it (SVC-76): open_run's answer. Its environment has the
    addresses its driver reached the services at, as a run's has (its shell's, INST-92): its jobs go by them too."""
    env = {ADDRESSES: value_of({n: address_of(home, n)[1] for n in PORTS}), **(env or {})}
    said = ask(home, "open_run", {"run": run, "env": env, **args}, name=name)
    if hold and isinstance(said, dict) and "ok" in said:
        HOLDS[(str(home), name, run)] = Hold(home, run, name).ok()
    return said


def takes(home, name: str, op: str, arg: str) -> bool:
    """Whether the service's op takes that arg, as its hello says (SVC-15)."""
    with greeted(address_of(home, name), token(home, "driver")) as w:
        return arg in w.call("hello")["ok"]["ops"][op]["args"]


def started_in(home, folder) -> dict:
    """The directory a driver's `start` names its session's process: {} where the service takes none, since from stage 4's part 4.3b2 on that process starts in a container of its own (ARCHITECTURE.md, What a run's containers are handed)."""
    return {"cwd": str(folder)} if takes(home, SANDBOX[1], "start", "cwd") else {}


def agents_creates(calls) -> list:
    """Of a stand-in docker's calls (support.harness's FakeDocker) the creates of a run's agent's container, `sandbox-<RUN_ID>`: ["create", NAME, BODY] each. The run's own container, its executor's and those of its plugins are none of them (SBX-32)."""
    return [c for c in calls if c[0] == "create" and re.fullmatch(r"sandbox-[0-9a-f]{6}", c[1])]


def agents_container(run_id: str) -> str:
    """The name of a run's agent's container, by which a test tells it from the run's own and its executor's (SBX-32), which are there before any hook of the run's has run."""
    return f"sandbox-{run_id}"


def let_go(home, run: str, name: str = "credentials") -> None:
    """The run's process gone: the connection that held `run` open on the service ended."""
    found = HOLDS.pop((str(home), name, run), None)
    if found is not None:
        found.let_go()


def close_run(home, run: str, name: str = "credentials", **args):
    """The run closed by the driver (SVC-35), its hold with it: close_run's answer. The sandbox service gives it once the run's job has ended, whose exit hooks alone have 60 s (SBX-05): on a busy machine that is more than another op's answer is waited for."""
    with greeted(address_of(home, name), token(home, "driver"), 150) as w:
        said = w.call("close_run", {"run": run, **args})
    let_go(home, run, name)
    return said


def service_run(run_id: str, project: str = entered.PROJECT) -> str:
    """The id on the services (SVC-45's `<run>`) of the run `run_id` of `project`: its RUN_ID, `-` and the first 8 hex digits of the SHA-256 of what else makes it the run, its project (a project group's: that)."""
    return f"{run_id}-{hashlib.sha256(project.encode()).hexdigest()[:8]}"


def drop_holds() -> None:
    while HOLDS:
        HOLDS.popitem()[1].let_go()


# --- a stand-in docker's own variables ---------------------------------------------------------------------------

def handed_to_docker(sb) -> str:
    """What a snippet of the stand-in docker (support.harness's `sb.docker(on_start=…)`) begins with, to have the variables `hand_docker` was given last. The sandbox service starts `docker` with its own environment and never with a
    run's (RTM-02), so what a test says to the container of one run it cannot say in that run's environment."""
    return f'[ ! -e "{sb.tmp}/docker.env" ] || . "{sb.tmp}/docker.env"\n'


def hand_docker(sb, env: dict) -> None:
    """The variables `env` for the snippets that begin with handed_to_docker()."""
    new = sb.tmp / "docker.env.new"
    new.write_text("".join(f"export {name}={shlex.quote(str(value))}\n" for name, value in env.items() if value is not None))
    new.replace(sb.tmp / "docker.env")


class ServicesDocker:
    """The Docker that the services of a test find in their own environment, which is what the runtime port goes by and never a run's (RTM-02): a test makes its stand-in docker (`sb.docker(…)`) or broker (broker_stub.py) when it likes, also
    once the services run, and another later. So theirs are links in a directory of their own, which lead to the ones the test has made last; nowhere until then. A test whose services are to use this machine's own Docker takes DOCKER_HOST out of
    `sb`'s environment after `sb.docker()` (test_run_networks.py): then nothing of this is in theirs."""

    def __init__(self, sb):
        self.sb, self.folder = sb, Path(tempfile.mkdtemp(prefix="dk-", dir="/tmp"))
        self.engine, self.broker = self.folder / "docker.sock", self.folder / "broker.sock"
        made = sb.docker

        def docker(*args, **how):
            for tries in range(100):
                try:
                    fake = made(*args, **how)
                    break
                except OSError as e:  # what a service still has the one before do was written into its directory as it was cleared away, or it is just being started as it is written anew
                    if tries == 99 or e.errno not in (errno.EEXIST, errno.ENOTEMPTY, errno.ETXTBSY):
                        raise
                    time.sleep(0.05)
            self.leads(self.engine, sb.env["DOCKER_HOST"].removeprefix("unix://"))
            return fake
        sb.docker, sb.services_docker = docker, self

    def leads(self, link: Path, to) -> None:
        new = link.with_suffix(".new")
        new.symlink_to(to)
        new.replace(link)

    def env(self) -> dict:
        if "FAKE_DOCKER" in self.sb.env and "DOCKER_HOST" not in self.sb.env:
            return {}
        if self.sb.env.get("CLAUDE_SANDBOX_BROKER"):
            self.leads(self.broker, self.sb.env["CLAUDE_SANDBOX_BROKER"])
        return {"FAKE_DOCKER": str(self.sb.tmp / "fake-docker"), "DOCKER_HOST": f"unix://{self.engine}", "CLAUDE_SANDBOX_BROKER": str(self.broker)}

    def close(self) -> None:
        shutil.rmtree(self.folder, ignore_errors=True)


# --- where a secret must not be --------------------------------------------------------------------------------

@contextlib.contextmanager
def stand_in_docker():
    """A stand-in docker for a service that a test starts itself: what the service's environment has of it."""
    from support.harness import Sandbox
    folder = Path(tempfile.mkdtemp(prefix="sbd-", dir="/tmp"))
    stand_in = Sandbox(folder)
    stand_in.docker()
    try:
        yield {n: stand_in.env[n] for n in ("PATH", "FAKE_DOCKER", "DOCKER_HOST", "CLAUDE_SANDBOX_BROKER", "CLAUDE_SANDBOX_NETWORK_RANGE")}
    finally:
        stand_in.close()
        shutil.rmtree(folder, ignore_errors=True)


@pytest.fixture
def docker_env():
    """stand_in_docker()'s, for a fixture that starts a service itself."""
    with stand_in_docker() as env:
        yield env


def holds(text: str, secret: str) -> bool:
    """Whether `text` holds `secret`, as it is or in base64, wherever in the encoded text it begins."""
    if secret in text:
        return True
    raw = secret.encode()
    return any(base64.b64encode(b"x" * n + raw)[(n * 8 + 5) // 6:-4].decode() in text for n in range(3))


class Processes(threading.Thread):
    """Each process of this user's there is while this runs: `.lines` its command lines, `.environs` its environments."""

    def __init__(self):
        super().__init__(daemon=True)
        self.lines, self.environs, self.over = set(), set(), threading.Event()

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *_):
        self.over.set()
        self.join(10)

    def run(self):
        me = str(os.getpid())
        while not self.over.is_set():
            for proc in Path("/proc").glob("[0-9]*"):
                if proc.name == me:
                    continue
                for file, into in (("cmdline", self.lines), ("environ", self.environs)):
                    try:
                        into.add((proc / file).read_bytes().replace(b"\0", b" ").decode(errors="replace"))
                    except OSError:
                        pass
            time.sleep(0.01)


# --- something else in a service's place ---------------------------------------------------------------

class StandIn:
    """What answers at the address of the service `name` of `home` in its place, a server of the test's: `.heard` every
    request as it came, `.callers` each connection's identity, `.asked_by(op)` (identity, request) each. `holds`: the key it does the handshake with (SEC-97): the `right`
    one, as the user's service has it; a `wrong` one; `another` service's; or `none`: it answers whatever comes with `.plain` in plain
    JSON (its hello, as a service of stage 3 would, unless the test says otherwise).
    Its hello lists `ops` ({op: {"args", "stream", "callers"}}); any other
    request is answered by `answer(request)`: the answer (a dict), lines to send one after another (a list, or whatever
    yields them as they come: a stream, left open), or None to hang up; by default {"ok": null}. `.tries` counts the
    connections made to it, `.key` is the service key its keys are made from. Used as a context."""

    def __init__(self, home, name: str, ops: dict | None = None, holds: str = "right", answer=None):
        self.home, self.name, self.ops, self.holds = home, service_name(name), dict(ops or {}), holds
        self.reply = answer or (lambda request: {"ok": None})
        self.heard: list[dict] = []
        self.callers: list[str] = []
        self.whose: list[tuple[str, dict]] = []
        self.tries = 0
        self.plain = {"ok": {"service": self.name, "v": 2, "ops": self.ops}}
        self.conns: list = []
        self.brought: list = []  # (a connection, an op it brought)
        self.server = None
        self.address = address_of(home, name)
        self.key = (Path(home) / KEY).read_bytes() if (Path(home) / KEY).is_file() else b""

    def __enter__(self) -> "StandIn":
        self.server = socket.create_server(self.address)
        threading.Thread(target=self._accept, daemon=True).start()
        return self

    def __exit__(self, *_) -> None:
        if self.server is not None:
            with contextlib.suppress(OSError):
                self.server.shutdown(socket.SHUT_RDWR)
            self.server.close()
        self.hang_up()

    def hang_up(self, op: str | None = None) -> None:
        """Every connection ended; with `op`, those alone that brought a request of it."""
        for conn in [c for c in list(self.conns) if op is None or (c, op) in list(self.brought)]:
            self.conns.remove(conn)
            with contextlib.suppress(OSError):
                conn.shutdown(socket.SHUT_RDWR)

    def asked(self, op: str) -> list[dict]:
        return [r for r in list(self.heard) if r.get("op") == op]

    def asked_by(self, op: str) -> list[tuple[str, dict]]:
        return [(who, r) for who, r in list(self.whose) if r.get("op") == op]

    def _accept(self) -> None:
        while True:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            self.tries += 1
            self.conns.append(conn)
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def keys(self, identity: str) -> bytes:
        """The key it has of a client's identity (SEC-97)."""
        self.callers.append(identity)
        if self.holds == "wrong":
            return secrets.token_bytes(32)
        other = next(n for n in PORTS if n != self.name)
        return sealed.key(signed(self.key, identity), self.name if self.holds == "right" else other)

    def _serve(self, conn) -> None:
        with contextlib.suppress(OSError, ValueError), conn:
            if self.holds == "none":
                conn.recv(1 << 16)
                conn.sendall(json.dumps(self.plain).encode() + b"\n")
                sealed.silent(conn)
                return
            named: list[str] = []
            line = sealed.server(conn, lambda identity: named.append(identity) or self.keys(identity))
            with line.makefile("rb") as f:
                for said in f:
                    self.whose.append((named[-1], json.loads(said)))
                    if not self._answered(line, conn, json.loads(said)):
                        return

    def _answered(self, line, conn, request: dict) -> bool:
        self.heard.append(request)
        self.brought.append((conn, request.get("op")))
        said = {"ok": {"service": self.name, "v": 2, "ops": self.ops}} if request.get("op") == "hello" else \
            {"ok": "pong"} if request.get("op") == "ping" else self.reply(request)
        for one in [] if said is None else [said] if isinstance(said, dict) else said:
            line.sendall(json.dumps(one).encode() + b"\n")
        return said is not None


# --- a job executor -------------------------------------------------------------------------------------

class UserFiles:
    """The worker `watch` of the stack's executor (ARCHITECTURE.md, Step 6.2: what `user-files` was, with names in the place of paths), played for the Executor `executor`: it is `ready` at
    once. A name is `system`, `roles`, `group:<name>`, `project:<name>`, `auth:<entry>` or `login:<agent>`. Which there are is the test's to say: `.versions`, {name: its version, None where it is gone}, of any other `other`; a `look` is answered by
    it at once, as is a `watch` with `seen`: each name of it whose version is another, or that `seen` lacks, told as changed (USR-09).
    `.starts` each `start` of one, `.watched` every name a service asked it to watch, `.seen` {name: the version it named last}, `.looks` each it was
    asked to look at, `.gets` each name it was asked for, `.asked` every line it was sent;
    `.changed(name, version)` it is another from now on, and the service is told so (`{"changed": path, "version": …}`; None: it is gone);
    `.becomes(name, version)` the same untold; `.gives(name)`, where a test sets it, what a `get` is answered with: the line, a dict;
    `.held`, set, has each `look` wait until it is cleared by `.go_on()`."""
    other = "as it was"

    def __init__(self, executor, versions: dict | None = None):
        self.executor, self.starts, self.asked, self.over = executor, [], [], set()
        self.versions: dict = dict(versions or {})
        self.gives = None
        self.held, self.waiting = False, []
        self.made = 0

    def took(self, event) -> bool:
        """Whether the event is this worker's: then it is dealt with."""
        if not isinstance(event, dict):
            return False
        [(what, of)] = event.items() if len(event) == 1 else [(None, None)]
        if what == "start" and isinstance(of, dict) and of.get("kind") in WATCHES:
            self.starts.append(of)
            self.print(of["id"], {"ready": True})
            return True
        mine = {s["id"] for s in self.starts}
        if what == "end" and of in mine:
            self.over.add(of)
            return True
        if what == "say" and of["id"] in mine:
            said = json.loads(of["line"])
            # Compared before a test can see the line (`watching`): what it changes from then on is told by `changed` alone
            other = [(path, self.version(path)) for path in said.get("watch") or [] if path not in said["seen"] or said["seen"][path] != self.version(path)] \
                if "seen" in said else []
            self.asked.append(said)
            if "look" in said:
                self.waiting.append((of["id"], said["look"]))
                if not self.held:
                    self.go_on()
            if self.gives is not None and "get" in said:
                self.print(of["id"], self.gives(said["get"]))
            for path, version in other:
                self.print(of["id"], {"changed": path, "version": version})
            return True
        return False

    def version(self, path):
        return self.versions.get(str(path), self.other)

    def go_on(self) -> None:
        self.held = False
        while self.waiting:
            try:
                job, path = self.waiting.pop(0)
            except IndexError:  # the thread that reads and the test's both go on: the other one took the last
                return
            self.print(job, {"look": path, "version": self.version(path)})

    def print(self, job: str, line: dict) -> None:
        with contextlib.suppress(OSError):  # the service, or the test, is gone
            self.executor.tell(job, out=base64.b64encode(json.dumps(line).encode() + b"\n").decode())

    @property
    def watched(self) -> set:
        return {path for said in list(self.asked) for path in said.get("watch") or []}

    @property
    def seen(self) -> dict:
        found: dict = {}
        for said in list(self.asked):
            found.update(said.get("seen") or {})
        return found

    @property
    def looks(self) -> list:
        return [said["look"] for said in list(self.asked) if "look" in said]

    @property
    def gets(self) -> list:
        return [said["get"] for said in list(self.asked) if "get" in said]

    def watching(self, *paths, within: float = 30) -> None:
        """Until the service has asked for each of `paths` to be watched."""
        assert until(lambda: {str(p) for p in paths} <= self.watched, within, 0.05), \
            f"USR-04, USR-05: the service did not ask the stack's executor to watch {[str(p) for p in paths]}: it asked {self.asked}"

    def becomes(self, path, version="") -> None:
        self.made += 1
        self.versions[str(path)] = f"another-{self.made}" if version == "" else version

    def changed(self, path, version="") -> None:
        assert self.starts, "USR-04: the service started no worker `watch`"
        self.becomes(path, version)
        for start in self.starts:
            if start["id"] not in self.over:
                self.print(start["id"], {"changed": str(path), "version": self.version(path)})


class Executor:
    """A job executor of the test's own (JOB-05): connected to the service `name` of `home` as `identity`
    (`executor`, or `executor@<run>`), it takes the jobs the service sends and answers them as the test says,
    starting nothing. `.first` the answer to its `jobs`; `.job(within)` the next job's `start`; `.said(within)` the next
    event whatever it is; `.answer(job, value)` the job's answer printed and its end. Its `job` requests go in their order over
    a second connection. What comes of a `watch` worker (USR-04, USR-05), which a service may want at any moment, is none
    of these: `.files` (UserFiles) is that worker, its files' versions `versions`; with `plays_files` false such a job is handed to the test as any other."""

    def __init__(self, home, name: str, identity: str = "executor", running: list | None = None, tok: str | None = None, versions: dict | None = None,
                 plays_files: bool = True):
        self.home, self.name, self.identity = home, name, identity
        self.tok = tok or token(home, identity)
        self.wire = greeted(address_of(home, name), self.tok)
        self.first = self.wire.call("jobs", {} if running is None else {"running": running})
        self.wire.sock.settimeout(None)
        self.events: queue.Queue = queue.Queue()
        self.ended = threading.Event()
        self.back: Wire | None = None  # the connection of its `job` requests, once there is one
        self.telling = threading.Lock()  # that connection's: the test's thread and the one that reads both answer
        self.files, self.plays_files = UserFiles(self, versions), plays_files
        threading.Thread(target=self._read, daemon=True).start()

    def ok(self) -> "Executor":
        assert isinstance(self.first, dict) and "ok" in self.first, f"JOB-05: {self.identity}'s jobs answered {self.first}"
        return self

    def _read(self) -> None:
        try:
            while (said := self.wire.recv()) is not None:
                said = said["event"] if isinstance(said, dict) and "event" in said else said
                if not (self.plays_files and self.files.took(said)):
                    self.events.put(said)
        except (OSError, ValueError, AssertionError):
            pass
        self.ended.set()

    def said(self, within: float = 30):
        try:
            return self.events.get(timeout=within)
        except queue.Empty:
            return None

    def job(self, within: float = 30) -> dict:
        """The next job it is sent, its `start`; a job in the form of this module's docstring."""
        said = self.said(within)
        assert isinstance(said, dict) and set(said) == {"start"}, f"JOB-05: no job within {within:g} s, but {said}"
        job = said["start"]
        assert isinstance(job, dict) and {"id", "kind", "args", "tokens"} <= set(job), f"JOB-05: a job's start: {job}"
        return job

    def tell(self, job: dict | str, **what):
        """One `job` request about `job`: its answer."""
        with self.telling:
            if self.back is None:
                self.back = greeted(address_of(self.home, self.name), self.tok)
            return self.back.call("job", {"id": job if isinstance(job, str) else job["id"], **what})

    def answer(self, job: dict, value, exit: int = 0, err: str = "") -> None:
        """The job printed `value` as JSON (a str: as it is) and `err`, and ended with the status `exit`."""
        text = value if isinstance(value, str) and exit else json.dumps(value)
        if text:
            self.tell(job, out=base64.b64encode(text.encode()).decode())
        if err:
            self.tell(job, err=base64.b64encode(err.encode()).decode())
        self.tell(job, exit=exit, last=True)

    def close(self) -> None:
        self.wire.close()
        if self.back is not None:
            self.back.close()

    def __enter__(self) -> "Executor":
        return self.ok()

    def __exit__(self, *_) -> None:
        self.close()


class Carried:
    """The job `job`, which the test's Executor `executor` was handed, run after all, as the real executor would start it (`views.py job KIND
    ARG…` of the checkout `root`, with `env`), when the test has it so: what it prints and how it ends go to the service as it comes. `.say(line)` a line
    to its standard input; `.over(within)` its exit status once it has ended and that is told; `.end()` it is killed."""

    def __init__(self, executor: Executor, job: dict, env: dict | None = None, root: Path = REPO):
        self.executor, self.job = executor, job
        env = {"PATH": os.environ["PATH"], "HOME": str(executor.home), **(env or {})}
        self.proc = subprocess.Popen([*job_command(root), job["kind"], *job["args"]], env=env, cwd="/", stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        self.readers = [threading.Thread(target=self._read, args=(which, stream), daemon=True)
                        for which, stream in (("out", self.proc.stdout), ("err", self.proc.stderr))]
        for reader in self.readers:
            reader.start()
        self.waiting = threading.Thread(target=self._wait, daemon=True)
        self.waiting.start()

    def _tell(self, **what) -> None:
        with contextlib.suppress(OSError):  # the service is gone
            self.executor.tell(self.job, **what)

    def _read(self, which: str, stream) -> None:
        with stream:
            while data := stream.read1(1 << 18):
                self._tell(**{which: base64.b64encode(data).decode()})

    def _wait(self) -> None:
        for reader in self.readers:
            reader.join()
        self._tell(exit=self.proc.wait(), last=True)

    def say(self, line: str) -> None:
        self.proc.stdin.write(line.encode() + b"\n")
        self.proc.stdin.flush()

    def over(self, within: float = 60) -> int:
        self.waiting.join(within)
        assert not self.waiting.is_alive(), f"the job {self.job['kind']} goes on after {within:g} s"
        return self.proc.returncode

    def end(self) -> None:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(self.proc.pid, signal.SIGKILL)
        self.waiting.join(10)
        self.proc.stdin.close()


RUNNING: list = []  # the stack's executors this process started


class UsersExecutor(Daemon):
    """The user's job executor (JOB-01), a process of its own in HOME `home`, as its container starts it
    (executor_command, JOB-03), whose image's PATH, HOME and services' addresses (INST-90) are this process's environment `env`; its `answers`: it runs (it listens nowhere, JOB-05: ask a service that has a
    job for it whether it is connected)."""

    def __init__(self, home, env: dict | None = None, root: Path = REPO):
        super().__init__(home, env, name="executor", root=root)
        self.for_plans = False  # started beside the sandbox service, and no other yet: service_daemon()

        RUNNING.append(self)

    def argv(self) -> list[str]:
        return executor_command(self.root)

    def ready(self) -> None:
        assert has_executor(self.root), f"JOB-01, JOB-03: there is no job executor at {Path(self.root) / EXECUTOR}"

    def stop(self) -> None:
        super().stop()
        if self in RUNNING:
            RUNNING.remove(self)

    def start(self, wait: bool = True, **extra) -> "UsersExecutor":
        super().start(wait, **extra)
        if self not in RUNNING:
            RUNNING.append(self)
        return self

    def answers(self) -> bool:
        return self.proc is not None and self.proc.poll() is None


class RunsExecutor(UsersExecutor):
    """The job executor of the run `run`, a process of its own in HOME `home`, as the sandbox service starts it
    (JOB-02), its token in its environment (SVC-32). A sandbox service that answers in `home` must have the run open too (open_run without `executor`: it then
    starts none of its own), or it refuses this one for good, which ends (JOB-13); one that does not answer is only away."""

    def __init__(self, home, run: str, env: dict | None = None, root: Path = REPO):
        super().__init__(home, env, root)
        self.env["SANDBOX_SERVICE_TOKEN"] = token(home, f"executor@{run}")


def has_executor(root: Path = REPO) -> bool:
    return (Path(root) / EXECUTOR).is_file()


# --- the settings directory of a test ----------------------------------------------------------------

def settings_of(sb) -> Path:
    """The settings directory (SET-31) of a test that uses `sb`: a directory of its own beside HOME, made and named in `sb`'s environment. Never one that HOME, or
    anything else of the user's, lies in: the jobs of the stack's executor give nothing of the settings directory (ARCHITECTURE.md, The lock of a refreshed login), so
    the user's agents' directories and logins would be refused with it. What a shared fixture (support.plugins') put in `sb.tmp` as its settings directory
    is moved here."""
    folder = sb.tmp / "settings"
    if not folder.exists():
        folder.mkdir()
        for name in ("auth.json", "auth-files", "settings.json", "roles.json", "groups", "projects"):
            if (sb.tmp / name).exists():
                (sb.tmp / name).rename(folder / name)
    sb.env["SANDBOX_SETTINGS_DIR"] = str(folder)
    return folder


def apart(home, env: dict) -> None:
    """HOME does not lie in the settings directory `env` names (settings_of())."""
    settings = env.get("SANDBOX_SETTINGS_DIR")
    assert not settings or not Path(os.path.realpath(home)).is_relative_to(os.path.realpath(settings)), \
        f"the test's HOME {home} lies in its settings directory {settings}: see settings_of()"


# --- the autouse fixture ---------------------------------------------------------------------------

class Pending:
    """The test's credentials daemon, started just before its body (`daemon`, once it runs), and the
    plugin data service's, the sandbox service's, the agent service's, the polling service's and the
    credential proxy's where the checkout has them (`data`, `sandbox`, `agent`, `poll`, `credproxy`,
    once they run), and the user's job executor (`executor`)."""

    def __init__(self, sb):
        self.sb, self.daemon, self.data, self.sandbox, self.agent = sb, None, None, None, None
        self.poll, self.credproxy, self.executor = None, None, None
        self.root = REPO  # the checkout it runs in: a test may name its own (acceptance/checkout.py's)
        self.extra: dict = {}  # what its environment has besides the test's (a test may add to it)
        self.docker = ServicesDocker(sb)
        made = sb.config

        def config(*args, **how):
            """support.harness's, and what it wrote entered (entered.py), its project's file as the project PROJECT."""
            path = made(*args, **how)
            self.project(path)
            self.enter()
            return path
        sb.config, sb.write_config, sb.enter = config, made, self.enter  # the second: written alone, for a test that changes it before it is entered

    def folder(self) -> Path:
        """The directory of the test's that has what the user is to have entered."""
        return Path(self.sb.env.get("SANDBOX_SETTINGS_DIR") or self.sb.home / ".config/claude-sandbox")

    def project(self, path) -> None:
        """The project's file that support.harness wrote is there as the project PROJECT too, by which a run names it (CFG-20)."""
        there = self.folder() / "projects" / f"{entered.PROJECT}.json"
        if there.is_symlink() or there.resolve() == Path(path).resolve():
            return
        there.parent.mkdir(parents=True, exist_ok=True)
        there.write_text(Path(path).read_text())

    def enter(self) -> None:
        """What the test has written until now is what the services keep, once they answer: at the test's start, and again wherever a test has changed it. What no save takes is laid beside them."""
        if self.daemon is not None and self.sandbox is not None and self.folder().is_dir():
            entered.enter(self.daemon.home, self.folder(), lays=True)

    def keep_login(self, agent: str, data: bytes | str | None) -> None:
        """The agent service keeps this login of `agent` (None: none), as a sign-in left it (AGS-08): laid while that service is stopped, which is then as it was."""
        was = self.agent is not None and self.agent.proc is not None
        if was:
            self.agent.stop()
        entered.keep_login(self.sb.home, agent, data)
        if was:
            self.agent.start()

    def lay_authentications(self, entries: dict) -> None:
        """The authentication file holds this, which no save would take (an entry that lacks a field, say): laid while the credentials service is stopped."""
        (self.folder() / "auth.json").write_text(json.dumps(entries))
        if self.daemon is None or not entered.keeps(self.daemon.home):
            return
        self.daemon.stop()
        entered.store(self.daemon.home, "credentials").ask("record.put", {"collection": "authentications", "key": ["authentications"], "value": entries})
        self.daemon.start()

    @property
    def daemons(self) -> list:
        return [d for d in (self.daemon, self.data, self.sandbox, self.agent, self.poll, self.credproxy)
                if d is not None]

    @property
    def processes(self) -> list:
        """The daemons, and the user's job executor where the checkout has one."""
        return [*self.daemons, *([self.executor] if self.executor is not None else [])]

    def start(self, wait: bool = False) -> None:
        env = self.sb._env({**self.docker.env(), **self.extra})
        home = Path(env["HOME"])
        apart(home, env)
        folder = data_folder(self.root)
        if self.data is None and over_tcp(folder, self.root):
            prepare(home, env)
            self.data = Daemon(home, env, name=DATA, root=self.root, folder=folder).start(wait=wait)
        for attr, (folder, name) in (("sandbox", SANDBOX), ("agent", AGENT), ("poll", POLL), ("credproxy", CREDPROXY)):
            if getattr(self, attr) is None and over_tcp(folder, self.root):
                prepare(home, env)
                setattr(self, attr, Daemon(home, env, name=name, root=self.root, folder=folder).start(wait=wait))
        if self.executor is None and has_executor(self.root):
            prepare(home, env)
            self.executor = UsersExecutor(home, env, root=self.root).start(wait=wait)
        if self.daemon is not None or not over_tcp("credentials", self.root):
            return
        prepare(home, env)
        self.daemon = Daemon(home, env, root=self.root).start(wait=wait)

    def stop(self) -> None:
        for d in self.processes:
            d.stop()
        self.docker.close()

    def polling_again(self, env: dict) -> None:
        """The polling service and the user's job executor, which runs its jobs with its own environment (POLL-21), stopped
        and started again with `env`: a GITHUB_API_URL a test has set since, say."""
        for old in (self.poll, self.executor):
            if old is not None:
                old.stop()
        self.poll = Daemon(env["HOME"], env, name=POLL[1], root=self.root, folder=POLL[0]).start()
        self.executor = UsersExecutor(env["HOME"], env, root=self.root).start() if has_executor(self.root) else None

    def restart(self, **extra) -> None:
        """The daemon stopped and started again, `extra` added to its environment (libfaketime's, say), and the user's
        job executor, whose environment its jobs without a run have (SVC-44), with it;
        nothing where the checkout has no credentials service."""
        if self.daemon is not None:
            self.daemon.stop()
            self.daemon = None
        if self.executor is not None:
            self.executor.stop()
            self.executor = None
        self.extra.update(extra)
        self.start(wait=True)


def in_this_process(monkeypatch) -> None:
    """A stage that a test runs in its own process (support.harness, support.plugins' `hosted`) has what the user has entered as the test wrote it (support/entered.py), as such a stage has it of its run's plan: it asks no service."""
    from interfaces.driver.host import entered as the_drivers
    from support.entered import authentications, standing_in
    monkeypatch.setattr(the_drivers, "of", standing_in)
    monkeypatch.setattr(the_drivers, "credentials", lambda env: type("Credentials", (), {"entered": staticmethod(lambda: authentications(env))}))


@pytest.fixture(autouse=True)
def credentials_service(request):
    """The credentials service's daemon in the HOME of a test that uses `sb` (see the module's
    docstring); None for a test that does not. Every test gets a block of ports of its own first. A module or
    test may override it (a fixture of the same name) to have none, as a machine whose service does not run: it then
    uses `own_block`, for the ports."""
    block = new_block()
    try:
        if "sb" not in request.fixturenames:
            yield None
            return
        sb = request.getfixturevalue("sb")
        sb.env[ADDRESSES] = block.value
        in_this_process(request.getfixturevalue("monkeypatch"))
        pending = Pending(sb)
        request.node.stash[PENDING] = pending
        yield pending
        pending.stop()
    finally:
        drop_holds()
        drop_block(block)


@pytest.fixture
def own_block():
    """A block of ports of the test's own, for one whose `credentials_service` starts nothing."""
    block = new_block()
    yield block
    drop_holds()
    drop_block(block)


PENDING = pytest.StashKey[Pending]()


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_call(item):
    """Starts the test's pending daemon once every fixture has made the test's environment."""
    pending = item.stash.get(PENDING, None)
    if pending is not None:
        pending.start()
        # Answering before the body runs, which may rearrange HOME (its environment file among it):
        # a daemon that does not start is the test's to find, not this hook's.
        for d in pending.daemons:
            until(lambda: d.proc.poll() is not None or d.unsealed() or d.answers(), 20, 0.1)
        pending.enter()
    yield


# --- the plugin data service, as a test asks it ----------------------------------------------------

def ask(home, op: str, args: dict | None = None, identity: str | None = None, name: str = DATA):
    """One request to the service `name` answering in `home`, as `identity` (its token, SVC-29) or as
    the driver (none): its answer, after hello (SVC-15)."""
    with greeted(address_of(home, name), token(home, identity or "driver")) as w:
        return w.call(op, args or {})


def run_entries(home, plugin: str) -> dict:
    """Every run's entries of `plugin` in the plugin data service answering in `home`, as its polling
    job reaches them (DATA-05: `list` of the scope `run` without a run, each entry with its run's id):
    {(run, key): data}."""
    said = ask(home, "list", {"scope": "run"}, f"plugin:{plugin}")
    assert isinstance(said, dict) and "ok" in said, f"DATA-05: plugin:{plugin}'s list of every run's entries: {said}"
    found = {}
    for run, key in pairs(said["ok"]):
        got = ask(home, "get", {"scope": "run", "key": key, "run": run}, f"plugin:{plugin}")
        assert isinstance(got, dict) and "ok" in got, f"DATA-05: plugin:{plugin}'s get of {run}'s {key}: {got}"
        found[(run, key)] = got["ok"]
    return found


def pairs(listed) -> set:
    """`list`'s answer of every run's entries (DATA-05), {run: [key, …]} or [{"run", "key"}, …], as
    {(run, key)}."""
    if isinstance(listed, dict):
        assert all(isinstance(v, list) for v in listed.values()), f"DATA-05: {listed}"
        return {(r, k) for r, keys in listed.items() for k in keys}
    assert isinstance(listed, list) and all(isinstance(e, dict) and "run" in e and "key" in e for e in listed), \
        f"DATA-05: every run's entries, each with its run's id: {listed}"
    return {(e["run"], e["key"]) for e in listed}


def data_daemon(home, env: dict | None = None, root: Path = REPO) -> Daemon | None:
    """The plugin data service's daemon started in `home` (prepared as install.sh leaves it), where
    none answers there yet: the Daemon to stop, or None."""
    at_an_address(data_folder(root), root)
    try:
        with Wire(address_of(home, DATA), driver_token(home), timeout=5) as w:
            if "ok" in (w.call("hello") or {}):
                return None
    except OSError:
        pass
    env = dict(env if env is not None else {**os.environ, "HOME": str(home)})
    prepare(home, env)
    return Daemon(home, env, name=DATA, root=root, folder=data_folder(root)).start()


def service_daemon(home, which: tuple, env: dict | None = None, root: Path = REPO, executor: bool = True) -> Daemon | None:
    """The service `which` (SANDBOX, AGENT, POLL or CREDPROXY: its folder in src/services/, its directory) started in
    `home` (prepared as install.sh leaves it), where none answers there yet and the checkout has it:
    the Daemon to stop, or None. Beside a service whose jobs are the user's (the polling service's, the agent service's, the sandbox
    service's: a run's plan, USR-02) the user's job executor (JOB-01) is started too, where none of this process's runs in `home`, and
    stopped with it; not with `executor` false: the test has another in its place, for a service each (planning.py's Planner, polling.py's Stand)."""
    folder, name = which
    if manifest(folder, root) is None:
        return None
    at_an_address(folder, root)
    try:
        with Wire(address_of(home, name), driver_token(home), timeout=5) as w:
            if "ok" in (w.call("hello") or {}):
                return None
    except OSError:
        pass
    env = dict(env if env is not None else {**os.environ, "HOME": str(home)})
    prepare(home, env)
    d = Daemon(home, env, name=name, root=root, folder=folder).start()
    if executor and which in (POLL, AGENT, SANDBOX) and has_executor(root):
        running = executors_of(home)
        if not running:
            d.beside = UsersExecutor(home, env, root=root).start()
            d.beside.for_plans = which == SANDBOX
        elif which != SANDBOX and running[0].for_plans:  # it was there for the runs' plans alone: this service's from now on, and stopped with it
            d.beside, running[0].for_plans = running[0], False
    return d


def executors_of(home) -> list[UsersExecutor]:
    """The user's job executors this process started in `home` that run."""
    return [e for e in RUNNING if e.home == Path(home) and e.answers()]


def run_credentials(stage) -> Path:
    """The directory on this machine of the run's credentials, which a stage (support.plugins' `hosted`) has mounted at
    /run/credentials: a secret of the runtime port, `credentials/<run>` (CRED-01, SVC-40; its place: RTM-13)."""
    handed = [e for e in stage.spec.entries if e.split(":")[0] in ("mount", "volume", "secret") and "/run/credentials" in e.split(":")[1:3]]
    prefix = "secret:/run/credentials:credentials/"
    assert len(handed) == 1 and handed[0].startswith(prefix), \
        f"CRED-01, SVC-40: /run/credentials is not the run's credentials, a secret, mounted once: {handed}"
    return Path(stage.env["HOME"]) / STATE / "credentials/runs" / handed[0].removeprefix(prefix) / "credentials"


def host_environment(home, env) -> Path:
    """The shared harness's, and what install.sh leaves beside the environment file it writes (prepare()): the services'
    addresses in it, the driver's and the stack's executor's tokens. No program takes the addresses from the file (INST-90): `env`, which
    the test starts its own with, gets the test's where it has none."""
    file = harness_environment(home, env)
    if os.environ.get(ADDRESSES):
        env.setdefault(ADDRESSES, os.environ[ADDRESSES])
    prepare(home, dict(env))
    return file


def user_executor(home, env: dict | None = None, root: Path = REPO) -> UsersExecutor:
    """The user's job executor started in `home` (prepared as install.sh leaves it): to stop."""
    env = dict(env if env is not None else {**os.environ, "HOME": str(home)})
    prepare(home, env)
    assert has_executor(root), f"JOB-01, JOB-03: no job executor at {Path(root) / EXECUTOR}"
    return UsersExecutor(home, env, root=root).start()


new_block()  # this process's, until its first test has one: what a session's or a module's fixtures start answers there
