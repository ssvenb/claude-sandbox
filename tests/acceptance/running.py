"""The runtime port (REQUIREMENTS.md › Runtime port, ARCHITECTURE.md › The runtime port) as its callers use it, for its contract
test: a Python module, `orchestration.host.runtime`.

    Runtime.over(backend, env)    the port over the adapter `src/orchestration/host/<backend>.py`, whatever RTM-02 would choose:
                                  the contract test's alone (RTM-18), as Storage.over is the storage port's
    .ask(op, args)                an operation with its fields. Of a stream operation (workload.watch, workload.attach) the answer is
                                  what they say below: iterated, it gives each as it comes; `.close()` ends it, from any thread
    workload.watch                first the list of the workloads there are, each as workload.inspect answers it; then
                                  {"started": <workload>}, {"ended": <workload>} (whose `exit` is its status) and {"removed": <name>};
                                  a refusal raised where the backend goes away (`failed`)
    workload.attach               `start` {"out": <count>, "err": <count>}, a key left out 0, a terminal's `out` alone; {"out": <bytes>} and
                                  {"err": <bytes>}, each output from its own count on, last {"exit": <status>}; `.send(what)` takes
                                  {"in": <bytes>}, {"size": [rows, columns]} and {"signal": <number>}
    workload.inspect              {id, name, image, state, exit, started, labels, networks, mounts}; `exit` its status once it has ended, else None; `networks` {<network>: <address>}
    secret.put                    `data` bytes
    its refusals                  an exception with .kind (refused, not_found, failed) and .message

A backend is an entry of BACKENDS: the adapter's module, what the machine needs for it, its environment, and how these tests take it away."""
from __future__ import annotations

import contextlib
import functools
import importlib
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from acceptance import real_docker
from acceptance.guard import LABEL
from acceptance.services import GUARD

SRC = Path(__file__).resolve().parents[2] / "src"
KINDS = {"refused", "not_found", "failed"}  # RTM-04
RANGE = "CLAUDE_SANDBOX_NETWORK_RANGE"  # where the user's own docker takes the networks' addresses from, but 10.213.0.0/16 (INST-144)
ME = str(os.getuid())


def until(test, within: float, every: float = 0.1):
    end = time.monotonic() + within
    while time.monotonic() < end:
        if found := test():
            return found
        time.sleep(every)
    return test()


class Docker:
    """The user's own Docker, through its Docker adapter with no broker."""
    module = "docker"

    @staticmethod
    def needs() -> None:
        real_docker.needed()

    def __init__(self, home: Path, cidr: str):
        self.home, self.env = home, {**os.environ, "HOME": str(home), "CLAUDE_SANDBOX_BROKER": "", RANGE: cidr}

    @property
    def image(self) -> str:
        return real_docker.image()

    cut = None  # what makes the backend answer no more; this machine's Docker is others' too

    def run_elsewhere(self, fields: dict) -> str:
        """A workload whose starter `again()` takes away: here, started by a process of its own, which is gone as this returns."""
        code = ("import importlib, json, sys\nsys.path.insert(0, sys.argv[1])\n"
                "port = importlib.import_module('orchestration.host.runtime').Runtime.over(sys.argv[2])\n"
                "print(port.ask('workload.run', json.loads(sys.argv[3])))")
        done = subprocess.run([sys.executable, "-c", code, str(SRC), self.module, json.dumps(fields)], env=self.env,
                              capture_output=True, text=True, timeout=60, check=False)
        assert done.returncode == 0, f"workload.run in a process of its own: {done.stderr[-1000:]}"
        return done.stdout.strip()

    def again(self) -> None:
        """The process that started the workloads of `run_elsewhere` is gone, and with it what it kept of their output."""

    def close(self) -> None:
        pass


