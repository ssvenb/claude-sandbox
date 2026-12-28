"""The delegation service (src/services/delegation, ORC-58) as a driver reaches it on the service
interface, for acceptance tests (REQUIREMENTS.md › Plugins › orchestrator, ORC-216, ORC-295): HOME's
service at its address (SVC-71), the driver's
ops, and the service and the driver that does what it is asked as two
processes of their own (Delegating), as the container of each starts it.

    open_run {run, env, starter}                   the driver's: the run's group, role, day and agent from
                                                   env (SANDBOX_GROUP, SANDBOX_ROLE, RUN_CREATED or RUN_DATE,
                                                   AGENT); `starter` the environment its sessions get:
                                                   no request of a run opened without it is taken
    delegation_serve {run?, max_sessions?, roles?, close?}
                                                   nothing: the run's requests are taken from now on (ORC-61);
                                                   close: true, no longer (ORC-62)
    close_run {run}                                the driver's
    the tools by name                              the run's container's, at the same address as the others', by
                                                   the key of container@<run> (SVC-26)

The container (Container) has the token at /run/claude-sandbox/token and the service's address in CLAUDE_SANDBOX_SERVICES (SBX-36). A test
runs the container's programs on this machine, where that path is not a test's to write: it names another directory in SANDBOX_HANDED, as the
containers of a run's own are told theirs (services/interface/wire.py's HANDED); without that variable the programs look at the path.
"""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from support.harness import REPO

from acceptance.services import (ADDRESSES, Daemon, Wire, address_of, close_run, driver_token, greeted, manifest, manifest_file,
                                 open_run, prepare, service_daemon, shown, token)
from acceptance.services import until as waiting
from acceptance import entered
from acceptance.planning import Planner, runs_as


def entering(home, folder, request):
    """What `folder` holds of the settings entered (entered.py) in HOME, whose sandbox service runs with the test's own executor (Planner) beside it: the credentials service and an executor of its own are started for it, stopped with
    the test. Answers how to enter it again, once the test has written something else there (`lays`: entered.enter()'s)."""
    service = service_daemon(home, (entered.CREDENTIALS, entered.CREDENTIALS), dict(os.environ))
    if service is not None:
        request.addfinalizer(service.stop)
        request.addfinalizer(Planner(home, name=entered.CREDENTIALS).stop)

    def enter(lays: bool = False) -> None:
        entered.enter(home, folder, lays)
    enter()
    return enter


class Driver:
    """The driver's side of HOME's delegation service, at its address with the driver's token, hello first."""

    def __init__(self, home: Path):
        self.home = Path(home)
        self.opened: list[str] = []

    @property
    def address(self) -> tuple[str, int]:
        return address_of(self.home, DELEGATION[1])

    def wire(self) -> Wire:
        """A connection of the driver's, hello said."""
        return greeted(self.address, token(self.home, "driver"))

    def call(self, op: str, args: dict):
        """The op's answer's `ok`, asserted to be one."""
        answer = self.ask(op, args)
        assert isinstance(answer, dict) and "ok" in answer, f"ORC-216: the driver's {op} {args.get('run')} answered {answer}"
        return answer["ok"]

    def ask(self, op: str, args: dict):
        """The op's answer as it is ({"ok"} or {"error"})."""
        try:
            w = greeted(self.address, token(self.home, "driver"))
        except OSError as e:
            raise AssertionError(f"ORC-58, ORC-216: nothing answers at {shown(self.address)} ({e})") from None
        with w:
            return w.call(op, args)

    def answers(self) -> bool:
        try:
            with Wire(self.address, driver_token(self.home), timeout=5) as w:
                return "ok" in (w.call("hello") or {})
        except (OSError, ValueError):
            return False

    def open(self, run: str, env: dict, max_sessions: int = 3, roles=()) -> "Container":
        """The run opened on the service (once), held open as its process holds it (SVC-76), and its requests taken
        (ORC-61): its container."""
        if run not in self.opened:
            said = open_run(self.home, run, env, DELEGATION[1], starter=starter_of(env))
            assert isinstance(said, dict) and "ok" in said, f"ORC-216: the driver's open_run {run} answered {said}"
            self.opened.append(run)
        self.call("delegation_serve", {"run": run, "max_sessions": max_sessions, "roles": list(roles)})
        return Container(self.home, run)

    def close(self, run: str) -> None:
        """The run's requests taken no longer, as its host stage asks at the run's end (ORC-62); the run stays open."""
        self.call("delegation_serve", {"run": run, "close": True})

    def close_all(self) -> None:
        for run in self.opened:
            try:
                close_run(self.home, run, DELEGATION[1])
            except (AssertionError, OSError):
                pass
        self.opened.clear()


