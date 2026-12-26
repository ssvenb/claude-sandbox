"""These tests run no sandbox service: what the driver interface keeps is asked of the storage port in this process
(tests/support/records.py). Each has a block of ports of its own (acceptance/services.py), in this process's environment
and in `sb`'s, so that no service it starts or asks for is at the addresses the manifests give (17810 to 17816)."""
import os
import shutil
import socket
import stat
import tempfile
import threading
from pathlib import Path

import pytest
from acceptance.services import ADDRESSES, SANDBOX, Daemon, StandIn, own_block, prepare  # noqa: F401
from interfaces.service.host import client
from support import plans


@pytest.fixture(autouse=True)
def _records_here(records_here):
    pass


@pytest.fixture(autouse=True)
def _own_ports(request, own_block):  # noqa: F811
    if "sb" in request.fixturenames:
        request.getfixturevalue("sb").env[ADDRESSES] = own_block.value


@pytest.fixture(autouse=True)
def _own_tokens(monkeypatch):
    """No token this process was handed (client.hold) is another test's."""
    monkeypatch.setattr(client, "_held", {})


@pytest.fixture
def services_home(own_block):  # noqa: F811
    """A HOME of its own (a short path) as install.sh leaves it for the services, none of them running; `.env`: the
    environment of a client and of a daemon there."""
    class Home:
        path = Path(tempfile.mkdtemp(prefix="rs-", dir="/tmp"))
        env = {"HOME": str(path), "PATH": os.environ["PATH"], ADDRESSES: own_block.value}
    prepare(Home.path, Home.env)
    yield Home
    shutil.rmtree(Home.path, ignore_errors=True)


def _at(fd: int, path: str) -> bool:
    """Whether the descriptor is a connection made at the unix socket `path`."""
    try:
        if not stat.S_ISSOCK(os.fstat(fd).st_mode):
            return False
        with socket.socket(fileno=os.dup(fd)) as same:
            return same.family == socket.AF_UNIX and same.getsockname() == path
    except OSError:  # closed since
        return False


@pytest.fixture
def sandbox_home(services_home):
    """The sandbox service's daemon in such a HOME, a process of its own on a stand-in Docker, `.docker` (stop() and start(): its
    container made anew, its runs taken back); `.env_of_runs`: the environment of a run there; `.descriptors()`: how many this process
    has open but for that Docker's, whose engine is in it and which the daemon asks whenever it likes."""
    with plans.docker() as docker:
        d = Daemon(services_home.path, {**os.environ, **services_home.env, **docker.named}, name=SANDBOX[1], folder=SANDBOX[0]).start()
        d.env_of_runs, d.docker = dict(services_home.env), docker
        d.descriptors = lambda: sum(not _at(int(fd), docker.named["DOCKER_HOST"].removeprefix("unix://")) for fd in os.listdir("/proc/self/fd"))
        yield d
        d.stop()


def declared(name: str) -> dict:
    """The ops the service `name` declares, as its hello lists them: its daemon made here, and never started."""
    from importlib import import_module
    module, made = {"sandbox": ("sandbox", "Sandbox"), "agent": ("agent", "Agent"), "credentials": ("credentials", "Credentials"),
                    "plugin-data": ("plugin_data", "PluginData"), "credproxy": ("credproxy", "CredentialProxy"),
                    "delegation": ("delegation", "Delegation"), "poll": ("poll", "Poll")}[name]
    return getattr(import_module(f"services.{module}.host.daemon"), made)().hello()["ops"]


@pytest.fixture
def declared_ops():
    """declared_ops(name): the ops the service `name` declares (declared)."""
    return declared


@pytest.fixture
def stand_in(services_home):
    """stand_in(name, answer, **how): a server of the test's at the address of the service `name` of services_home, its
    handshake right, its ops those the service declares, each request but hello answered by answer(request)
    (acceptance/services.py's StandIn), until the test's end."""
    standing = []

    def stand(name, answer=None, **how):
        standing.append(StandIn(services_home.path, name, **{"ops": declared(name), **how}, answer=answer).__enter__())
        return standing[-1]
    yield stand
    for one in standing:
        one.__exit__(None, None, None)


@pytest.fixture
def run_service(stand_in):
    """run_service(name, fails={}): the service `name` stood in for as a run has it: open_run answers a directory, hold_run
    holds until close_run (its stream ends then), each op of `fails` answers that Error instead."""
    def stand(name, fails=None):
        over, fails = threading.Event(), dict(fails or {})

        def holding():
            yield {"ok": {}}
            over.wait(60)
            yield {"end": True}

        def answer(request):
            op = request["op"]
            if op in fails:
                return fails[op].answer()
            if op == "hold_run":
                return holding()
            if op == "close_run":
                over.set()
            return {"ok": {"dir": "/d", **({"credentials": "/d/credentials"} if name == "credentials" else {})} if op == "open_run" else None}
        return stand_in(name, answer)
    return stand
