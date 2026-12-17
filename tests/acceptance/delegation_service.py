"""The delegation service (drivers/orchestrator) as a driver reaches it on the service interface, for
acceptance tests (REQUIREMENTS.md › Plugins › orchestrator, ORC-215; part 4 of the services' redesign):
HOME's service on its socket ($HOME/.local/state/claude-sandbox/delegation/daemon.sock, ORC-59), the
driver's ops, and the service run in the test's own process where what the test stands in for must
hold in it.

    open_run {run, pid, env, job?, starter}        the driver's: the run's group, role, day and agent from
                                                   env (SANDBOX_GROUP, SANDBOX_ROLE, RUN_CREATED or RUN_DATE,
                                                   AGENT); `starter` the environment its sessions get (ORC-67):
                                                   a run opened without it is served no socket
    delegation_serve {run?, max_sessions?, roles?, close?}
                                                   {dir}: the run's socket (delegation.SOCKET) in it, which the
                                                   container has at /run/delegation; close: true closes it
    close_run {run}                                the driver's
    the run's socket                               hello, then the tools of ORC-55 by name, as container@<run>
"""
from __future__ import annotations

import os
import threading
from pathlib import Path

from acceptance.services import STATE, Wire
from acceptance.services import until as waiting

DIRECTORY = f"{STATE}/delegation"  # ORC-59, SVC-10


class Driver:
    """The driver's side of HOME's delegation service, on its socket (no token), hello first."""

    def __init__(self, home: Path):
        self.socket = Path(home) / DIRECTORY / "daemon.sock"
        self.opened: list[str] = []

    def call(self, op: str, args: dict):
        """The op's answer's `ok`, asserted to be one."""
        answer = self.ask(op, args)
        assert isinstance(answer, dict) and "ok" in answer, f"ORC-215: the driver's {op} {args.get('run')} answered {answer}"
        return answer["ok"]

    def ask(self, op: str, args: dict):
        """The op's answer as it is ({"ok"} or {"error"})."""
        try:
            w = Wire(self.socket, timeout=30)
        except OSError as e:
            raise AssertionError(f"ORC-59, ORC-215: nothing answers at {self.socket} ({e})") from None
        with w:
            hello = w.call("hello")
            assert isinstance(hello, dict) and "ok" in hello, f"SVC-15: hello answered {hello}"
            return w.call(op, args)

    def answers(self) -> bool:
        try:
            with Wire(self.socket, timeout=5) as w:
                return "ok" in (w.call("hello") or {})
        except (OSError, ValueError):
            return False

    def open(self, run: str, env: dict, pid: int | None = None, max_sessions: int = 3, roles=()) -> str:
        """The run opened on the service (once) and its socket served (ORC-61): the directory answered."""
        if run not in self.opened:
            self.call("open_run", {"run": run, "pid": pid or os.getpid(), "env": dict(env), "starter": starter_of(env)})
            self.opened.append(run)
        return self.call("delegation_serve", {"run": run, "max_sessions": max_sessions, "roles": list(roles)})["dir"]

    def close(self, run: str) -> None:
        """The run's socket closed, as its host stage closes it at the run's end (ORC-62); the run stays open."""
        self.call("delegation_serve", {"run": run, "close": True})

    def close_all(self) -> None:
        for run in self.opened:
            try:
                self.call("close_run", {"run": run})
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


class InProcess:
    """HOME's delegation service in this test's process (so that what the test stands in for, a run's
    command, its looks' pace, holds in it): drivers/orchestrator/main.py's service(held), started with
    this process's environment, serving in a thread of its own until stop(). `main`: the module as the
    test loaded it (support.harness.load), so that what the test set on it holds."""

    def __init__(self, main, held, home: Path):
        assert hasattr(main, "service"), \
            "ORC-58, ORC-215: no delegation service on the service interface (drivers/orchestrator/main.py's service())"
        self.svc = main.service(held)
        self.svc.start(dict(os.environ))
        self.thread = threading.Thread(target=self.svc.serve, daemon=True)
        self.thread.start()
        self.driver = Driver(home)
        assert waiting(self.driver.answers, 20, 0.1), f"ORC-59: nothing answers at {self.driver.socket}"

    def stop(self) -> None:
        self.driver.close_all()
        self.svc.stop()
        self.thread.join(10)
