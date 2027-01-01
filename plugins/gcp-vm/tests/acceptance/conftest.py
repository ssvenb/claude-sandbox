"""Fixtures of gcp-vm's acceptance tests: a run's host stage over gcp-vm (support.plugins' `hosted`), whose broker is a process of
the plugin's in a container of its own (SBX-38), which a stand-in Docker runs as a process of this machine
(tests/acceptance/plugin_containers.py; in a real one: tests/real/acceptance/stack/test_stack_gcp_vm.py). It talks to a stand-in Compute Engine
(../fake_gce.py's, with the VM's guest attributes, deletes Google holds back or refuses, and a Compute Engine that cannot be
reached), logs in to the VM with a stand-in ssh that checks the VM's host key as OpenSSH would (fake_ssh.py), and relays `ssh gcp`
to an echo server standing in for the VM's port 22. Its clock can be moved forward, as a host
finds it after minutes went by (a sitecustomize on the broker's PYTHONPATH adds an offset to
time.monotonic and time.time); with FAKE_HOST_NAME the broker's own machine has that name.

What runs in the agent's container (`gcp`, the tools' server, agent-init.sh) finds what that container has (SBX-39, VM-101): what the
plugin's hook passed, the name `gcp-vm`, which leads to the broker's container, and in the directory SANDBOX_HANDED names, for which it
looks at /run/claude-sandbox without it, the broker's secret as `plugin-gcp-vm`.

    gcp      gcp.start(**env): the run's host stage (gcp-vm on, settings() and env), its Stage; gcp.finish(stage): the run over, as
             its session's end has it: the broker told to end, then the exit hooks;
             gcp.broker(run_id): the broker's container; gcp.kill_broker(run_id): it and its session gone at once, as on a host's reboot
             gcp.vm(*args): `gcp` in the sandbox, done (gcp.vm_bg: running); gcp.gce: the project;
             gcp.later(seconds): the broker's clock moved on; gcp.logins(): the broker's SSH logins;
             gcp.agent_init(): the container's agent stage; gcp.agent_trusts(key): whether the
             agent's `ssh gcp` takes that host key; gcp.until(cond): cond() once true, within seconds
"""
import contextlib
import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519
from acceptance.plugin_containers import Container, PluginContainers, names_env
from acceptance.services import DATA, close_run, needs_services, run_entries, settings_of
from interfaces.plugin.host import api
from support import stages as support_stages
from support.harness import REPO, load

fake = load("plugins/gcp-vm/tests/fake_gce.py")
fake_ssh = load("plugins/gcp-vm/tests/acceptance/fake_ssh.py")

HERE = Path(__file__).resolve().parent
VM = REPO / "plugins/gcp-vm/bin/gcp"
MCP_SERVER = REPO / "plugins/gcp-vm/bin/mcp-server"
SA = "vms@p.iam.gserviceaccount.com"
VM_SA = "reader@p.iam.gserviceaccount.com"
NAME = "sandbox-vm-abc123"
SECRET = "plugin-gcp-vm"  # the broker's secret among what the agent's container is handed (SBX-39; ARCHITECTURE.md, part 4.4)
NOWHERE = "127.0.0.2"  # where nothing listens
ELSEWHERE = "127.0.1.%d"

CLOCK = '''
import os, subprocess, threading, queue, selectors, time  # theirs keep the real clock
_file = os.environ.get("FAKE_CLOCK_FILE")
if _file:
    _mono, _wall = time.monotonic, time.time
    def _offset():
        try:
            with open(_file) as fh:
                return float(fh.read() or 0)
        except (OSError, ValueError):
            return 0.0
    time.monotonic = lambda: _mono() + _offset()
    time.time = lambda: _wall() + _offset()
if os.environ.get("FAKE_HOST_NAME"):  # the name this process's own machine has: a container's, say
    import platform, socket
    socket.gethostname = socket.getfqdn = platform.node = lambda *_: os.environ["FAKE_HOST_NAME"]
    _uname = os.uname
    os.uname = lambda: os.uname_result((_uname()[0], os.environ["FAKE_HOST_NAME"], *_uname()[2:]))
'''


def public_key(kind="ed25519") -> str:
    """A new host key's public half, as OpenSSH writes it: "type base64"."""
    key = ed25519.Ed25519PrivateKey.generate() if kind == "ed25519" else ec.generate_private_key(ec.SECP256R1())
    return key.public_key().public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH).decode()


CREDENTIAL = HERE / "conftest.py"  # the credential of the authentication "vms", in place: Google's library is stood in for, and reads nothing of it


