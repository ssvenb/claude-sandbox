"""Fixtures of gcp-vm's acceptance tests: a run's host stage over gcp-vm (support.plugins' `hosted`),
whose broker talks to a stand-in Compute Engine (../fake_gce.py's, with the VM's guest attributes,
deletes Google holds back or refuses, and a Compute Engine that cannot be reached), logs in to the VM
with a stand-in ssh that checks the VM's host key as OpenSSH would (fake_ssh.py), and relays `ssh vm`
to an echo server standing in for the VM's port 22. Its clock can be moved forward, as a host
finds it after minutes went by (a sitecustomize on the broker's PYTHONPATH adds an offset to
time.monotonic and time.time); with FAKE_HOST_NAME the broker's own machine has that name.

    gcp      gcp.start(**env): the run's host stage (gcp-vm on, settings() and env), its Stage;
             gcp.vm(*args): `vm` in the sandbox, done (gcp.vm_bg: running); gcp.gce: the project;
             gcp.later(seconds): the broker's clock moved on; gcp.logins(): the broker's SSH logins;
             gcp.agent_init(): the container's agent stage; gcp.agent_trusts(key): whether the
             agent's `ssh vm` takes that host key; gcp.until(cond): cond() once true, within seconds
"""
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519
from acceptance.services import DATA, STATE, ask, close_run, needs_services, run_entries, settings_of
from support.harness import REPO, load

fake = load("plugins/gcp-vm/tests/fake_gce.py")
fake_ssh = load("plugins/gcp-vm/tests/acceptance/fake_ssh.py")

HERE = Path(__file__).resolve().parent
VM = REPO / "plugins/gcp-vm/bin/vm"
MCP_SERVER = REPO / "plugins/gcp-vm/bin/mcp-server"
SA = "vms@p.iam.gserviceaccount.com"
VM_SA = "reader@p.iam.gserviceaccount.com"
NAME = "sandbox-vm-abc123"
SESSIONS = f"{STATE}/sessions"  # the sandbox service's directory, under HOME (SVC-10)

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


def settings(**extra):
    return {"GCP_VM_AUTH": "vms", "GCP_VM_SERVICE_ACCOUNT": SA, "GCP_VM_REGION": fake.REGION, **extra}


def gone(pid: int) -> bool:
    try:
        return open(f"/proc/{pid}/stat").read().rsplit(") ", 1)[1][0] == "Z"
    except OSError:
        return True


def running(run_id: str) -> list[int]:
    """The brokers of the run that run, by their command line (host/broker.py … --run-id <run_id>): for
    a run whose stage opened it on no plugin data service (test_lifetime.py's run process of its own),
    where none is of this HOME."""
    found = []
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            args = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        if any(a.endswith(b"broker.py") for a in args) and b"--run-id" in args \
                and args[args.index(b"--run-id") + 1:][:1] == [run_id.encode()] and not gone(int(pid)):
            found.append(int(pid))
    return found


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


RUN = """
import os, sys, time
sys.path.insert(0, sys.argv[1])
from interfaces.driver.host import config, runs
from interfaces.plugin.host import api, plugins
env = dict(os.environ)
project = config.load_project(env)
config.apply_settings(env, project)
root = plugins.plugin_root()
enabled = [p for p in plugins.discover(root) if p.name == "gcp-vm"]
stage_env = runs.environ(env, config=project.config or {"plugins": {}}, agent_dir=sys.argv[2], enabled=["gcp-vm"], resume="0")
loaded = {p.name: api.load(p, root) for p in enabled}
# The run opened on the services gcp-vm's start needs, as the tests' in-process stage opens it
# (support/stages.py): the credentials service (its agent key), the plugin data service (its keys,
# broker.json, broker.log: SEC-73, DATA-10) and the sandbox service (its socket: SEC-82, SBX-06),
# this process being the run's job, whose end the broker notices (VM-81).
sys.path.insert(0, sys.argv[3])
from support.stages import Stage, on_the_service
stage = Stage(stage_env)
on_the_service(stage, None, loaded)
api.plugins_host_stage(stage.spec, enabled, loaded, root, stage.env)
stage.after_host_stages()
print("staged", flush=True)
time.sleep(600)
"""