class Container:
    """The agent's container of the run `run`, as the delegation service of HOME `home` meets it: what it was handed (SBX-36), and
    whatever a program in it may send."""

    def __init__(self, home, run: str):
        self.home, self.run, self.identity = Path(home), run, f"container@{run}"
        self.token = token(home, self.identity)
        self.folder = tempfile.TemporaryDirectory(prefix="handed-")  # gone with this object
        file = Path(self.folder.name) / "token"
        file.write_text(self.token)
        file.chmod(0o600)

    @property
    def address(self) -> tuple[str, int]:
        return address_of(self.home, DELEGATION[1])

    def env(self) -> dict:
        """The environment of its programs: the services it may call and no other (SBX-36), and where its token is."""
        where = ",".join(f"{name}={shown(address_of(self.home, name))}" for name in ("credproxy", DELEGATION[1]))
        env = {k: v for k, v in os.environ.items() if k not in ("DELEGATION_DIR", "SANDBOX_SERVICE_TOKEN")}
        return {**env, "SANDBOX_LIB": str(REPO / "src"), ADDRESSES: where, "SANDBOX_HANDED": self.folder.name}

    def wire(self, timeout: float = 30) -> Wire:
        """A connection of its own to the service, hello said."""
        return greeted(self.address, self.token, timeout)

    def raw(self, line: bytes) -> dict:
        """The service's answer to that line, past every check of the container's own programs."""
        with self.wire() as w:
            w.send(line)
            return w.recv()

    def ask(self, op: str, **args) -> dict:
        """The service's answer to one request: {"ok"} or {"error"}."""
        with self.wire(90) as w:
            return w.call(op, args)

    def taken(self) -> bool:
        """Whether its requests are taken (ORC-61): one of a good shape is answered with its result."""
        return "ok" in (self.ask("group") or {})


class Asked(threading.Thread):
    """One request of a run's container, on a connection of its own, after hello: `.answer()` waits for its
    answer; `.took` the seconds until it came. `beside`: what the request says beside its op and args."""

    def __init__(self, container: Container, op: str, beside: dict | None = None, **args):
        super().__init__(daemon=True)
        self.op, self.args, self.beside, self.said, self.took = op, args, beside or {}, None, None
        self.wire = container.wire(90)
        self.start()

    def run(self):
        began = time.monotonic()
        try:
            self.said = self.wire.call(self.op, self.args, **self.beside)
        except (OSError, ValueError) as e:
            self.said = f"{type(e).__name__}: {e}"
        self.took = time.monotonic() - began
        self.wire.close()

    def answer(self, within: float = 30):
        self.join(within)
        assert not self.is_alive(), f"{self.op}: no answer within {within} s"
        return self.said

    def failed(self, within: float = 30) -> str:
        """Its answer is an error of the kind `failed`: its message."""
        said = self.answer(within)
        assert isinstance(said, dict) and isinstance(said.get("error"), dict), f"{self.op} answered {said}"
        assert said["error"].get("kind") == "failed", f"{self.op}: not the kind failed: {said}"
        return said["error"]["message"]


def reaching(tool) -> None:
    """`tool(name)`, an agent's, reaches the delegation service and is answered: asked before a test's first use of the tools, so that no refusal a test
    waits for is that of a client which never got there."""
    said, failed = tool("group")
    assert not failed and "group" in said, f"SBX-36: the orchestrator's tools, with the container's token and the service's address, do not reach the delegation service: {said}"


RUNS_OWN = ("SANDBOX_GROUP", "SANDBOX_ROLE")  # what of a run's environment its sessions never get


def starter_of(env: dict) -> dict:
    """The run's starter's environment, as its driver hands it with open_run (`starter`): the one its
    sessions get, without the run's group and role."""
    return {k: v for k, v in env.items() if k not in RUNS_OWN}


def run_env(base: dict, group: str = "work", role: str = "lead", **more) -> dict:
    """A run's environment as its driver hands it with open_run: its group and role among it."""
    return {**base, "SANDBOX_GROUP": group, "SANDBOX_ROLE": role, **more}


# --- the two processes: the delegation service and its driver ----------------------------------------

DELEGATION = ("delegation", "delegation")  # the service's folder in src/services/ (SVC-02), its directory (SVC-10)
DRIVER_UNIT = "sudo journalctl -t claude-sandbox-orchestrator"  # what ORC-296 and ORC-297 have a refusal name: no unit any more, but where the lines of its container are (STK-11)
PROGRAM = next(p for p in sorted((REPO / "drivers").glob("*/main.py")) if re.search(r"^from .*\bimport\b.*\bdelegation\b", p.read_text(), re.M))  # what the container of the service's driver runs (STK-30)
STAND_INS = Path(__file__).resolve().parent / "orchestrator_driver.py"