class DockerThroughItsBroker(Docker):
    """The same, through the Docker broker (src/broker/broker.py): a process of the test's, as this user and not root, so that it hands
    Docker the checked paths themselves (--no-bind). `--network-range CIDR` is what install-host.sh sets for it (INST-144)."""

    def __init__(self, home: Path, cidr: str):
        super().__init__(home, cidr)
        self.folder = Path(tempfile.mkdtemp(prefix="brk-", dir="/tmp"))
        GUARD.removes(self.folder)  # killed, no test closes it
        self.path = self.folder / "broker.sock"
        self.env = {k: v for k, v in self.env.items() if k != RANGE} | {"CLAUDE_SANDBOX_BROKER": str(self.path)}
        self.cidr, self.said = cidr, open(self.folder / "said", "w+")
        self.start()

    def start(self) -> None:
        self.proc = subprocess.Popen([sys.executable, "-I", str(SRC / "broker/broker.py"), "--user", os.environ.get("USER") or user(), "--socket", str(self.path),
                                      "--stage-dir", str(self.folder / "stage"), "--no-bind", "--allow-root", str(self.home),  # HOME is a directory of the test's in /tmp, which is none of those a mount comes from (SEC-118)
                                      "--network-range", self.cidr],
                                     stdout=self.said, stderr=subprocess.STDOUT)
        up = until(lambda: self.listens() or self.proc.poll() is not None, 20) and self.proc.poll() is None
        assert up, f"INST-144: the broker does not start with --network-range {self.cidr}:\n{(self.folder / 'said').read_text()[-1000:]}"

    def listens(self) -> bool:
        """Its socket is there a moment before it can be connected to."""
        with socket.socket(socket.AF_UNIX) as s:
            return s.connect_ex(str(self.path)) == 0

    def cut(self) -> None:
        self.proc.kill()
        self.proc.wait(10)

    run_elsewhere = None  # the broker starts every workload: Port.run asks it as for any other

    def again(self) -> None:
        """This test's own broker, started again: no other test's."""
        self.cut()
        self.path.unlink()  # so that the socket there is the new one's
        self.start()

    def close(self) -> None:
        self.cut()
        self.said.close()
        shutil.rmtree(self.folder, ignore_errors=True)


def user() -> str:
    import pwd
    return pwd.getpwuid(os.getuid()).pw_name


BACKENDS = {"docker": Docker, "docker, through its broker": DockerThroughItsBroker}


