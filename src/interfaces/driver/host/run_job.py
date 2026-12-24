"""Layer 5, the driver interface: a run on the sandbox service, as the run's process has it (runs.py). It opens the run
there, which starts the run's job executor and has it run the run's job (JOB-02, SBX-01: stages.py), holds it open for
as long as it runs (SVC-76), and relays what the job prints to its own output (SBX-20). It loads none of the
run's plugin or agent code itself (SVC-83).

    staged = RunJob(env, run, enabled, agent)
    staged.open()           the run opened and held
    staged.declarations()   what its plugins and agent declare, once the job has loaded them
    staged.go()             the job's hooks may run
    staged.container()      once its host stages are done: the command that builds the run's image and starts
                            its container (SBX-03), and what they handed it ({command, entries, build});
                            Die with why where one stopped the run
    staged.close()          the run over: its job runs its exit hooks and ends (SBX-04), then this returns
"""
from __future__ import annotations

import base64
import os
import queue
import sys
import threading
import time
from pathlib import Path

from common.host import Die, warn
from interfaces.service.host import sandbox as session_client
from interfaces.service.host.client import Error, Unreachable
from interfaces.service.host.sandbox import RunSandbox

from .holds import Hold
from .stage import signals_deferred

COMPONENT = "sandbox"  # a run's own (runs.COMPONENT)
EXECUTOR = [sys.executable, "-I", str(Path(__file__).resolve().parent / "executor.py")]  # the run's job executor's command (JOB-02)
# What runs.py hands the host stages alone, and none of what the run starts after them.
STAGE_ONLY = ("PROJECT_CONFIG_JSON", "AGENT_DIR", "ENABLED_PLUGINS", "RESUME", "WORKSPACE_MIRRORS")
WAIT = 30  # seconds a call that waits for the run's job waits at most
SWEEP_WAIT = 2  # seconds the sandbox service has to say which runs have a session: where it does not, no mirror is swept
AWAY = 60  # seconds the run's process waits for a sandbox service that went (a restart) to answer again


def running_runs(env=None) -> list[str] | None:
    """The run ids of the sessions running in the session daemon, or None where it cannot tell which:
    then nothing is swept (MIR-11)."""
    held = session_client.Client(env=env)
    held.service.wait = SWEEP_WAIT
    try:
        return sorted({s["run_id"] for s in held.list() if s.get("exit") is None})
    except (session_client.Failed, OSError, KeyError, TypeError, ValueError):
        return None


def stage_env_after(env: dict) -> dict:
    """The stage's environment without what the stages alone are handed: what the run goes on with."""
    return {k: v for k, v in env.items() if k not in STAGE_ONLY}


class RunJob:
    """The run on the sandbox service, as the driver (its process, runs.py): `env` the stage's
    environment, `run` its id on the services, `enabled` its plugins, `agent` its agent."""

    def __init__(self, env: dict, run: str, enabled: list, agent):
        self.env, self.run = dict(env), run
        self.plugins = [{"name": p.name, "sibling": bool(p.sibling)} for p in enabled]
        self.agent = agent.name
        self.service = RunSandbox(None, self.env)
        self.opened = self.hold = None

    def open(self) -> dict:
        """open_run (SVC-34): the run's executor started, and its job under it (JOB-02, SBX-01); the run held from
        then on, what its job prints relayed to this process's own output (SBX-20). A service that does not answer
        stops the run (SVC-09)."""
        if self.opened is None:
            try:
                self.opened = self.service.open_run(self.run, self.env, self.plugins, self.agent, EXECUTOR)
                self.relay = Relay()
                self.hold = Hold(self.service.client, self.run, self.relay.heard)
            except Error as e:
                raise Die(e.message) from None
        return self.opened

    def declarations(self) -> dict:
        """What the run's agent.py and plugin.py ones declare for the credentials service, once the run's
        job has loaded them ({credentials, providers}: CRED-13): this process loads none (SEC-28: the
        run's code runs in its job alone). Die with why one could not be loaded (AGT-80, PLG-16, CRED-08)."""
        return self._waiting(self.service.declarations)

    def go(self) -> None:
        """The run open on the services its hooks call: the job's hooks may run now, told which runs still have a
        session, for the mirrors of the others (MIR-11)."""
        try:
            self.service.go(self.run, running_runs(self.env))
        except Error as e:
            raise Die(e.message) from None

    def container(self) -> dict:
        """Asks for the run's container once its host stages are done (SBX-03): {command, entries, build},
        the container program's command and what the run's hooks handed the sandbox. Die with what stopped them."""
        return self._waiting(self.service.container)

    def _waiting(self, ask) -> dict:
        """`ask(run, wait)`'s answer once it has one; Die with what the service failed with."""
        away = None
        while True:
            try:
                said = ask(self.run, WAIT)
                away = None
            except Unreachable as e:
                away = away or time.monotonic()  # the service restarts: its job and the run went on (SVC-38)
                if time.monotonic() - away > AWAY:
                    raise Die(e.message) from None
                continue
            except Error as e:
                raise Die(e.message) from None
            if said is not None:
                return said

    def close(self, why: str | None = None) -> None:
        """close_run (SVC-35): answered once the job's exit hooks ran (SBX-04); what it printed is
        relayed to the last. `why`: the run's start was abandoned, and why (LOG-18)."""
        if self.opened is None:
            return
        with signals_deferred():  # a signal meanwhile (a stop after a hang-up) waits for the exit hooks (PLG-42)
            if self.hold is not None:
                self.hold.closing()
            try:
                self.service.close_run(self.run, why)
            except Error as e:
                warn(COMPONENT, e.message)
            if self.hold is not None:
                self.hold.finish()
                self.relay.stop()


class Relay:
    """What the run's job prints, as the sandbox service hands it on, written to this process's own standard output and
    error, by a thread of its own: one that does not take it for a while holds up nothing else (its hold on the run)."""

    def __init__(self):
        self.parts: queue.Queue = queue.Queue()
        self.thread = threading.Thread(target=self._write, daemon=True, name="relay")
        self.thread.start()

    def heard(self, event) -> None:
        if isinstance(event, dict):
            for which, fd in (("out", 1), ("err", 2)):
                if which in event:
                    self.parts.put((fd, base64.b64decode(event[which])))

    def _write(self) -> None:
        while (part := self.parts.get()) is not None:
            fd, data = part
            try:
                while data:
                    data = data[os.write(fd, data):]
            except OSError:
                pass  # nobody reads it any more

    def stop(self) -> None:
        self.parts.put(None)
        self.thread.join(5)