def split() -> bool:
    """Whether the checkout has the delegation service as a service of its own (ORC-58: its
    service.json), apart from its driver; before that the driver's process is both."""
    return manifest(DELEGATION[0]) is not None


def needs_split() -> None:
    """For a test of what the two do between them: fails where they are one process still."""
    assert split(), (f"ORC-58, SVC-02: {manifest_file(DELEGATION[0])} is missing: the delegation service is no service of "
                     "layer 3, apart from its driver (ORC-295)")


class OrchestratorDriver:
    """The delegation service's driver (PROGRAM), a process of its own in HOME `home` with `env`: as its container starts it
    (that program, in this Python, run from /), or, with `set` ({name: value} of its module), its main() in a process that has them
    (orchestrator_driver.py). `command`: the argv of a session's run from now on (planning.py's runs_as, which the sandbox service of the
    test's block goes by). `.said()` what it wrote (its log is its standard error), over every start."""

    def __init__(self, home, env: dict, command: list[str] | None = None, set: dict | None = None):
        self.home, self.env = Path(home), {k: v for k, v in env.items() if k not in ("INVOCATION_ID", "XDG_CONFIG_HOME")}
        self.env["HOME"] = str(home)
        self.folder = tempfile.TemporaryDirectory(prefix="orchestrator-driver-")  # gone with this object
        folder = Path(self.folder.name)
        self.out, self.stand_ins = folder / "out", folder / "stand-ins.json"
        self.out.touch()
        self.set, self.proc = dict(set or {}), None
        self.stand_ins.write_text(json.dumps({"set": self.set}))
        if command:
            self.command(command)

    def command(self, argv: list[str]) -> None:
        """The argv of a session's run from now on, whether the driver runs or not."""
        runs_as(argv)

    def start(self, **extra) -> "OrchestratorDriver":
        argv = [sys.executable, *([str(STAND_INS), str(PROGRAM), str(self.stand_ins)] if self.set else [str(PROGRAM)])]
        with open(self.out, "a") as out:
            self.proc = subprocess.Popen(argv, env={**self.env, **extra}, cwd="/", stdin=subprocess.DEVNULL, stdout=out,
                                         stderr=subprocess.STDOUT, start_new_session=True)
        return self

    def said(self) -> str:
        return self.out.read_text(errors="replace")

    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def ended(self, within: float = 30):
        """Its exit status once it ended within `within` s, else None."""
        waiting(lambda: self.proc.poll() is not None, within, 0.1)
        return self.proc.poll()

    def kill(self) -> None:
        """SIGKILL: it says goodbye to no one."""
        os.killpg(self.proc.pid, signal.SIGKILL)
        self.proc.wait(10)

    def stop(self) -> None:
        if not self.running():
            return
        try:
            os.killpg(self.proc.pid, signal.SIGTERM)
            self.proc.wait(10)
        except (ProcessLookupError, subprocess.TimeoutExpired):
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            self.proc.wait(10)


class Delegating:
    """HOME's delegation service and its driver, each a process of its own as its container starts
    it, started with this process's environment: `.service` (acceptance/services.py's Daemon; None in a
    checkout whose driver's process is the service too), `.orchestrator` (an OrchestratorDriver),
    `.driver` the driver's side of the service. `command`, `set`: the driver's stand-ins;
    `begin` false: neither started yet (the test starts each: `.service.start()`, `.orchestrator.start()`)."""

    def __init__(self, home: Path, env: dict | None = None, command: list[str] | None = None, set: dict | None = None,
                 begin: bool = True):
        env = dict(os.environ if env is None else env)
        prepare(home, env)
        self.driver = Driver(home)
        self.service = Daemon(home, env, name=DELEGATION[1], folder=DELEGATION[0]) if split() else None
        self.orchestrator = OrchestratorDriver(home, env, command, set)
        if begin:
            self.start()

    def start(self) -> "Delegating":
        if self.service is not None:
            self.service.start()
        self.orchestrator.start()
        self.answering()
        return self

    def answering(self) -> None:
        assert waiting(lambda: not self.orchestrator.running() or self.driver.answers(), 20, 0.1) and self.driver.answers(), \
            f"ORC-59: nothing answers at {shown(self.driver.address)}:\n{self.said()}"

    @property
    def pids(self) -> set[int]:
        """The processes of the service and the driver."""
        return {p.pid for p in (self.orchestrator.proc, self.service and self.service.proc) if p}

    def said(self) -> str:
        return (self.service.said() if self.service is not None else "") + self.orchestrator.said()

    def restart(self) -> None:
        """Both stopped and started again, in the same HOME (an update)."""
        self.halt()
        self.start()

    def halt(self) -> None:
        self.orchestrator.stop()
        if self.service is not None:
            self.service.stop()

    def stop(self) -> None:
        self.driver.close_all()
        self.halt()
