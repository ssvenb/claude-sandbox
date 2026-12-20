"""The sandbox's service daemons for acceptance tests (REQUIREMENTS.md › Services): a service started
as its systemd user unit starts it (the command its `src/services/<name>/service.json` gives, run in
the checkout, SVC-02, SVC-03), but straight from the test, since a test's HOME has no user manager;
and the service interface's wire spoken as any client would (SVC-14, SVC-23): one JSON line a request.

    service.json        {"name": "<unit>", "description": "…", "command": "<path in src/services/<name>/>"}
    hello's answer      {"ok": {"service": <name>, "v": 1, "ops": {<op>: {"args": {<arg>: {"type": <JSON
                        type>, "required": <bool>}}, "stream": <bool>, "callers": [<"driver" | "plugin" |
                        "agent" | "poll" | "container">…]}}}}
    a client's error    an exception with .kind (SVC-18) and .message (SVC-48)

`credentials_service` (an autouse fixture each acceptance folder whose tests run runs imports into its
conftest.py) has the credentials service's daemon, and the plugin data service's, the sandbox
service's, the agent service's, the polling service's and the credential proxy's where the checkout
has them (DATA_FOLDERS, SANDBOX, AGENT, POLL, CREDPROXY), answer
in the HOME of a test that uses `sb`, as
install.sh and systemd have it answer on a user's machine (SVC-03): its environment file and service
key written where install.sh writes them (INST-88, SVC-29), the daemon started just before the test's
body runs (with the test's environment as its fixtures left it), answering by then, and stopped after it. A checkout without
the service yet (no service.json) starts none.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import shlex
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest
from support.harness import REPO

STATE = ".local/state/claude-sandbox"  # SVC-10: under $HOME, whatever XDG_STATE_HOME says
ENVIRONMENT = ".config/claude-sandbox/environment"  # INST-88
KEY = f"{STATE}/service.key"  # SVC-29
DATA = "plugin-data"  # the plugin data service's directory (SVC-10)
DATA_FOLDERS = ("plugin_data", "plugin-data")  # its folder in src/services/ (SVC-02): the first is expected
SANDBOX = ("sandbox", "sessions")  # the sandbox service (part 3): its folder in src/services/, its directory (SVC-10)
AGENT = ("agent", "agent")  # the agent service (part 3): its folder, its directory
POLL = ("poll", "poll")  # the polling service (part 4): its folder in src/services/, its directory (POLL-23)
CREDPROXY = ("credproxy", "credproxy")  # the credential proxy (part 4): its folder, its directory (CPX-01)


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
    """The driver interface's job command of the checkout `root` (views.JOB of its own), which the
    installer adds to the unit's command of a service that runs jobs (service.json's `"jobs": true`)."""
    return [sys.executable, "-I", str(Path(root) / "src/interfaces/driver/host/views.py"), "job"]


def command(name: str = "credentials", root: Path = REPO) -> list[str]:
    """The service's command, as its unit runs it in the checkout `root`: service.json's `command`, a
    path in the service's folder (as a driver.json unit's command is in the driver's), followed, where
    service.json says `"jobs": true`, by the driver interface's job command (job_command(); the
    installer's service_command(), layer 5: no service names a path of layer 5's, ARCHITECTURE rule 7)."""
    found = manifest(name, root)
    assert found is not None, f"SVC-02: {manifest_file(name, root)} is missing"
    words = shlex.split(found["command"]) if isinstance(found["command"], str) else list(found["command"])
    program = Path(root) / "src/services" / name / words[0]
    if program.is_file() and not os.access(program, os.X_OK) and program.suffix == ".py":
        argv = [sys.executable, str(program), *words[1:]]
    else:
        argv = [str(program) if program.exists() else words[0], *words[1:]]
    return [*argv, *job_command(root)] if found.get("jobs") is True else argv


def state_dir(home, name: str = "credentials") -> Path:
    return Path(home) / STATE / name


def socket_of(home, name: str = "credentials") -> Path:
    return state_dir(home, name) / "daemon.sock"


def prepare(home, env: dict) -> None:
    """What install.sh leaves in HOME for the services: the environment file (PATH and, where `env`
    has it, SANDBOX_SETTINGS_DIR, and CLAUDE_SANDBOX_LOG where it is `debug`, INST-88) and the service
    key (32 random bytes, SVC-29), each the user's alone; each kept where it is there already."""
    home = Path(home)
    file = home / ENVIRONMENT
    if not file.exists() and not file.is_symlink():
        file.parent.mkdir(parents=True, exist_ok=True)
        lines = [f"{n}={env[n]}\n" for n in ("PATH", "SANDBOX_SETTINGS_DIR") if n in env]
        if env.get("CLAUDE_SANDBOX_LOG") == "debug":
            lines.append("CLAUDE_SANDBOX_LOG=debug\n")
        file.write_text("".join(lines))
        file.chmod(0o600)
    key = home / KEY
    if not key.exists() and not key.is_symlink():
        key.parent.mkdir(parents=True, exist_ok=True)
        key.parent.chmod(0o700)
        key.write_bytes(secrets.token_bytes(32))
        key.chmod(0o600)


