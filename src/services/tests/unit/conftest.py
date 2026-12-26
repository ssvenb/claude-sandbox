"""Fixtures of these unit tests: a block of ports of the test's own for the services' addresses (never the
manifests' own, 17810 to 17816), a HOME as install.sh leaves one, service daemons served in this process there,
and job executors played by the test."""
import base64
import json
import os
import shutil
import tempfile
import threading
from pathlib import Path

import pytest

from acceptance.services import ADDRESSES, Executor, drop_block, drop_holds, new_block, prepare
from services.interface import server, wire
from services.interface.wire import Error
from services.sandbox.host import contained, daemon
from support.runtime import Fake

RUNTIME = daemon.Runtime


@pytest.fixture(autouse=True)
def ports(monkeypatch):
    """The test's own block of ports (acceptance/services.py), in this process's environment: `ports.value` what
    CLAUDE_SANDBOX_SERVICES says of it; a daemon started in this process listens there, where its callers look for it, and not at its
    manifest's port (SVC-71)."""
    block = new_block()
    real = server.Service.start

    def start(self, environ=None):
        self.address = self.address or wire.address(self.name, environ)
        real(self, environ)
    monkeypatch.setattr(server.Service, "start", start)
    yield block
    drop_holds()
    drop_block(block)


@pytest.fixture
def home():
    """A HOME as install.sh leaves it for the services, its path short: a run socket's is at most 108 bytes."""
    path = Path(tempfile.mkdtemp(prefix="su-", dir="/tmp"))
    prepare(path, {"PATH": os.environ["PATH"]})
    yield path
    shutil.rmtree(path, ignore_errors=True)


@pytest.fixture
def env(home):
    """The environment of a daemon and of a client in that HOME."""
    return {"HOME": str(home), "PATH": os.environ["PATH"], ADDRESSES: os.environ[ADDRESSES]}


@pytest.fixture
def serve(env, monkeypatch):
    """serve(service, **more): the daemon started as its container starts it, but in this process, with `env` and `more`, until
    the test's end; the sandbox service on a runtime of the test's, its `.fake` (support/runtime.py). A run it has open stays so though nothing holds it: a test of the lapse sets UNHELD itself."""
    monkeypatch.setattr(server, "UNHELD", 600.0)
    monkeypatch.setattr(contained, "LEAVES", 0.0)  # no executor runs in the containers here, to end them
    started = []

    def start(service, fake=None, **more):
        """`fake`: that of the daemon before this one, whose workloads run on; False: none, but this machine's Docker."""
        if fake is not False and isinstance(service, daemon.Sandbox) and daemon.Runtime is RUNTIME:  # else the test's own stands in for the port
            service.fake = Fake(service)
            if fake is not None:
                service.fake.workloads, service.fake.networks, service.fake.deaf = fake.workloads, fake.networks, fake.deaf
        service.start({**env, **more})
        started.append(service)
        threading.Thread(target=service.serve, daemon=True).start()
        return service
    yield start
    def over(*args, **more):
        raise Error("failed", "the test is over")
    for service in reversed(started):
        service.stop()
        for name in ("ask", "_ask"):  # what still ends of its runs, a minute later in the middle of another test, asks this machine's Docker nothing
            if hasattr(service, name):
                setattr(service, name, over)


class Played:
    """A job executor (acceptance/services.py's) that answers each job by calling `answer(start)`, `start` being what it
    was handed: the value the job prints, or a pair of it and what the job writes to its standard error; SystemExit(why) as a job that fails so; an Error as one the executor killed or
    did not start. `.started` every start so far. Each job has a thread, so one may take its time."""

    def __init__(self, home, name, answer, identity="executor"):
        self.executor, self.reply, self.started = Executor(home, name, identity).ok(), answer, []
        self.telling = threading.Lock()  # one `job` request at a time
        threading.Thread(target=self._take, daemon=True).start()

    def _take(self):
        while not self.executor.ended.is_set():
            said = self.executor.said(0.2)
            if isinstance(said, dict) and "start" in said:
                self.started.append(said["start"])
                threading.Thread(target=self._run, args=(said["start"],), daemon=True).start()

    def _run(self, job):
        try:
            value = self.reply(job)
            value, err = value if isinstance(value, tuple) else (value, "")
            said = {"out": json.dumps(value), "err": err, "exit": 0}
        except SystemExit as e:
            said = {"err": f"{e.code}\n", "exit": 1}
        except Error as e:
            said = {"error": {"kind": e.kind, "message": e.message}}
        said = {k: base64.b64encode(v.encode()).decode() if k in ("out", "err") else v for k, v in said.items()}
        with self.telling:
            try:
                self.executor.tell(job, **said, last=True)
            except (OSError, ValueError):
                pass  # the service or the test is over

    def close(self):
        self.executor.close()


@pytest.fixture
def play(home):
    """play(name, answer, identity="executor"): a job executor of the test's, Played, connected to the service `name`."""
    played = []

    def start(name, answer, identity="executor"):
        played.append(Played(home, name, answer, identity))
        return played[-1]
    yield start
    for one in played:
        one.close()
