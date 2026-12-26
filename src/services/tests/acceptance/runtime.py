"""The runtime port (REQUIREMENTS.md › Runtime port, ARCHITECTURE.md › The runtime port) as a plugin of a
run reaches it, for the acceptance tests of RTM-01..RTM-05, SBX-11..SBX-16, SBX-40..SBX-43 and SEC-92: the sandbox
service's `runtime` and `register_container`, spoken to on the service's socket as plugin:p@<run>.

    runtime {"op": <operation>, "args": {<field>: …}}     its answers, on the wire:
        workload.run      "name"             (detached: the wire has no terminal)
        workload.exec     {"exit": 0, "stdout": "…", "stderr": "…"}   text (UTF-8, U+FFFD for what is not)
        workload.list     [{id, name, image, state, exit, started, labels, networks, ports, mounts}, …]
        workload.inspect  {id, name, image, state, exit, started, labels, networks, ports, mounts}   (`ports` until
                          stage 4's part 4.4, which publishes none any more)
        workload.log      "text"
        workload.remove   true | false
        image.build       {"exit": 0, "output": "…"}
        image.list        [{id, names, labels, created}, …]
        image.remove      ["id", …]
        runtime.info      {"nested_containers": true | false, "tun": true | false, "kvm": <a group's id> | false}
    register_container {"spec": <a workload>}              "name"

What runs behind it is the port's one backend, stood in for: the user's own docker
(tests/stubs/fake_docker.py, through support.harness, with the `logs`, and the refusal of a container
that is not there, that a real one has), or a Docker broker's socket (acceptance/broker_stub.py) that
keeps what it is asked."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from support.harness import REPO, FakeDocker, Sandbox, fake_engine

from acceptance.broker_stub import Broker  # noqa: F401  the tests'
from acceptance.services import SANDBOX, Daemon, ask, let_go, open_run, prepare

RUN = "0a1b2c-1a2b3c4d"  # a run's id on the services
KINDS = {"refused", "not_found", "failed"}  # RTM-04

# `docker` as the port's adapter runs it: the shared stand-in, but for what it has not: a container's
# logs, and Docker's own refusal of a container that is not there (exec, logs).
DOCKER = """import json, os, sys
args, here = sys.argv[1:], os.environ["FAKE_DOCKER"]
def said(text, code):
    with open(os.path.join(here, "calls.jsonl"), "a") as f:
        f.write(json.dumps(args) + "\\n")
    print(text, file=sys.stderr if code else sys.stdout)
    sys.exit(code)
if args[:1] in (["exec"], ["logs"]):
    try:
        there = {n for c in json.load(open(os.path.join(here, "containers.json"))) for n in (c["Id"], c["Name"].lstrip("/"))}
    except FileNotFoundError:
        there = set()
    if not there & set(args):
        said("Error response from daemon: No such container: " + args[-1], 1)
    if args[0] == "logs":
        lines = ["one", "two", "three"]
        tail = args[args.index("--tail") + 1] if "--tail" in args else "all"
        said("\\n".join(lines if tail == "all" else lines[-int(tail):]), 0)