def token(home, identity: str) -> str:
    """A caller's token (SVC-29): its identity, `.`, and the HMAC-SHA256 of the identity under the
    user's service key, in lowercase hexadecimal."""
    key = (Path(home) / KEY).read_bytes()
    return identity + "." + hmac.new(key, identity.encode(), hashlib.sha256).hexdigest()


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


class Daemon:
    """A service's daemon, started as its unit would start it, in HOME `home`, with `env` (else this
    process's environment with HOME `home`): `name` its directory's (SVC-10), `folder` its folder's in
    src/services/ where that is another (the plugin data service's: data_folder())."""

    def __init__(self, home, env: dict | None = None, name: str = "credentials", root: Path = REPO,
                 folder: str | None = None):
        self.home, self.name, self.root = Path(home), name, Path(root)
        self.folder = folder or name
        self.env = dict(env if env is not None else {**os.environ, "HOME": str(home)})
        self.env["HOME"] = str(home)
        for k in ("INVOCATION_ID", "XDG_CONFIG_HOME"):  # not in a unit; HOME's own config directory
            self.env.pop(k, None)
        self.proc: subprocess.Popen | None = None
        fd, out = tempfile.mkstemp(prefix="daemon-", suffix=".log")
        os.close(fd)  # its path alone: a descriptor kept per daemon would pile up over a test run
        self.out = Path(out)

    @property
    def socket(self) -> Path:
        return socket_of(self.home, self.name)

    @property
    def directory(self) -> Path:
        return state_dir(self.home, self.name)

    def start(self, wait: bool = True, **extra) -> "Daemon":
        self.stop()
        with open(self.out, "w") as out:
            self.proc = subprocess.Popen(command(self.folder, self.root), env={**self.env, **extra}, cwd="/",
                                         stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                                         start_new_session=True)
        if wait:
            assert until(self.answers, 20, 0.2), f"the {self.name} service did not answer at {self.socket}:\n{self.said()}"
        return self

    def said(self) -> str:
        return self.out.read_text(errors="replace") if self.out.exists() else ""

    def answers(self) -> bool:
        if self.proc is not None and self.proc.poll() is not None:
            return False
        try:
            with self.wire() as w:
                return w.call("hello").get("ok") is not None
        except OSError:
            return False

    def wire(self, tok: str | None = None) -> "Wire":
        return Wire(self.socket, tok)

    def token(self, identity: str) -> str:
        return token(self.home, identity)

    def kill(self, sig=signal.SIGKILL) -> None:
        if self.proc is not None and self.proc.poll() is None:
            os.kill(self.proc.pid, sig)
            self.proc.wait(10)

    def stop(self) -> None:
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
    """One connection to a service's socket (a long path reached through a short link to its
    folder: AF_UNIX paths are capped near 108 bytes). `.send` writes a request (a dict, as one JSON
    line, or raw bytes as they are); `.recv` reads one line, as JSON (None at the connection's end)."""

    def __init__(self, path: Path, tok: str | None = None, timeout: float = 30):
        self.tok = tok
        self.link = Path(tempfile.mkdtemp(prefix="w-", dir="/tmp")) / "d"
        self.link.symlink_to(Path(path).parent)
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(timeout)
        try:
            self.sock.connect(str(self.link / Path(path).name))
        except OSError:
            self.close()
            raise
        self.file = self.sock.makefile("rb")

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    def close(self):
        try:
            file = getattr(self, "file", None)
            if file is not None:
                file.close()  # the socket's descriptor goes once its file is closed too
            self.sock.close()
        finally:
            try:
                self.link.unlink()
                self.link.parent.rmdir()
            except OSError:
                pass

    def request(self, op: str, args: dict | None = None, **extra) -> dict:
        body = {"v": 1, "op": op, "args": args or {}}
        if self.tok is not None:
            body["token"] = self.tok
        return {**body, **extra}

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


