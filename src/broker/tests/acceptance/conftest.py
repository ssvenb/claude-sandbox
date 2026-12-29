"""Fixtures of the Docker broker's acceptance tests: a broker of the test's own on a real Docker."""
import json
import os
import pwd
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

from support.harness import REPO

from acceptance import real_docker
from acceptance.guard import LABEL
from acceptance.services import GUARD

ME = os.getuid()


class Broker:
    """The Docker broker (src/broker/broker.py) as a process of this user's, on a socket of its own, its networks from `cidr`
    (`--network-range`, INST-144); `engine`: a between.Between in the engine's place. `.ask(op, **args)` one request on its wire ({"v": 1, "op", "args"}):
    {"result"}, or {"error", "refused"? | "missing"?}."""

    def __init__(self, cidr: str, engine=None):
        self.folder, self.mark = Path(tempfile.mkdtemp(prefix="brk-", dir="/tmp")), secrets.token_hex(3)
        GUARD.removes(self.folder)  # killed, no test closes it
        GUARD.holds(LABEL, f"claude-sandbox.contract={self.mark}")
        self.labels, self.made = {"claude-sandbox.contract": self.mark}, []
        self.path = self.folder / "broker.sock"
        more = ["--docker", engine.docker(), "--docker-socket", engine.path] if engine is not None else []
        self.said = open(self.folder / "said", "w+")
        self.proc = subprocess.Popen([sys.executable, "-I", str(REPO / "src/broker/broker.py"), "--user", pwd.getpwuid(ME).pw_name, "--socket",
                                      str(self.path), "--stage-dir", str(self.folder / "stage"), "--no-bind", "--network-range", cidr, *more],
                                     stdout=self.said, stderr=subprocess.STDOUT)

    def up(self) -> None:
        end = time.monotonic() + 20
        while not (up := self.listens()) and self.proc.poll() is None and time.monotonic() < end:
            time.sleep(0.05)
        assert up and self.proc.poll() is None, \
            f"INST-144: the broker does not start with --network-range:\n{(self.folder / 'said').read_text()[-800:]}"

    def listens(self) -> bool:
        """Its socket is there a moment before it can be connected to."""
        with socket.socket(socket.AF_UNIX) as s:
            return s.connect_ex(str(self.path)) == 0

    def ask(self, op: str, **args) -> dict:
        self.up()
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(120)
            s.connect(str(self.path))
            s.sendall(json.dumps({"v": 1, "op": op, "args": args}).encode() + b"\n")
            return json.loads(s.makefile("rb").readline())

    def ok(self, op: str, **args):
        said = self.ask(op, **args)
        assert "result" in said or "exit" in said, f"SEC-105: {op} {args}: {said}"
        return said.get("result")

    def name(self, what: str) -> str:
        return f"claude-sandbox-bn-{self.mark}-{what}"

    def docker_name(self, what: str) -> str:
        """The network's name in Docker (ARCHITECTURE.md › The Docker broker)."""
        return f"cs-{ME}-{self.name(what)}"

    def network(self, what: str, **kind) -> str:
        self.ok("network.create", name=self.name(what), labels=self.labels, **kind)
        return self.name(what)

    def container(self, what: str, **more) -> str:
        """A container of the caller's that runs, made through the broker: its name."""
        name = self.name(what)
        self.ok("sandbox.create", name=name, image=real_docker.image(), entrypoint="python3", command=["/peer.py", "serve", what, "8000"],
                labels=self.labels, **more)
        self.ok("sandbox.start", id=name)
        return name

    def close(self) -> None:
        self.proc.kill()
        self.proc.wait(10)
        self.said.close()
        shutil.rmtree(self.folder, ignore_errors=True)
        mine = f"label=claude-sandbox.contract={self.mark}"
        for cid in real_docker.docker("ps", "--all", "--quiet", "--filter", mine).split():
            real_docker.docker("rm", "--force", cid, check=False)
        found = [n for n in real_docker.networks() if self.mark in n]
        for name in found:
            real_docker.docker("network", "rm", name, check=False)


@pytest.fixture
def brokers():
    """`brokers(engine=None)`: a Broker with a range of its own."""
    real_docker.needed()
    held, made = real_docker.Range(), []

    def go(engine=None):
        made.append(Broker(held.cidr, engine))
        made[-1].network_range = held.network
        return made[-1]
    yield go
    for b in made:
        b.close()
    held.release()


@pytest.fixture
def broker(brokers):
    return brokers()