def settings(**extra):
    return {"GCP_VM_AUTH": "vms", "GCP_VM_SERVICE_ACCOUNT": SA, "GCP_VM_REGION": fake.REGION, "GCP_VM_CREDENTIAL_FILE": str(CREDENTIAL), **extra}


class Gce(fake.GceState):
    """../fake_gce.py's project, and more of Compute Engine:

    hostkeys          the host keys the VM's guest agent publishes as guest attributes (hostkeys/<type>),
                      once the VM runs, where its metadata has enable-guest-attributes TRUE
    publish_hostkeys  False: the guest agent publishes none (they are never found)
    new_status        what a new VM's status is (RUNNING, or PROVISIONING to hold it there)
    refuse_delete     (status, reason, message): every delete refused with it
    fail_delete       an operation error code every delete ends with
    hold_deletes      deletes sent but not done until release_deletes()
    hold_listing      an Event the aggregated list waits for (a Compute Engine that hangs)
    no_machine_type   no zone offers any machine type
    unreachable       every call's connection dropped without an answer
    timed             (time, method, path, query) of each call
    bodies            each VM's insert request, as it was sent
    """

    def __init__(self):
        super().__init__()
        self.hostkeys = [public_key("ed25519"), public_key("ecdsa")]
        self.publish_hostkeys = True
        self.new_status = "RUNNING"
        self.refuse_delete = None
        self.fail_delete = ""
        self.hold_deletes = False
        self.held: list[str] = []
        self.hold_listing: threading.Event | None = None
        self.no_machine_type = False
        self.unreachable = False
        self.timed: list[tuple] = []
        self.bodies: dict[str, dict] = {}  # each VM's insert, as the broker sent it

    def answer(self, method, path, body, query):
        self.timed.append((time.time(), method, path, dict(query)))
        if self.unreachable:
            raise ConnectionAbortedError("Compute Engine is not reachable")
        rest = path.strip("/").split("/")[2:]
        if rest[:1] == ["aggregated"] and self.hold_listing is not None:
            self.hold_listing.wait(120)
        if len(rest) == 5 and rest[0] == "zones" and rest[2] == "instances" and rest[4] == "getGuestAttributes":
            with self.lock:
                self.calls.append((method, path))
                return self._guest(rest[3], query)
        if len(rest) == 4 and rest[2] == "machineTypes" and self.no_machine_type:
            with self.lock:
                self.calls.append((method, path))
            return 404, {"error": {"code": 404, "message": f"The resource 'projects/p/zones/{rest[1]}/machineTypes/{rest[3]}' was not found",
                                   "errors": [{"reason": "notFound"}]}}
        if method == "DELETE" and len(rest) == 4 and rest[2] == "instances" and rest[3] in self.instances:
            with self.lock:
                self.calls.append((method, path))
                if self.refuse_delete:
                    status, reason, message = self.refuse_delete
                    return status, {"error": {"code": status, "message": message, "errors": [{"reason": reason}]}}
                if self.fail_delete:
                    return 200, {"name": f"delete-{rest[3]}", "status": "DONE", "error": {"errors": [
                        {"code": self.fail_delete, "message": f"{self.fail_delete}: the delete failed"}]}}
                if self.hold_deletes:
                    self.held.append(rest[3])
                    return 200, {"name": f"delete-{rest[3]}", "status": "RUNNING"}
        if len(rest) >= 4 and rest[2] == "operations" and rest[3].startswith("delete-") and self.hold_deletes:
            time.sleep(0.2)  # a long poll that ends with the operation still running
            return 200, {"name": rest[3], "status": "RUNNING"}
        return super().answer(method, path, body, query)

    def release_deletes(self):
        self.hold_deletes = False
        for name in self.held:
            inst = self.instances.get(name)
            if inst:
                super().answer("DELETE", f"/projects/p/zones/{inst['zone'].rsplit('/', 1)[-1]}/instances/{name}", None, {})
        self.held = []

    def _insert(self, body, zone):
        self.bodies[body["name"]] = json.loads(json.dumps(body))
        op = super()._insert(body, zone)
        if body["name"] in self.instances:
            self.instances[body["name"]]["status"] = self.new_status
        return op

    def _guest(self, name, query):
        inst = self.instances.get(name)
        if inst is None:
            return 404, {"error": {"code": 404, "message": f"The resource 'projects/p/zones/x/instances/{name}' was not found",
                                   "errors": [{"reason": "notFound"}]}}
        meta = {i["key"]: i["value"] for i in (inst.get("metadata") or {}).get("items", [])}
        if str(meta.get("enable-guest-attributes", "")).upper() not in ("TRUE", "1", "Y", "YES"):
            return 400, {"error": {"code": 400, "message": "Guest attributes are disabled for this instance: set the "
                                   "metadata enable-guest-attributes to TRUE", "errors": [{"reason": "badRequest"}]}}
        items = [{"namespace": "hostkeys", "key": k.split()[0], "value": k.split()[1]}
                 for k in self.hostkeys] if self.publish_hostkeys and inst.get("status") == "RUNNING" else []
        if key := query.get("variableKey"):
            found = [i for i in items if f"{i['namespace']}/{i['key']}" == key]
            if not found:
                return 404, {"error": {"code": 404, "message": f"The resource 'guestAttributes/{key}' was not found",
                                       "errors": [{"reason": "notFound"}]}}
            return 200, {"kind": "compute#guestAttributes", "variableKey": key, "variableValue": found[0]["value"]}
        prefix = query.get("queryPath", "")
        found = [i for i in items if f"{i['namespace']}/{i['key']}".startswith(prefix)]
        if not found:
            return 404, {"error": {"code": 404, "message": f"The resource 'guestAttributes/{prefix}' was not found",
                                   "errors": [{"reason": "notFound"}]}}
        return 200, {"kind": "compute#guestAttributes", "queryPath": prefix, "queryValue": {"items": found}}

    def inserts(self):
        return [p.split("/")[4] for m, p in self.calls if m == "POST" and p.endswith("/instances")]

    def deletes(self):
        return [p for m, p in self.calls if m == "DELETE"]