os.execv(sys.executable, [sys.executable, %r, *args])
"""


class Port:
    """The sandbox service's daemon in a HOME of its own, over a stand-in docker (`.docker`), with run
    RUN open on it (this process holds it, as its run's process): `.ask(op, **fields)` the port's answer as the
    wire gives it, to plugin:p@RUN; `.ok(…)` its result, `.error(…)` its error, asserted to be one. `creating(name)`: called as Docker
    is asked to make a container of that name, before it does; it may take its time."""

    def __init__(self, tmp: Path, *, environ: dict | None = None, open_: bool = True, creating=None, **docker):
        self.sb = Sandbox(tmp)
        self.docker: FakeDocker = self.sb.docker(**docker)
        if creating is not None:
            fake_engine.stop(self.sb.env["DOCKER_HOST"])
            self.sb.env["DOCKER_HOST"] = fake_engine.serve(
                lambda name, body: creating(name) or fake_engine.fake_docker_create(self.docker.dir, name, body), self.docker.dir)
        (tmp / "docker.py").write_text(DOCKER % str(REPO / "tests/stubs/fake_docker.py"))
        self.sb.stub("docker", f'exec "{sys.executable}" "{tmp / "docker.py"}" "$@"\n')
        self.env = self.sb._env(environ or {})
        prepare(self.sb.home, self.env)
        self.daemon = Daemon(self.sb.home, self.env, name=SANDBOX[1], folder=SANDBOX[0]).start()
        if open_:
            self.open()

    # --- the driver's -----------------------------------------------------------------------------

    def drive(self, op: str, **args):
        said = ask(self.sb.home, op, args, name=SANDBOX[1])
        assert isinstance(said, dict) and "ok" in said, f"the driver's {op}: {said}"
        return said["ok"]

    def open(self, run: str = RUN) -> None:
        """The run opened as its process opens it (SVC-34) and held open (SVC-76), without an executor's command: this
        test is its hooks."""
        env = {**self.env, "RUN_ID": run.split("-")[0], "RUN_DATE": "20261224", "REPO_URL": "https://github.com/o/widget.git", "AGENT": "mine"}
        said = open_run(self.sb.home, run, env, SANDBOX[1], agent="mine",
                        plugins=[{"name": "p", "sibling": False}, {"name": "q", "sibling": False}])
        assert isinstance(said, dict) and "ok" in said, f"the driver's open_run: {said}"

    def let_go(self, run: str = RUN) -> None:
        """The run's process gone, without a word: its hold on the run ended."""
        let_go(self.sb.home, run, SANDBOX[1])

    # --- a plugin's -------------------------------------------------------------------------------

    def call(self, op: str, args: dict, who: str = "plugin:p", run: str = RUN):
        return ask(self.sb.home, op, args, f"{who}@{run}", name=SANDBOX[1])

    def ask(self, op: str, **fields):
        return self.call("runtime", {"op": op, "args": fields})

    def ok(self, op: str, **fields):
        said = self.ask(op, **fields)
        assert isinstance(said, dict) and set(said) == {"ok"}, f"SBX-11: runtime({op!r}) answered {said}"
        return said["ok"]

    def error(self, op: str, **fields) -> dict:
        return failed(self.ask(op, **fields), f"runtime({op!r})")

    def register(self, spec: dict, who: str = "plugin:p", run: str = RUN):
        said = self.call("register_container", {"spec": spec}, who, run)
        assert isinstance(said, dict) and set(said) == {"ok"}, f"SBX-13: register_container answered {said}"
        return said["ok"]

    def have(self, op: str, args: dict, who: str = "plugin:p", run: str = RUN) -> str:
        """What a helper's op (`plugin_volume`, `workspace_mirror`) handed `who`: the volume's name."""
        said = self.call(op, args, who, run)
        assert isinstance(said, dict) and set(said) == {"ok"} and isinstance(said["ok"], str), f"SBX-37, MIR-08: {op} answered {said}"
        return said["ok"]

    # --- docker's side ----------------------------------------------------------------------------

    def containers(self) -> list[str]:
        """The names of the containers there are."""
        file = self.docker.dir / "containers.json"
        return [c["Name"].lstrip("/") for c in json.loads(file.read_text())] if file.exists() else []

    def asked(self) -> int:
        """How many calls docker has had, once what the service asks of it as it starts (NET-07) and as it opens a run is through:
        nothing more came for half a second."""
        count, since = len(self.docker.calls()), time.monotonic()
        while time.monotonic() - since < 0.5:
            time.sleep(0.05)
            if (now := len(self.docker.calls())) != count:
                count, since = now, time.monotonic()
        return count

    def since(self, before: int) -> list:
        """The calls docker has had since there were `before` (asked()), but for the service's own looks at the containers of the services and of this HOME's runs, which
        it takes as it starts and again whenever it likes: they come when they come, on a busy machine after asked()'s half second, and are nobody's request."""
        own = ("label=claude-sandbox.kind=service", "label=claude-sandbox.home=")
        return [c for c in self.docker.calls()[before:] if not (c[0] == "ps" and any(word.startswith(own) for word in c))]

    def add(self, name: str, status: str = "running", labels: dict | None = None, **more) -> None:
        """A container of the user's that is there already, in Docker's `status`."""
        self.docker.running(name)
        file = self.docker.dir / "containers.json"
        known = json.loads(file.read_text())
        known[-1]["State"] = {"Status": status, "Running": status == "running", "StartedAt": "2026-12-23T10:00:00Z"}
        known[-1]["Config"]["Labels"].update(labels or {})
        known[-1].update(more)
        new = file.with_name("containers.json.new")
        new.write_text(json.dumps(known))
        new.replace(file)  # in one step: the service may have docker read it now

    def close(self) -> None:
        self.daemon.stop()
        self.sb.close()


def failed(said, what: str) -> dict:
    """The error of an answer: its kind one of RTM-04's, its message a text."""
    assert isinstance(said, dict) and isinstance(said.get("error"), dict), f"RTM-04: {what} answered {said}"
    err = said["error"]
    assert err.get("kind") in KINDS, f"RTM-04: {what}: the kind is none of {sorted(KINDS)}: {said}"
    assert isinstance(err.get("message"), str) and err["message"].strip(), f"RTM-04: {what}: no message: {said}"
    return err
