"""The delegation service (src/services/delegation, ORC-58) as a driver reaches it on the service
interface, for acceptance tests (REQUIREMENTS.md › Plugins › orchestrator, ORC-216, ORC-295): HOME's
service at its address (SVC-71), the driver's
ops, and the service and the orchestrator driver (drivers/orchestrator, ORC-76) as two processes of
their own (Delegating), as their units start them.

    open_run {run, env, starter}                   the driver's: the run's group, role, day and agent from
                                                   env (SANDBOX_GROUP, SANDBOX_ROLE, RUN_CREATED or RUN_DATE,
                                                   AGENT); `starter` the environment its sessions get (ORC-67):
                                                   a run opened without it is served no socket
    delegation_serve {run?, max_sessions?, roles?, close?}
                                                   {dir}: the run's socket (delegation.SOCKET) in it, which the
                                                   container has at /run/delegation; close: true closes it
    close_run {run}                                the driver's
    the run's socket                               hello, then the tools of ORC-55 by name, as container@<run>,
                                                   without a handshake (SVC-26, SVC-39: until part 4.4)
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

from support.harness import REPO

from acceptance.services import (STATE, Daemon, Wire, address_of, close_run, driver_token, greeted, manifest, manifest_file,
                                 open_run, prepare, shown, token)
from acceptance.services import until as waiting

DIRECTORY = f"{STATE}/delegation"  # ORC-59, SVC-10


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

    def open(self, run: str, env: dict, max_sessions: int = 3, roles=()) -> str:
        """The run opened on the service (once), held open as its process holds it (SVC-76), and its socket served
        (ORC-61): the directory answered."""
        if run not in self.opened:
            said = open_run(self.home, run, env, DELEGATION[1], starter=starter_of(env))
            assert isinstance(said, dict) and "ok" in said, f"ORC-216: the driver's open_run {run} answered {said}"
            self.opened.append(run)
        return self.call("delegation_serve", {"run": run, "max_sessions": max_sessions, "roles": list(roles)})["dir"]

    def close(self, run: str) -> None:
        """The run's socket closed, as its host stage closes it at the run's end (ORC-62); the run stays open."""
        self.call("delegation_serve", {"run": run, "close": True})

    def close_all(self) -> None:
        for run in self.opened:
            try:
                close_run(self.home, run, DELEGATION[1])
            except (AssertionError, OSError):
                pass
        self.opened.clear()


RUNS_OWN = ("SANDBOX_GROUP", "SANDBOX_ROLE")  # what of a run's environment its sessions never get (ORC-67)


def starter_of(env: dict) -> dict:
    """The run's starter's environment, as its driver hands it with open_run (`starter`): the one its
    sessions get (ORC-67), without the run's group and role."""
    return {k: v for k, v in env.items() if k not in RUNS_OWN}


def run_env(base: dict, group: str = "work", role: str = "lead", **more) -> dict:
    """A run's environment as its driver hands it with open_run: its group and role among it."""
    return {**base, "SANDBOX_GROUP": group, "SANDBOX_ROLE": role, **more}


# --- the two processes: the delegation service and the orchestrator driver --------------------------

DELEGATION = ("delegation", "delegation")  # the service's folder in src/services/ (SVC-02), its directory (SVC-10)
SERVICE_UNIT = "claude-sandbox-delegation.service"  # ORC-58
DRIVER_UNIT = "claude-sandbox-orchestrator.service"  # ORC-76
DRIVER_FOLDER = REPO / "drivers/orchestrator"
STAND_INS = Path(__file__).resolve().parent / "orchestrator_driver.py"


def split() -> bool:
    """Whether the checkout has the delegation service as a service of its own (ORC-58: its
    service.json), apart from the orchestrator driver; before that the driver's process is both."""
    return manifest(DELEGATION[0]) is not None


def needs_split() -> None:
    """For a test of what the two do between them: fails where they are one process still."""
    assert split(), (f"ORC-58, SVC-02: {manifest_file(DELEGATION[0])} is missing: the delegation service is no service of "
                     "layer 3 with a unit of its own, apart from the orchestrator driver (ORC-76, ORC-295)")


def driver_command() -> list[str]:
    """The orchestrator driver's unit's command, as driver.json declares it (ORC-76)."""
    [unit] = [u for u in json.loads((DRIVER_FOLDER / "driver.json").read_text())["units"] if u["name"] == DRIVER_UNIT]
    return [str(DRIVER_FOLDER / unit["command"])]


class OrchestratorDriver:
    """The orchestrator driver, a process of its own in HOME `home` with `env`: as its unit starts it
    (driver.json's command, run from /), or, with stand-ins (`command`: the argv of a session's run,
    `set`: {name: value} of its module), its main() in a process that has them
    (orchestrator_driver.py). `.said()` what it wrote (its log is its standard error), over every start."""

    def __init__(self, home, env: dict, command: list[str] | None = None, set: dict | None = None):
        self.home, self.env = Path(home), {k: v for k, v in env.items() if k not in ("INVOCATION_ID", "XDG_CONFIG_HOME")}
        self.env["HOME"] = str(home)
        self.folder = tempfile.TemporaryDirectory(prefix="orchestrator-driver-")  # gone with this object
        folder = Path(self.folder.name)
        self.out, self.stand_ins = folder / "out", folder / "stand-ins.json"
        self.out.touch()
        self.set, self.proc = dict(set or {}), None
        self.command(command)

    def command(self, argv: list[str] | None) -> None:
        """The argv of a session's run from now on, in the running driver too."""
        self.argv = argv
        self.stand_ins.write_text(json.dumps({"command": argv, "set": self.set}))

    def start(self, **extra) -> "OrchestratorDriver":
        argv = [sys.executable, str(STAND_INS), str(self.stand_ins)] if self.argv or self.set else driver_command()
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
    """HOME's delegation service and orchestrator driver, each a process of its own as its unit starts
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