class Port:
    """The port over one backend, in a HOME of its own: `.ok(op, …)` an answer, `.error(op, …)` a refusal, {"kind", "message"}. What a
    test makes with `.run`, `.network`, `.volume` and `.secret` has names of its own, and is gone after it."""

    def __init__(self, backend: str, home: Path, cidr: str):
        self.home, self.mark, self.how = Path(home), secrets.token_hex(3), (backend, cidr)
        self.labels = {"claude-sandbox.contract": self.mark}
        GUARD.holds(LABEL, f"claude-sandbox.contract={self.mark}")
        self.made: list[tuple[str, str]] = []
        self.streams: list = []

    @functools.cached_property
    def backend(self):
        """Started at the first use, in the test's body: what is wrong with it is said there, in no fixture."""
        return BACKENDS[self.how[0]](self.home, self.how[1])

    @functools.cached_property
    def port(self):
        """Opened at the first use, as the backend."""
        if str(SRC) not in sys.path:
            sys.path.insert(0, str(SRC))
        Runtime = importlib.import_module("orchestration.host.runtime").Runtime
        assert hasattr(Runtime, "over"), "RTM-18: the port cannot be had over a backend named (Runtime.over), as the storage port can"
        return Runtime.over(self.backend.module, self.backend.env)

    def ok(self, op: str, **fields):
        return self.port.ask(op, fields)

    def error(self, op: str, **fields) -> dict:
        try:
            said = self.port.ask(op, fields)
        except Exception as e:  # noqa: BLE001 - which it is, the assertions say
            return refusal(e, op)
        raise AssertionError(f"{op} was answered {str(said)[:300]!r}, not refused")

    # --- what a test makes ------------------------------------------------------------------------------------

    def named(self, what: str) -> str:
        return f"claude-sandbox-ct-{self.mark}-{what}"

    def run(self, what: str, *args: str, elsewhere: bool = False, **fields) -> str:
        """A workload `what` of the image, running `python3 /peer.py ARGS` where `fields` name no command: its name. `elsewhere`:
        one whose starter is another process than this one, which `.backend.again()` takes away or starts again."""
        name = self.named(what)
        self.made.append(("workload.remove", name))
        fields = {"image": self.backend.image, "labels": self.labels, "command": "python3", "args": ["/peer.py", *args], **fields}
        start = self.backend.run_elsewhere if elsewhere else None
        assert (start({"name": name, **fields}) if start else self.ok("workload.run", name=name, **fields)) == name
        return name

    def serve(self, what: str, *networks, ports=("8000",), **fields) -> str:
        """A workload that listens on `ports` and says its name, on `networks` (a name, or {"name", "aliases"} each), once it listens."""
        name = self.run(what, "serve", self.named(what), *ports,
                        networks=[{"name": n} if isinstance(n, str) else n for n in networks], **fields)
        assert until(lambda: "ready" in self.ok("workload.log", name=name), 30), f"{name} does not listen"
        return name

    def network(self, what: str, **kind) -> str:
        name = self.named(what)
        self.made.append(("network.remove", name))
        self.ok("network.create", name=name, labels=self.labels, **kind)
        return name

    def volume(self, what: str) -> str:
        """A volume of a plugin's name (ARCHITECTURE.md › Volumes and secrets on Docker)."""
        name = f"plugin/contract/{self.mark}/{what}"
        self.made.append(("volume.remove", name))
        self.ok("volume.create", name=name, labels=self.labels)
        return name

    def secret(self, what: str, **values: bytes) -> str:
        name = f"credentials/{self.mark}-{what}"
        self.made.append(("secret.remove", name))
        for key, data in values.items():
            self.ok("secret.put", name=name, key=key, data=data)
        return name

    def exec(self, name: str, *command: str, **fields) -> dict:
        return self.ok("workload.exec", name=name, command=list(command), **fields)

    def sh(self, name: str, script: str, **fields) -> str:
        """What a shell in the workload printed; its exit status is 0."""
        said = self.exec(name, "sh", "-c", script, **fields)
        assert said["exit"] == 0, f"in {name}: {script}: {said}"
        return said["stdout"]

    def connects(self, name: str, host: str, port: int = 8000, **fields) -> str | None:
        """What the workload `name` is told by whoever it connects to at `host`; None where it cannot connect."""
        said = self.exec(name, "python3", "/peer.py", "connect", host, str(port), **fields)["stdout"].strip()
        assert said.startswith(("reached", "failed")), f"in {name}: {said!r}"
        return said.removeprefix("reached").strip() if said.startswith("reached") else None

    def address(self, name: str, network: str) -> str:
        found = self.ok("workload.inspect", name=name)["networks"]
        assert network in found and found[network], f"RTM-01: {name}'s networks: {found}"
        return found[network]

    def stream(self, op: str, **fields) -> "Stream":
        self.streams.append(Stream(self.ok(op, **fields)))
        return self.streams[-1]

    def close(self) -> None:
        for s in self.streams:
            s.close()
        if "backend" not in vars(self):
            return
        for op, name in sorted(set(self.made), key=lambda m: ("workload.remove", "network.remove", "volume.remove", "secret.remove").index(m[0])):
            with contextlib.suppress(Exception):  # a test that failed has said why; what is left is cleared below
                self.ok(op, name=name)
        self.backend.close()
        if isinstance(self.backend, Docker):  # whatever the port did not remove
            for kind, name in ((k, n) for k in ("container", "network") for n in
                               real_docker.docker(k, "ls", *(["--all"] if k == "container" else []), "--quiet", "--filter",
                                                  f"label=claude-sandbox.contract={self.mark}", check=False).split()):
                real_docker.docker(*(("rm", "--force", name) if kind == "container" else ("network", "rm", name)), check=False)


class Stream:
    """A stream's answer read by a thread of its own: `.said` what came, `.over` once it ended, `.error` the refusal it ended with."""

    def __init__(self, answer):
        self.answer, self.said, self.over, self.error = answer, [], threading.Event(), None
        assert hasattr(answer, "__iter__") and hasattr(answer, "close"), f"RTM-15, RTM-16: no stream but {answer!r}"
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        try:
            for one in self.answer:
                self.said.append(one)
        except Exception as e:  # noqa: BLE001 - what ended it, for the test to say
            self.error = e
        self.over.set()

    def bytes(self, which: str = "out") -> bytes:
        return b"".join(s[which] for s in list(self.said) if isinstance(s, dict) and which in s)

    def send(self, **what) -> None:
        self.answer.send(what)

    def close(self) -> None:
        with contextlib.suppress(Exception):
            self.answer.close()


def refusal(e: Exception, op: str) -> dict:
    kind, message = getattr(e, "kind", None), getattr(e, "message", None)
    assert kind in KINDS, f"RTM-04: {op} raised {type(e).__name__} ({str(e)[:300]}), of none of the port's kinds {sorted(KINDS)}"
    assert isinstance(message, str) and message.strip(), f"RTM-04: {op}: its refusal has no message"
    return {"kind": kind, "message": message}
