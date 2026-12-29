"""A real Docker for the acceptance tests of the runtime port, the broker's networks and the runs' networks (REQUIREMENTS.md › Runtime
port, › Networks; SEC-105, SEC-106): what containers can reach is what an engine makes of a request, which no stand-in says.

    needed()        skips the test where this machine has no Docker Engine 28.0 or later (INST-08) of the user's own (its socket);
                    in CI, whose runners have one, fails instead: a check that quietly does not run is none
    IMAGE, image()  the image every workload here is of, built once: Python on Alpine with peer.py (PEER) in it, labelled as one
                    the sandbox's run built, so that the sandbox may use it
    Range()         an address range nobody else has while it is held (a /20 of 10.224.0.0/12), for the networks of one test
    reach(…)        whether a process of this machine opens a connection to an address and port, and what it is told there
    Outside()       a listener on this machine, for containers to reach or not: at `.addresses`, each of its own but loopback's
    docker(…)       the engine asked straight, for what a test reads back of it; what it makes has OURS, by which it goes with these tests where they are killed (guard.py)

PEER, in a container: `python3 /peer.py serve NAME PORT…` listens on each and says NAME to whoever connects; `connect HOST PORT`
prints `reached <what it was told>` or `failed <why>`; `talk` prints a numbered line for each it reads, its terminal's size and the signals it gets."""
from __future__ import annotations

import fcntl
import functools
import ipaddress
import json
import os
import random
import secrets
import shutil
import socket
import subprocess
import tempfile
import threading
from pathlib import Path

import pytest

from acceptance.guard import LABEL, RANGE
from acceptance.services import GUARD

NEEDED = (28, 0)  # INST-08, INST-146
IMAGE = "claude-sandbox-contract:1"
LABELS = {"claude-sandbox.inputs": "contract"}
OURS = f"claude-sandbox-test-run={os.getpid()}-{secrets.token_hex(4)}"
POOL = ipaddress.ip_network("10.224.0.0/12")
PLACE = Path(tempfile.gettempdir()) / f"claude-sandbox-test-docker-{os.getuid()}"

PEER = r'''
import os, signal, socket, sys, threading, time

def serve(name, port):
    s = socket.create_server(("::", port), family=socket.AF_INET6, dualstack_ipv6=True) if os.path.exists("/proc/net/if_inet6") else socket.create_server(("", port))
    while True:
        c, _ = s.accept()
        try:
            c.sendall(name.encode())
        except OSError:
            pass
        c.close()

def connect(host, port):
    try:
        with socket.create_connection((host, int(port)), 4) as s:
            print("reached", s.recv(200).decode(errors="replace"))
    except OSError as e:
        print("failed", type(e).__name__, e)

def talk():
    def say(text):
        os.write(1, (text + "\n").encode())
    def sized(*_):
        say("size %d %d" % tuple(os.get_terminal_size(0)[::-1]))
    signal.signal(signal.SIGUSR1, lambda *_: say("signal USR1"))
    if os.isatty(0):
        signal.signal(signal.SIGWINCH, sized)
    say("ready")
    n = 0
    for line in iter(sys.stdin.readline, ""):
        line = line.strip()
        if line == "bye":
            os.write(2, b"on the other output\n")
            sys.exit(7)
        n += 1
        say("%d %s" % (n, line))
    say("end of input")
    sys.exit(3)

if sys.argv[1] == "serve":
    for port in sys.argv[3:]:
        threading.Thread(target=serve, args=(sys.argv[2], int(port)), daemon=True).start()
    print("ready", flush=True)
    signal.signal(signal.SIGTERM, lambda *_: os._exit(0))
    while True:
        time.sleep(3600)
elif sys.argv[1] == "connect":
    connect(*sys.argv[2:])
else:
    talk()
'''


def docker(*args: str, check: bool = True, input: str | None = None, timeout: int = 300) -> str:
    makes = next((n for n, how in ((1, ("run",)), (1, ("create",)), (2, ("network", "create"))) if args[:n] == how), 0)
    if makes:
        GUARD.holds(LABEL, OURS)
        args = (*args[:makes], "--label", OURS, *args[makes:])
    done = subprocess.run(["docker", *args], capture_output=True, text=True, input=input, timeout=timeout,
                          # The engine's own builder, whatever one CI's image job made: what it builds is there to run.
                          env={**{k: v for k, v in os.environ.items() if k not in ("DOCKER_HOST", "DOCKER_CONTEXT")}, "BUILDX_BUILDER": "default"})
    assert not check or done.returncode == 0, f"docker {' '.join(args)}: {done.stderr}"
    return done.stdout


@functools.cache
def engine() -> str | None:
    """The version of this machine's Docker Engine; None where none answers this user."""
    if shutil.which("docker") is None:
        return None
    try:
        return docker("version", "--format", "{{.Server.Version}}", timeout=30).strip() or None
    except (AssertionError, subprocess.TimeoutExpired):
        return None


