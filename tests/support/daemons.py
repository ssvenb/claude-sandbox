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

from acceptance.services import ADDRESSES, Executor, drop_block, drop_holds, new_block, prepare, until
from services.interface import server, wire
from services.interface.wire import Error
from services.sandbox.host import contained, daemon
from support.runtime import Fake, Quiet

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
    started, before, quiet, following = [], set(threading.enumerate()), threading.Event(), []
    monkeypatch.setattr(Quiet, "__iter__", lambda self: (there for there in [self.there, None] if there is not None or quiet.wait() and False))  # to the test's end

    def start(service, fake=None, **more):
        """`fake`: that of the daemon before this one, whose workloads run on; False: none, but this machine's Docker."""
        if fake is not False and isinstance(service, daemon.Sandbox) and daemon.Runtime is RUNTIME:  # else the test's own stands in for the port
            service.fake = Fake(service)
            if fake is not None:
                service.fake.workloads, service.fake.networks, service.fake.deaf = fake.workloads, fake.networks, fake.deaf
        elif fake is False and isinstance(service, daemon.Sandbox):
            real = service._ask

            def ask(op, args, **how):
                answer = real(op, args, **how)
                if op == "workload.watch":
                    following.append(answer)  # this machine's Docker's goes on until it is closed
                return answer
            service._ask = ask
        service.start({**env, **more})
        started.append(service)
        threading.Thread(target=service.serve, daemon=True).start()
        return service
    yield start
    def over(*args, **more):
        raise Error("failed", "the test is over")
    monkeypatch.setattr(daemon, "UNTIE", 0.01)  # between two tries to remove what is asked for no more
    for service in reversed(started):
        service.stop()
        for name in ("ask", "_ask"):  # what still ends of its runs asks this machine's Docker nothing
            if hasattr(service, name):
                setattr(service, name, over)
    quiet.set()

    def ended() -> bool:
        """Whether nothing of a run still ends and no credential is refreshed any more, each such thread let go of what it waits for: one that waits on
        says what fails without the test's HOME, up to a minute later, in the middle of another test. (A connection's threads wait for its client, and say nothing.)"""
        for stream in list(following):
            stream.close()
        for service in started:
            for job in list(service.jobs.jobs.values()) if service.jobs is not None else ():
                service.jobs.ended(job, "the test is over")
            for stop in list(getattr(service, "refreshers", {}).values()):
                stop.set()
            if isinstance(service, daemon.Sandbox):
                service.contained.reached.set()
                for run in list(service.ending.values()):
                    run.gone.set()
            if hasattr(service, "fake"):
                for name in [n for n, w in list(service.fake.workloads.items()) if w["state"] == "running"]:
                    service.fake.ends(name)
                for watch in list(service.fake.watches):
                    watch.told.put(None)
        return not [t for t in threading.enumerate() if t not in before
                    and (getattr(getattr(t, "_target", None), "__module__", None) or "").startswith(("services.sandbox.", "services.credentials."))]
    assert until(ended, 20, 0.01), "a service of the test's goes on after it"


def followers(service) -> list:
    """The threads in which the sandbox service `service` follows the containers there are, and connects them."""
    return [t for t in threading.enumerate() if getattr(getattr(t, "_target", None), "__self__", None) is service.contained]


def following(service):
    """For a sandbox service of this process on a stand-in Docker, before it starts: what lets go of that Docker, called once the service is stopped and before the
    Docker is; one that follows it still says that it is gone, in the middle of another test. Its `.streams`: what the service follows."""
    streams, real = [], service._ask

    def ask(op, args, **how):
        answer = real(op, args, **how)
        if op == "workload.watch":
            streams.append(answer)
        return answer
    service._ask = ask

    def ended() -> bool:
        service.contained.reached.set()
        for stream in list(streams):
            stream.close()
        return not followers(service)

    def let_go():
        assert until(ended, 20, 0.01), "the service follows its containers still"
    let_go.streams = streams
    return let_go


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