class Gcp:
    def __init__(self, sb, hosted, short_tmp, gce, port, sshd, containers):
        self.sb, self.hosted, self.gce, self.port, self.sshd, self.containers = sb, hosted, gce, port, sshd, containers
        self.ssh_dir = sb.tmp / "fake-ssh"
        self.clock_file = sb.tmp / "clock"
        self.offset = 0.0
        self.tmp = Path(short_tmp)
        self.stages: dict = {}  # each run id's latest stage start() returned
        self.agent_home = sb.tmp / "agent-home"
        self.agent_home.mkdir()

    def broker(self, run_id="abc123") -> Container:
        """The container of the run's broker, the last started."""
        return self.containers.one(run_id)

    def close(self, stage, *services) -> None:
        """The run of that stage closed on these services, as its session's end has it."""
        for name in services or ("sessions", "credentials", DATA):
            close_run(self.sb.home, stage.credentials.run, name)

    def gone(self, stage) -> None:
        """The run closed everywhere, and none of its exit hooks to run any more, as where its executor is gone too."""
        self.close(stage)
        stage.spec.exits.clear()

    def finish(self, stage) -> None:
        """The run over: its broker told to end, as the sandbox service does (SBX-14; that it does: test_lifetime.py), then its exit hooks run, then the run closed."""
        broker = self.broker(stage.env["RUN_ID"])
        broker.kill(signal.SIGTERM)
        assert self.until(lambda: not broker.runs(), 60), "SBX-38, VM-81: the broker does not end by a SIGTERM"
        stage.finish()
        self.close(stage)

    def entries(self, run_id="abc123") -> dict:
        """gcp-vm's entries of the run in the plugin data service, as its polling job reaches them
        (DATA-05; the run's id on the services starts with `<RUN_ID>-`): {key: data}."""
        return {key: data for (run, key), data in run_entries(self.sb.home, "gcp-vm").items()
                if run.startswith(f"{run_id}-")}

    def service_run(self, run_id="abc123") -> str | None:
        """The run's id on the services, where gcp-vm has entries of it."""
        runs = {run for run, _ in run_entries(self.sb.home, "gcp-vm") if run.startswith(f"{run_id}-")}
        assert len(runs) <= 1, runs
        return next(iter(runs), None)

    def start(self, **env):
        """The run's host stage; where a stage of the run started before, its session is over."""
        run_id = env.get("RUN_ID") or "abc123"
        before = self.stages.pop(run_id, None)
        if before is not None:
            self.gone(before)
        stage = self.hosted("gcp-vm", **settings(**env))
        self.stages[run_id] = stage
        return stage

    def vm_env(self, run_id="abc123", broker=True, **env) -> dict:
        """What a process in the run's agent's container has: `broker` false, one whose broker does not answer."""
        container = self.broker(run_id)
        folder = self.sb.tmp / f"agent-{run_id}"
        folder.mkdir(exist_ok=True)
        if "secret" in (held := container.secret()):  # renamed into place: a `gcp` that runs already reads the old one or the new one, never an empty one
            fresh = self.sb.tmp / f"agent-{run_id}-{os.urandom(4).hex()}"
            fresh.write_text(held["secret"])
            fresh.chmod(0o600)
            fresh.replace(folder / SECRET)
        passed = dict(e.removeprefix("env:").split("=", 1) for e in self.stages[run_id].spec.entries if e.startswith("env:")) if run_id in self.stages else {}
        return names_env({**os.environ, **passed, "SANDBOX_HANDED": str(folder), "HOME": str(self.agent_home), "PATH": self.sb.env["PATH"], **env},
                         gcp_vm=container.address if broker else NOWHERE)

    def vm(self, *args, stdin=b"", timeout=60, run_id="abc123", **env):
        return subprocess.run([sys.executable, str(VM), *args], input=stdin, capture_output=True, timeout=timeout,
                              env=self.vm_env(run_id, **env))

    def vm_bg(self, *args, run_id="abc123"):
        return subprocess.Popen([sys.executable, str(VM), *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, env=self.vm_env(run_id))

    def port_named(self, run_id="abc123") -> int:
        """The port of the broker's address, as `gcp` names it where nobody answers there (VM-122)."""
        said = self.vm("status", run_id=run_id, broker=False).stderr.decode()
        found = re.search(r"\bgcp-vm:(\d+)\b", said)
        assert found, f"VM-122: gcp does not name the broker's address, gcp-vm:<port>: {said}"
        return int(found[1])

    def sent(self, *args, run_id="abc123") -> dict:
        """The first request that `gcp` sends the broker, a line of JSON, with the secret in it: taken by somebody in the broker's place."""
        with socket.create_server((ELSEWHERE % os.urandom(1)[0], self.port_named(run_id))) as server:
            env = names_env(self.vm_env(run_id), gcp_vm=server.getsockname()[0])
            proc = subprocess.Popen([sys.executable, str(VM), *args], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
            server.settimeout(30)
            with server.accept()[0] as conn:
                conn.settimeout(30)
                line = conn.makefile("rb").readline()
            proc.wait(30)
        said = json.loads(line)
        assert isinstance(said, dict), f"the check itself: gcp {args} sends {line!r}"
        return said

    def status(self, run_id="abc123"):
        done = self.vm("status", run_id=run_id)
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout)

    def later(self, seconds: float):
        """The broker's clock moved on by seconds, as a host finds it after that long."""
        self.offset += seconds
        self.clock_file.write_text(str(self.offset))

    def logins(self):
        try:
            return [json.loads(line) for line in (self.ssh_dir / "logins").read_text().splitlines()]
        except OSError:
            return []

    def present(self, key: str):
        """The host key the VM presents to an SSH client."""
        (self.ssh_dir / "presented").write_text(key + "\n")

    def probe(self, processes: int):
        (self.ssh_dir / "probe").write_text(f"{processes}\n")

    def ssh_down(self, down=True):
        path = self.ssh_dir / "down"
        if down:
            path.write_text("")
        else:
            path.unlink(missing_ok=True)

    def kill_broker(self, run_id="abc123"):
        """The broker gone at once, as on a host's reboot: no exit hook, no delete; and its session with it, so that the run is open no more."""
        broker = self.broker(run_id)
        broker.kill()
        assert self.until(lambda: not broker.runs(), 20), "the check itself: the broker goes on"
        self.gone(self.stages.pop(run_id))

    public_key = staticmethod(public_key)
    settings = staticmethod(settings)

    @staticmethod
    def until(cond, seconds=15.0, step=0.1):
        deadline = time.monotonic() + seconds
        while True:
            got = cond()
            if got or time.monotonic() > deadline:
                return got
            time.sleep(step)

    def agent_init(self, **env):
        """The container's agent stage for gcp-vm (its agent-init.sh), in the agent's home."""
        its = {k: v for k, v in self.vm_env().items() if os.environ.get(k) != v}
        return self.sb.sh(f". {REPO}/plugins/gcp-vm/agent-init.sh\necho \"$AGENT_MCP_SERVERS\"", **{**its, "PLUGIN_DIR": REPO / "plugins/gcp-vm", **env})

    def agent_trusts(self, key: str) -> tuple[bool, str]:
        """Whether the agent's `ssh gcp` (its ~/.ssh/config, as agent-init.sh left it) takes the host key."""
        options: dict = {}
        home = str(self.agent_home)
        fake_ssh.read_config(f"{home}/.ssh/config", "gcp", options, home)
        return fake_ssh.decide("gcp", "22", options, home, key, options.get("user", ""), env=self.vm_env())


@pytest.fixture
def gcp(sb, hosted, short_tmp, monkeypatch):
    needs_services()
    sb.docker()
    containers = PluginContainers(sb)
    on_the_service = support_stages.on_the_service

    def opened(stage, *more):
        """The run open on the services the broker calls as the plugin, as a run's process has it before any hook runs: this stage's opens each with a hook's first call."""
        credentials = on_the_service(stage, *more)
        stage.spec.state[api.OPEN]()
        stage.spec.state[api.DATA_OPEN]()
        return credentials
    monkeypatch.setattr(support_stages, "on_the_service", opened)
    gce = Gce()
    server = fake.Server(gce)
    server.handle_error = lambda *args: None  # a call dropped on purpose (Gce.unreachable) is not news
    sshd = socket.create_server(("127.0.0.1", 0))

    def echo():
        while True:
            try:
                conn, _ = sshd.accept()
            except OSError:
                return
            threading.Thread(target=answer, args=(conn,), daemon=True).start()

    def answer(conn):  # what the VM's port 22 says back: what it was sent, until the client's input ends
        with conn:
            while data := conn.recv(1024):
                conn.sendall(data)
    threading.Thread(target=echo, daemon=True).start()
    stub = fake.google_stub(sb.tmp / "stub")
    (stub / "sitecustomize.py").write_text(CLOCK)
    g = Gcp(sb, hosted, short_tmp, gce, sshd.getsockname()[1], sshd, containers)
    g.ssh_dir.mkdir()
    g.present(gce.hostkeys[0])
    sb.stub("ssh", f'exec "{sys.executable}" "{HERE / "fake_ssh.py"}" "$@"\n')
    sb.env.update(TMPDIR=str(short_tmp), GCP_VM_API=server.url, GCP_VM_SSH_PORT=str(g.port),
                  SANDBOX_SETTINGS_DIR=str(settings_of(sb)), PYTHONPATH=str(stub), FAKE_SSH_DIR=str(g.ssh_dir),
                  FAKE_CLOCK_FILE=str(g.clock_file),
                  PATH=f"{sb.bin}:{os.path.dirname(sys.executable)}:{os.environ['PATH']}")
    yield g
    if gce.hold_listing is not None:
        gce.hold_listing.set()
    gce.hold_deletes = False
    for broker in containers.started():
        broker.kill()
    for stage in g.stages.values():  # over: its exit hooks find the broker ended, and what the plugin has of threads in this process says nothing in the next test
        with contextlib.suppress(Exception):
            stage.finish()
    try:
        sshd.close()
    except OSError:
        pass
    server.shutdown()


class Mcp:
    """bin/mcp-server as the agent runs it: call(name) is a tool's (text, isError)."""

    def __init__(self, state, env: dict):
        # Without the -I it has in the container: the name of the broker's container is found here by way of PYTHONPATH.
        self.proc = subprocess.Popen(["python3", str(MCP_SERVER)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     text=True, env={**env, "SANDBOX_LIB": str(REPO / "src"), "GCP_VM_MCP_STATE": str(state)})
        self.id = 0
        assert self.send("initialize", {"protocolVersion": "2025-06-18"})["serverInfo"]["name"] == "gcp-vm"

    def send(self, method, params=None):
        self.id += 1
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.id, "method": method, "params": params or {}}) + "\n")
        self.proc.stdin.flush()
        return json.loads(self.proc.stdout.readline())["result"]

    def call(self, name):
        result = self.send("tools/call", {"name": name, "arguments": {}})
        return result["content"][0]["text"], bool(result.get("isError"))

    def until(self, name, done, seconds=30):
        deadline = time.monotonic() + seconds
        while True:
            said = self.call(name)
            if done(said[0]) or time.monotonic() > deadline:
                return said
            time.sleep(0.1)


@pytest.fixture
def mcp(gcp, short_tmp):
    """mcp(**env): the agent's gcp-vm tools, on the run's broker (`broker` false: on one that does not answer)."""
    servers = []

    def start(broker=True, **env):
        servers.append(Mcp(short_tmp / "mcp-state", gcp.vm_env(broker=broker, **env)))
        return servers[-1]
    yield start
    for s in servers:
        s.proc.kill()
        s.proc.wait()

from acceptance.services import credentials_service, pytest_runtest_call  # noqa: E402,F401  the credentials service's daemon in a test's HOME