# --- the autouse fixture ---------------------------------------------------------------------------

class Pending:
    """The test's credentials daemon, started just before its body (`daemon`, once it runs), and the
    plugin data service's, the sandbox service's, the agent service's, the polling service's and the
    credential proxy's where the checkout has them (`data`, `sandbox`, `agent`, `poll`, `credproxy`,
    once they run)."""

    def __init__(self, sb):
        self.sb, self.daemon, self.data, self.sandbox, self.agent = sb, None, None, None, None
        self.poll, self.credproxy = None, None
        self.root = REPO  # the checkout it runs in: a test may name its own (acceptance/checkout.py's)
        self.extra: dict = {}  # what its environment has besides the test's (a test may add to it)

    @property
    def daemons(self) -> list:
        return [d for d in (self.daemon, self.data, self.sandbox, self.agent, self.poll, self.credproxy)
                if d is not None]

    def start(self, wait: bool = False) -> None:
        env = self.sb._env(self.extra)
        home = Path(env["HOME"])
        folder = data_folder(self.root)
        if self.data is None and manifest(folder, self.root) is not None:
            prepare(home, env)
            self.data = Daemon(home, env, name=DATA, root=self.root, folder=folder).start(wait=wait)
        for attr, (folder, name) in (("sandbox", SANDBOX), ("agent", AGENT), ("poll", POLL), ("credproxy", CREDPROXY)):
            if getattr(self, attr) is None and manifest(folder, self.root) is not None:
                prepare(home, env)
                setattr(self, attr, Daemon(home, env, name=name, root=self.root, folder=folder).start(wait=wait))
        if self.daemon is not None or manifest("credentials", self.root) is None:
            return
        prepare(home, env)
        self.daemon = Daemon(home, env, root=self.root).start(wait=wait)

    def stop(self) -> None:
        for d in self.daemons:
            d.stop()

    def restart(self, **extra) -> None:
        """The daemon stopped and started again, `extra` added to its environment (libfaketime's, say);
        nothing where the checkout has no credentials service."""
        if self.daemon is not None:
            self.daemon.stop()
            self.daemon = None
        self.extra.update(extra)
        self.start(wait=True)


@pytest.fixture(autouse=True)
def credentials_service(request):
    """The credentials service's daemon in the HOME of a test that uses `sb` (see the module's
    docstring); None for a test that does not. A module or test may override it (a fixture of the
    same name) to have none, as a machine whose service does not run."""
    if "sb" not in request.fixturenames:
        yield None
        return
    pending = Pending(request.getfixturevalue("sb"))
    request.node.stash[PENDING] = pending
    yield pending
    pending.stop()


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
            until(lambda: d.proc.poll() is not None or d.answers(), 20, 0.1)
    yield


# --- the plugin data service, as a test asks it ----------------------------------------------------

def ask(home, op: str, args: dict | None = None, identity: str | None = None, name: str = DATA):
    """One request to the service `name` answering in `home`, as `identity` (its token, SVC-29) or as
    the driver (none): its answer, after hello (SVC-15)."""
    with Wire(socket_of(home, name), token(home, identity) if identity else None) as w:
        said = w.call("hello")
        assert isinstance(said, dict) and "ok" in said, f"SVC-15: hello answered {said}"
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
    try:
        with Wire(socket_of(home, DATA), timeout=5) as w:
            if "ok" in (w.call("hello") or {}):
                return None
    except OSError:
        pass
    env = dict(env if env is not None else {**os.environ, "HOME": str(home)})
    prepare(home, env)
    return Daemon(home, env, name=DATA, root=root, folder=data_folder(root)).start()


def service_daemon(home, which: tuple, env: dict | None = None, root: Path = REPO) -> Daemon | None:
    """The service `which` (SANDBOX, AGENT, POLL or CREDPROXY: its folder in src/services/, its directory) started in
    `home` (prepared as install.sh leaves it), where none answers there yet and the checkout has it:
    the Daemon to stop, or None."""
    folder, name = which
    if manifest(folder, root) is None:
        return None
    try:
        with Wire(socket_of(home, name), timeout=5) as w:
            if "ok" in (w.call("hello") or {}):
                return None
    except OSError:
        pass
    env = dict(env if env is not None else {**os.environ, "HOME": str(home)})
    prepare(home, env)
    return Daemon(home, env, name=name, root=root, folder=folder).start()