class Gcp:
    def __init__(self, sb, hosted, short_tmp, gce, port, sshd):
        self.sb, self.hosted, self.gce, self.port, self.sshd = sb, hosted, gce, port, sshd
        self.ssh_dir = sb.tmp / "fake-ssh"
        self.clock_file = sb.tmp / "clock"
        self.offset = 0.0
        self.tmp = Path(short_tmp)
        self.stages: dict = {}  # each run id's latest stage start() returned
        self.pids: set[int] = set()  # each broker's process
        self.links = Path(tempfile.mkdtemp(prefix="gv-", dir="/tmp"))  # short links to long socket directories
        self.agent_home = sb.tmp / "agent-home"
        self.agent_home.mkdir()

    def mount(self, run_id="abc123") -> tuple[str, Path] | None:
        """The read-only mount at /run/gcp-vm of the latest stage start() returned for the run:
        (its mode, its source directory), or None (no stage of the run started here)."""
        stage = self.stages.get(run_id)
        found = [e.split(":", 3)[1:] for e in stage.spec.entries if e.startswith("mount:")] if stage else []
        found = [(mode, Path(source)) for mode, target, source in found if target == "/run/gcp-vm"]
        return found[-1] if found else None

    def socket(self, run_id="abc123") -> Path:
        """The broker's socket `vm.sock` in the source of the run's mount at /run/gcp-vm, wherever that
        is (a short link to it where its path is too long for AF_UNIX); for a run's stage this process
        did not start, the newest vm.sock under TMPDIR or the sandbox service's sessions."""
        mounted = self.mount(run_id)
        if mounted is not None:
            sock = mounted[1] / "vm.sock"
        else:
            found = [p for root in (self.tmp, self.sb.home / SESSIONS) if root.is_dir() for p in root.rglob("vm.sock")]
            found.sort(key=lambda p: (run_id in str(p), p.lstat().st_mtime))
            if not found:
                return self.tmp / "no-broker.sock"
            sock = found[-1]
        if len(str(sock)) < 100:
            return sock
        link = self.links / str(len(list(self.links.iterdir())))
        link.symlink_to(sock.parent)
        return link / sock.name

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
        """The run's host stage. A broker of before that it stops is reaped here, as its run's process
        (this one: the stage ran in it) would be: no zombie for the new start to wait 10 s on."""
        before = self.stages.get(env.get("RUN_ID") or "abc123")
        if before is not None and getattr(before, "credentials", None) is not None:  # its process gone: the run is held no more
            for name in ("sessions", "credentials", DATA):
                close_run(self.sb.home, before.credentials.run, name)
        earlier = list(self.pids | set(self._announced().values()))
        done = threading.Event()

        def reap():
            while not done.is_set() and earlier:
                for pid in list(earlier):
                    try:
                        if os.waitpid(pid, os.WNOHANG)[0]:
                            earlier.remove(pid)
                    except ChildProcessError:
                        earlier.remove(pid)
                time.sleep(0.05)
        reaper = threading.Thread(target=reap, daemon=True)
        reaper.start()
        try:
            stage = self.hosted("gcp-vm", **settings(**env))
        finally:
            done.set()
            reaper.join()
        run_id = stage.env.get("RUN_ID") or "abc123"
        self.stages[run_id] = stage
        self.pids.update(pid for run, pid in self._announced().items() if run == run_id)
        return stage

    def job(self) -> subprocess.Popen:
        """gcp-vm's host stage run in a process of its own (RUN), as in the run's job, its broker started: that process."""
        script, agent = self.sb.tmp / "run.py", self.sb.tmp / "agent-dir"
        script.write_text(RUN)
        agent.mkdir(exist_ok=True)
        run = subprocess.Popen([sys.executable, str(script), str(REPO / "src"), str(agent), str(REPO / "tests")],
                               stdout=subprocess.PIPE, text=True, env=self.sb._env(self.settings()))
        assert next((line for line in run.stdout if line.startswith("staged")), None), "the run's host stage failed"
        return run

    def _announced(self) -> dict:
        """Each run's broker of this HOME that runs, as the machine lists it: {the RUN_ID its command line names: pid}. No
        entry or answer of gcp-vm's names a process (SVC-82)."""
        pids = {}
        for proc in Path("/proc").glob("[0-9]*"):
            try:
                argv = (proc / "cmdline").read_bytes().split(b"\0")
                if f"HOME={self.sb.home}".encode() not in (proc / "environ").read_bytes().split(b"\0"):
                    continue
            except OSError:
                continue
            if any(a.endswith(b"gcp-vm/host/broker.py") for a in argv) and b"--run-id" in argv:
                pids[argv[argv.index(b"--run-id") + 1].decode()] = int(proc.name)
        return pids

    def vm_env(self, run_id="abc123", **env):
        return {**os.environ, "GCP_VM_SOCKET": str(self.socket(run_id)), "HOME": str(self.agent_home),
                "PATH": self.sb.env["PATH"], **env}

    def vm(self, *args, stdin=b"", timeout=60, run_id="abc123"):
        return subprocess.run([sys.executable, str(VM), *args], input=stdin, capture_output=True, timeout=timeout,
                              env=self.vm_env(run_id))

    def vm_bg(self, *args, run_id="abc123"):
        return subprocess.Popen([sys.executable, str(VM), *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, env=self.vm_env(run_id))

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

    def broker_pid(self, run_id="abc123") -> int:
        """The run's broker's process, as the machine lists it."""
        found = [pid for run, pid in self._announced().items() if run == run_id] or running(run_id)
        assert found, f"no broker of run {run_id} runs"
        self.pids.add(found[0])
        return found[0]

    def kill_broker(self, run_id="abc123"):
        """The broker gone at once, as on a host's reboot: no exit hook, no delete."""
        pid = self.broker_pid(run_id)
        os.kill(pid, signal.SIGKILL)
        try:
            os.waitpid(pid, 0)  # the run's stage started it from this process: no zombie left behind
        except ChildProcessError:
            pass
        self.until(lambda: not os.path.exists(f"/proc/{pid}"), 10)
        # Its run's stage, in this process, hears of its end a moment later, and only then takes away what says that the run has a
        # broker: one that starts before that sweeps no VM of the run's (VM-83), and it sweeps once.
        said = {"scope": "plugin", "prefix": "brokers/"}
        assert self.until(lambda: f"brokers/{run_id}" not in str(ask(self.sb.home, "list", said, "plugin:gcp-vm")["ok"]), 20), \
            f"the run {run_id} still says that it has a broker"

    gone = staticmethod(gone)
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
        return self.sb.sh(f". {REPO}/plugins/gcp-vm/agent-init.sh\necho \"$AGENT_MCP_SERVERS\"",
                          GCP_VM_SOCKET=self.socket(), PLUGIN_DIR=REPO / "plugins/gcp-vm", HOME=self.agent_home, **env)

    def agent_trusts(self, key: str) -> tuple[bool, str]:
        """Whether the agent's `ssh vm` (its ~/.ssh/config, as agent-init.sh left it) takes the host key."""
        options: dict = {}
        home = str(self.agent_home)
        fake_ssh.read_config(f"{home}/.ssh/config", "vm", options, home)
        return fake_ssh.decide("vm", "22", options, home, key, options.get("user", ""), env=self.vm_env())


@pytest.fixture
def gcp(sb, hosted, short_tmp):
    needs_services()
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
    g = Gcp(sb, hosted, short_tmp, gce, sshd.getsockname()[1], sshd)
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
    for pid in g.pids | set(g._announced().values()):
        try:
            if b"broker" in Path(f"/proc/{pid}/cmdline").read_bytes():
                os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    shutil.rmtree(g.links, ignore_errors=True)
    try:
        sshd.close()
    except OSError:
        pass
    server.shutdown()


class Mcp:
    """bin/mcp-server as the agent runs it: call(name) is a tool's (text, isError)."""

    def __init__(self, sock, state, **env):
        self.proc = subprocess.Popen(["python3", "-I", str(MCP_SERVER)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     text=True, env={**os.environ, "SANDBOX_LIB": str(REPO / "src"),
                                                     "GCP_VM_SOCKET": str(sock), "GCP_VM_MCP_STATE": str(state), **env})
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
    """mcp(**env): the agent's gcp-vm tools, on the run's broker."""
    servers = []

    def start(sock=None, **env):
        servers.append(Mcp(sock or gcp.socket(), short_tmp / "mcp-state", **env))
        return servers[-1]
    yield start
    for s in servers:
        s.proc.kill()
        s.proc.wait()

from acceptance.services import credentials_service, pytest_runtest_call  # noqa: E402,F401  the credentials service's daemon in a test's HOME