def needed() -> None:
    found = engine()
    good = found is not None and tuple(int(p) for p in found.split("-")[0].split(".")[:2]) >= NEEDED
    if not good:
        why = f"Docker Engine {'.'.join(map(str, NEEDED))} or later is needed, and this machine has {found or 'none for this user'}"
        assert not os.environ.get("CI"), why
        pytest.skip(why)


@functools.cache
def image() -> str:
    """IMAGE, built where it is not there yet (one process of the tests' at a time)."""
    PLACE.mkdir(mode=0o700, exist_ok=True)
    with open(PLACE / "image", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        found = docker("image", "ls", "--no-trunc", "--quiet", IMAGE).split()
        if found and docker("image", "inspect", "--format", "{{index .Config.Labels \"peer\"}}", IMAGE).strip() == digest():
            return IMAGE
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "peer.py").write_text(PEER)
            (Path(folder) / "Dockerfile").write_text("FROM python:3.13-alpine\nCOPY peer.py /peer.py\n")
            labels = {**LABELS, "peer": digest(), "claude-sandbox.owner": str(os.getuid())}
            docker("build", "--quiet", "--tag", IMAGE, *[x for k, v in labels.items() for x in ("--label", f"{k}={v}")], folder, timeout=600)
    return IMAGE


def digest() -> str:
    import hashlib
    return hashlib.sha256(PEER.encode()).hexdigest()[:16]


def routes() -> list[ipaddress.IPv4Network]:
    """The networks this machine has a route to, but its default one."""
    found = []
    for line in Path("/proc/net/route").read_text().splitlines()[1:]:
        words = line.split()
        to, mask = (int.from_bytes(bytes.fromhex(words[i])[::-1], "big") for i in (1, 7))
        if mask:
            found.append(ipaddress.ip_network((to, bin(mask).count("1"))))
    return found


class Range:
    """A /20 of POOL that no other test has while this is held, and to which this machine has no route: `.cidr`."""

    def __init__(self):
        PLACE.mkdir(mode=0o700, exist_ok=True)
        blocks = list(POOL.subnets(new_prefix=20))
        random.SystemRandom().shuffle(blocks)
        taken = routes()
        for block in blocks:
            if any(block.overlaps(r) for r in taken):
                continue
            lock = open(PLACE / f"range-{block.network_address}", "w")
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                lock.close()
                continue
            self.lock, self.network, self.cidr = lock, block, str(block)
            GUARD.holds(RANGE, self.cidr, lock)
            return
        raise AssertionError(f"no free address range in {POOL}")

    def first(self, prefix: int) -> str:
        """The first block of that length of the range."""
        return str(next(self.network.subnets(new_prefix=prefix)))

    def release(self) -> None:
        GUARD.drops(RANGE, self.cidr)
        self.lock.close()


def reach(host: str, port: int, within: float = 4) -> str | None:
    """What whoever listens there told a process of this machine that connected; None where none could."""
    try:
        with socket.create_connection((host, port), within) as s:
            return s.recv(200).decode(errors="replace")
    except OSError:
        return None


class Outside:
    """A listener on this machine at a port of its own, that says `outside` to whoever connects."""

    def __enter__(self) -> "Outside":
        self.server = socket.create_server(("", 0))
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()
        return self

    def __exit__(self, *_):
        self.server.close()

    def _accept(self):
        while True:
            try:
                conn, _ = self.server.accept()
                with conn:
                    conn.sendall(b"outside")
            except OSError:
                if self.server.fileno() < 0:
                    return

    @property
    def addresses(self) -> list[str]:
        """This machine's own IPv4 addresses but loopback's."""
        return [a for a in own_addresses() if not ipaddress.ip_address(a).is_loopback]


def own_addresses() -> list[str]:
    """The IPv4 addresses this machine has, as the kernel's routing table gives them (`/32 host LOCAL`)."""
    found, last = [], ""
    for line in Path("/proc/net/fib_trie").read_text().splitlines():
        if "|--" in line:
            last = line.split()[-1]
        elif "/32 host LOCAL" in line and last not in found:
            found.append(last)
    return found


def container(name: str) -> dict | None:
    """The engine's own word on a container; None where there is none."""
    said = docker("container", "inspect", name, check=False)
    found = json.loads(said) if said.strip() else []
    return found[0] if found else None


def networks_of(name: str) -> dict:
    """{network's Docker name: its address in it} of a container."""
    found = container(name)
    return {n: e["IPAddress"] for n, e in found["NetworkSettings"]["Networks"].items()} if found else {}


def network(name: str) -> dict:
    """The engine's own word on a network."""
    return json.loads(docker("network", "inspect", name))[0]


def networks() -> list[str]:
    """Every network's Docker name."""
    return docker("network", "ls", "--format", "{{.Name}}").split()
