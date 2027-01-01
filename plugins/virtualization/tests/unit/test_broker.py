"""plugins/virtualization/host/broker.py, the KVM broker, over its own port, with the program of the VM's container as a process of this machine (conftest.py's `machine`) and stand-ins for the services; the VM's SSH server is the test's. And bin/kvm, which asks it."""
import contextlib
import hashlib
import json
import os
import socket
import struct
import subprocess
import sys
import threading
import time
import types

import pytest
from acceptance.plugin_containers import names_env
from support.harness import REPO, load
from support.poll import until

broker = load("plugins/virtualization/host/broker.py")
made = load("plugins/virtualization/tests/unit/conftest.py")
RUN, SECRET, PORT = "0a1b2c", "7" * 64, 7023
KEY = "ssh-ed25519 " + "A" * 68


class Data:
    """The plugin data service as the plugin of a run: `.entries` {(scope, key): text}, `.open` which runs are."""

    def __init__(self, entries=None, **runs):
        self.entries, self.open = {} if entries is None else entries, {f"{RUN}-1": True, **runs}

    def put(self, scope, key, data):
        self.entries[scope, key] = data

    def remove(self, scope, key):
        self.entries.pop((scope, key), None)

    def list(self, scope, prefix=None):
        return [k for s, k in list(self.entries) if s == scope and k.startswith(prefix or "")]

    def runs(self):
        return self.open


class NotThere(Exception):
    kind = "not_found"


class Sandbox:
    """The sandbox service: a registered container is the program, `.its`, at whose address it is found in the place of a name."""

    def __init__(self, machine):
        self.machine, self.its, self.specs, self.fails = machine, None, [], None

    def plugin_volume(self, name):
        return f"plugin/virtualization/{RUN}/{name}"

    def register_container(self, spec):
        if self.fails:
            raise self.fails
        self.specs.append(spec)
        self.its = self.machine(spec["env"]["KVM_SECRET"])
        return self.its.at

    def runtime(self, op, args):
        assert op == "workload.inspect" and args["name"] == self.its.at
        if not self.its.runs():
            raise NotThere("no such container")
        return {"state": "running", "exit": None}


@pytest.fixture
def b(machine, monkeypatch, tmp_path):
    """The broker serves: `.kvm(*args)` bin/kvm run to its end, `.bg(*args)` going on, `.ask(**request)` a connection with the request sent, `.logs_in` whether a login is taken, `.busy` how many processes of the agent's there are, `.logged`, `.sandbox`, `.data`, `.broker`."""
    its = types.SimpleNamespace(data=Data(), sandbox=Sandbox(machine), machine=machine, logs_in=True, busy=0, logged=[], logins=0, at=made.address())
    monkeypatch.setattr(broker, "TICK", 0.05)
    monkeypatch.setattr(broker.log, "info", its.logged.append)

    def login(self, vm, hosts, command):
        its.logins += 1
        self._wait(vm, lambda: False, 0.02)
        return None if not its.logs_in else str(its.busy) if command == broker.PROBE else ""
    monkeypatch.setattr(broker.Broker, "_login", login)
    its.claims = broker.Claims(its.data, RUN, 2, lambda s: None)
    its.broker = broker.Broker(run_id=RUN, sandbox=its.sandbox, claims=its.claims, image="claude-sandbox-kvm:x", group=42, cpus=3, memory_gb=2, disk_gb=4, image_gb=1, idle_minutes=5, own=True)
    monkeypatch.setattr(broker, "Server", type("Here", (broker.Server,), {"__init__": lambda self, at, handler: broker.socketserver.ThreadingTCPServer.__init__(self, (its.at, at[1]), handler)}))
    server = broker.serve(its.broker, PORT, SECRET)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    (tmp_path / "handed").mkdir()
    (tmp_path / "handed/plugin-virtualization").write_text(SECRET + "\n")
    (tmp_path / "ssh-keygen").write_text(f"""#!/bin/sh
if [ "$1" = -y ]; then echo "{KEY} agent"; else for last do :; done; echo private >"$last"; echo public >"$last.pub"; fi\n""")
    (tmp_path / "ssh-keygen").chmod(0o755)
    env = names_env({**os.environ, "SANDBOX_HANDED": str(tmp_path / "handed"), "HOME": str(tmp_path), "PATH": f"{tmp_path}:{os.environ['PATH']}"}, virtualization=its.at)
    command = [sys.executable, str(REPO / "plugins/virtualization/bin/kvm")]
    started = []

    def bg(*args):
        started.append(subprocess.Popen([*command, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env))
        return started[-1]

    def ask(**request):
        s = socket.create_connection((its.at, PORT), 5)
        s.settimeout(15)
        s.sendall(json.dumps({"secret": SECRET, **request}).encode() + b"\n")
        return s
    its.kvm = lambda *args: subprocess.run([*command, *args], stdin=subprocess.DEVNULL, capture_output=True, text=True, env=env, timeout=40)
    its.bg, its.ask, its.home = bg, ask, tmp_path
    its.status = lambda: json.loads(its.kvm("status").stdout)
    yield its
    its.broker.down()
    server.shutdown()
    server.server_close()
    for p in started:
        p.kill()
        p.wait()
        for pipe in (p.stdin, p.stdout, p.stderr):
            with contextlib.suppress(BrokenPipeError):
                pipe.close()


def image(b, size=300_000):
    data = made.qcow2(size)
    (b.home / "i.qcow2").write_bytes(data)
    return str(b.home / "i.qcow2"), hashlib.sha256(data).hexdigest()


# --- a place on the host (VIRT-25, VIRT-41) -----------------------------------------------------------------------------------------

def claims(entries, run, limit=2, **runs):
    return broker.Claims(Data(entries, **runs), run, limit, lambda s: None)


def test_VIRT_25_no_more_than_the_limit_have_a_place_and_a_refused_one_leaves_no_claim():
    entries, open_ = {}, {f"{r}-1": True for r in ("aaaaaa", "bbbbbb", "cccccc")}
    a, b_, c = (claims(entries, r[:6], **open_) for r in open_)
    a.take(), b_.take()
    with pytest.raises(broker.Over) as e:
        c.take()
    assert e.value.kind == "limit" and "limit of 2 VMs" in e.value.message and "again later" in e.value.message
    assert c.there() == {"aaaaaa", "bbbbbb"}
    a.release()
    c.take()
    assert c.there() == {"bbbbbb", "cccccc"}


def test_VIRT_41_the_claims_of_runs_that_are_not_open_go_and_count_for_nothing():
    entries = {("plugin", "vms/dddddd"): "", ("plugin", "vms/eeeeee"): "", ("plugin", "other"): ""}
    its = claims(entries, RUN, 1, **{"dddddd-1": False})
    its.take()
    assert set(entries) == {("run", "kvm"), ("plugin", f"vms/{RUN}"), ("plugin", "other")}


def test_a_place_that_is_free_by_the_next_try_is_had():
    entries = {("plugin", "vms/aaaaaa"): ""}
    its = broker.Claims(Data(entries, **{"aaaaaa-1": True}), RUN, 1, lambda s: entries.pop(("plugin", "vms/aaaaaa"), None))
    its.take()
    assert its.there() == {RUN}


def test_a_service_that_is_away_is_no_place(b):
    def away(*_):
        raise OSError("nobody there")
    b.data.list = away
    done = b.kvm("up")
    assert done.returncode == 1 and "nobody there" in done.stderr
    del b.data.list


# --- kvm up, down and status -----------------------------------------------------------------------------------------------------------

def test_VIRT_20_VIRT_29_a_vm_comes_up_is_described_and_goes_with_kvm_down(b):
    assert b.status() == {"vm": None, "last": None, "host": {"vms": 0, "hostVms": 2}}
    up = b.kvm("up")
    its = {"state": "up", "image": "the project's", "cpus": 3, "memoryGb": 2, "diskGb": 4, "connections": 0}
    assert up.returncode == 0 and its.items() <= json.loads(up.stdout).items() and "waiting for the VM to take an SSH login: 0 s" in up.stderr
    said = b.status()
    assert its.items() <= said["vm"].items() and said["vm"]["idleSeconds"] >= 0 and said["host"] == {"vms": 1, "hostVms": 2}
    assert b.kvm("up").returncode == 0 and len(b.sandbox.specs) == 1  # VIRT-24
    down = b.kvm("down")
    assert down.returncode == 0 and not b.sandbox.its.runs() and b.machine.files() == []
    said = b.status()
    assert said["vm"] is None and said["last"]["why"] == "kvm down" and said["last"]["ended"] and said["host"]["vms"] == 0
    assert b.kvm("down").returncode == 0
    assert [RUN in line and "project's" in line for line in b.logged] == [True, True] and "kvm down" in b.logged[1]  # LOG-45


def test_SEC_150_SEC_151_what_the_vms_container_is_started_with(b):
    b.kvm("up")
    [spec] = b.sandbox.specs
    assert {k: v for k, v in spec.items() if k not in ("command", "args", "env")} == {
        "name": f"claude-sandbox-kvm-{RUN}", "image": "claude-sandbox-kvm:x", "user": f"{os.getuid()}:42", "features": ["kvm"], "unprivileged": True, "reaper": True, "cleanup": True, "outbound": True, "reached": "broker",
        "mounts": [{"source": {"volume": f"plugin/virtualization/{RUN}/vm"}, "target": "/vm", "readonly": False}]}
    assert set(spec["env"]) == {"KVM_SECRET"} and len(bytes.fromhex(spec["env"]["KVM_SECRET"])) == 32  # SEC-152


def test_VIRT_28_kvm_down_ends_a_start_and_says_so_to_each_who_waits(b):
    b.logs_in = False
    first, second = b.bg("up"), b.bg("up")
    assert until(lambda: b.logins > 1)
    assert b.status()["vm"]["state"] == "coming up"
    refused = b.kvm("up", "--image", image(b)[0])
    assert refused.returncode == 1 and "kvm down" in refused.stderr
    assert b.kvm("down").returncode == 0
    for one in (first, second):
        assert one.wait(10) == 1 and "`kvm down` ended the start" in one.stderr.read()
    assert b.status()["last"]["why"] == "kvm down"


def test_VIRT_39_a_qemu_that_ends_as_it_starts_is_said_with_its_status_and_last_words(b):
    b.logs_in = False
    b.machine.ends("echo 'qemu: failed to initialize kvm: no' >&2; exit 1")
    up = b.kvm("up")
    assert up.returncode == 1 and "QEMU ended with exit status 1" in up.stderr and "failed to initialize kvm" in up.stderr
    said = b.status()
    assert said["vm"] is None and "exit status 1" in said["last"]["why"] and "failed to initialize kvm" in said["last"]["why"] and said["host"]["vms"] == 0
    assert "\n" not in b.logged[1] and "failed to initialize kvm" in b.logged[1]  # one line
    b.logs_in = True
    b.machine.ends("")
    assert b.kvm("up").returncode == 0 and b.sandbox.its.runs() and len(b.sandbox.specs) == 2


def test_VIRT_39_a_guest_that_powers_off(b):
    b.machine.ends("sleep 1; exit 0")
    assert b.kvm("up").returncode == 0
    assert until(lambda: b.status()["vm"] is None) and b.status()["last"]["why"] == "QEMU ended with exit status 0"


def test_a_container_that_is_killed_is_the_runs_no_more(b):
    b.kvm("up")
    b.sandbox.its.process.kill()
    assert until(lambda: b.status()["vm"] is None) and "container ended" in b.status()["last"]["why"]


@pytest.mark.parametrize("own, agents, limit", [(True, False, "OWN_IMAGE"), (False, False, "OTHER_IMAGE"), (True, True, "OTHER_IMAGE")])
def test_VIRT_22_a_vm_that_takes_no_login_in_its_time_is_ended_with_its_console(b, monkeypatch, own, agents, limit):
    b.broker.own, b.logs_in = own, False
    for name in ("OWN_IMAGE", "OTHER_IMAGE"):
        monkeypatch.setattr(broker, name, 1 if name == limit else 60)
    began = time.monotonic()
    up = b.kvm("up", *(["--image", image(b)[0]] if agents else []))
    assert up.returncode == 1 and 1 <= time.monotonic() - began < 30 and "took no SSH login within 1 s" in up.stderr and "serial console" in up.stderr
    assert [line for line in up.stderr.splitlines() if line.startswith("console line")] == [f"console line {n}" for n in range(11, 31)]
    assert "no SSH login" in b.status()["last"]["why"] and not b.sandbox.its.runs()


def test_VIRT_25_at_the_limit_kvm_up_exits_3_before_an_image_is_read(b):
    b.data.open.update({"aaaaaa-1": True, "bbbbbb-1": True})
    b.data.entries.update({("plugin", "vms/aaaaaa"): "", ("plugin", "vms/bbbbbb"): ""})
    for args in ((), ("--image", str(b.home / "nobody-has-it"))):
        done = b.kvm("up", *args)
        assert done.returncode == 3 and "limit of 2" in done.stderr and "again later" in done.stderr and "nobody-has-it" not in done.stderr
    assert not b.sandbox.specs and b.status() == {"vm": None, "last": None, "host": {"vms": 2, "hostVms": 2}}


def test_a_container_that_cannot_be_started_is_said_and_frees_the_place(b):
    b.sandbox.fails = RuntimeError("Docker says no")
    done = b.kvm("up")
    assert done.returncode == 1 and "Docker says no" in done.stderr and b.status()["host"]["vms"] == 0 and b.status()["last"] is None


def test_VIRT_23_who_waits_hears_again_and_again_for_how_long(b, monkeypatch):
    monkeypatch.setattr(broker, "SAYS", 0.5)
    b.logs_in = False
    up = b.bg("up")
    said = [up.stderr.readline() for _ in range(6)]
    b.kvm("down")
    assert [line for line in said if line.startswith("kvm: waiting for the VM to take an SSH login: ")][-1].rstrip().endswith("1 s")


# --- an image of the agent's (VIRT-21, VIRT-26, VIRT-27) -----------------------------------------------------------------------------------------

def test_VIRT_21_a_file_is_streamed_and_its_sum_said(b):
    path, digest = image(b, 3_000_000)
    up = b.kvm("up", "--image", path, "--sha256", digest.upper())
    assert up.returncode == 0 and digest in up.stderr and digest in json.loads(up.stdout)["image"], up.stderr
    assert hashlib.sha256((b.machine.volume / "image.qcow2").read_bytes()).hexdigest() == digest and "the agent's" in b.logged[0]


def test_VIRT_26_a_check_that_refuses_is_named_and_the_next_image_is_taken(b):
    path, _ = image(b)
    up = b.kvm("up", "--image", path, "--sha256", "0" * 64)
    assert up.returncode == 1 and "SHA-256" in up.stderr and b.machine.files() == []
    (b.home / "bad").write_bytes(made.qcow2(backing=8))
    up = b.kvm("up", "--image", str(b.home / "bad"))
    assert up.returncode == 1 and "backing file" in up.stderr and b.status()["vm"] is None and b.status()["last"] is None
    assert b.kvm("up", "--image", path).returncode == 0


def test_VIRT_27_an_image_that_cannot_be_read_starts_nothing(b):
    done = b.kvm("up", "--image", str(b.home / "nobody-has-it"))
    assert done.returncode == 1 and "nobody-has-it" in done.stderr and "No such file" in done.stderr
    assert until(lambda: b.status()["vm"] is None) and not b.sandbox.specs


def test_VIRT_27_a_kvm_up_that_is_killed_before_the_image_is_whole_leaves_nothing(b):
    os.mkfifo(b.home / "slow")
    up = b.bg("up", "--image", str(b.home / "slow"))
    with open(b.home / "slow", "wb", buffering=0) as f:
        f.write(made.qcow2(1000))
        assert until(lambda: b.machine.files() == ["image.qcow2"])
        up.kill()
    assert until(lambda: b.broker.vm is None) and b.status()["vm"] is None and not b.sandbox.its.runs() and b.machine.files() == []


@pytest.mark.parametrize("reset", [True, False], ids=["its connection reset", "its connection closed"])
def test_VIRT_27_a_kvm_up_that_is_gone_before_it_is_asked_for_its_image_leaves_nothing(b, reset):
    """Regression: it waited for an earlier VM to end and went meanwhile, so that nobody was left to send the image, and nobody to notice: the VM was "coming up" from then on, with a place on the host."""
    before = b.broker.vm = broker.VM(KEY, False, None, time.monotonic)
    before.state = "ending"
    s = b.ask(op="up", key=KEY, image=True)
    time.sleep(0.3)  # the broker has the request, and waits
    if reset:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
    s.close()
    with b.broker.changed:
        b.broker.vm = None
        b.broker.changed.notify_all()
    time.sleep(0.5)
    assert until(lambda: b.broker.vm is None) and not b.sandbox.specs and ("plugin", f"vms/{RUN}") not in b.data.entries
    assert b.kvm("up").returncode == 0


def test_VIRT_27_a_kvm_up_that_goes_as_it_is_asked_for_its_image_leaves_nothing(b, monkeypatch):
    """Regression: the same, the first lines to it still taken by a connection that nobody reads any more."""
    say = broker.Talk.say

    def gone(self, **what):
        if "send" in what:
            raise BrokenPipeError
        say(self, **what)
    monkeypatch.setattr(broker.Talk, "say", gone)
    with b.ask(op="up", key=KEY, image=True):
        time.sleep(0.5)
        assert until(lambda: b.broker.vm is None) and not b.sandbox.specs and ("plugin", f"vms/{RUN}") not in b.data.entries


def test_VIRT_27_a_kvm_up_that_ends_later_leaves_the_vm_coming_up(b):
    b.logs_in = False
    up = b.bg("up", "--image", image(b)[0])
    assert until(lambda: b.logins > 1)
    up.kill()
    b.logs_in = True
    assert until(lambda: b.status()["vm"]["state"] == "up")


# --- the key (SEC-158, SEC-159) -----------------------------------------------------------------------------------------------------------------

def test_SEC_158_the_agents_key_is_made_once_and_its_public_half_alone_sent(b):
    b.kvm("up")
    key = b.home / ".ssh/kvm_ed25519"
    assert key.read_text() == "private\n" and [p.name for p in (b.home / ".ssh").iterdir()] == ["kvm_ed25519"]
    key.write_text("the first\n")
    b.kvm("down"), b.kvm("up")
    assert key.read_text() == "the first\n"
    for wrong in (None, "", "ssh-rsa AAAA", KEY + "\nssh-ed25519 AAAA", 5):
        with b.ask(op="up", key=wrong) as s:
            assert made.line(s)["error"] == "request"


def test_SEC_159_each_vm_has_a_host_key_of_its_own_which_the_agent_is_told(b):
    b.kvm("up")
    first = b.kvm("hostkeys").stdout
    b.kvm("down")
    assert b.kvm("hostkeys").stdout == ""
    b.kvm("up")
    second = b.kvm("hostkeys").stdout
    assert all(line.startswith("kvm ssh-ed25519 ") and line.endswith("\n") for line in (first, second)) and first != second


@pytest.mark.parametrize("own", [True, False])
def test_VIRT_36_the_seed_has_the_users_their_keys_and_the_vms_host_key(own):
    found = broker.seed("the-agents", "the-brokers", ("private", "public"), own)
    user = found["user-data"]
    assert user.startswith("#cloud-config\n")
    data = json.loads(user.partition("\n")[2])
    assert {u["name"]: u["ssh_authorized_keys"] for u in data["users"]} == {"agent": ["the-agents"], "broker": ["the-brokers"]} and [u.get("sudo") for u in data["users"]] == ["ALL=(ALL) NOPASSWD:ALL", None]
    assert data["ssh_keys"] == {"ed25519_private": "private", "ed25519_public": "public"} and data["ssh_deletekeys"] is True and ("bootcmd" in data) is own
    assert broker.seed("a", "b", ("c", "d"), own)["meta-data"] != found["meta-data"]


# --- ssh kvm (VIRT-31, VIRT-32) ----------------------------------------------------------------------------------------------------------------------

@pytest.fixture
def sshd(b):
    """`sshd(says)`: an SSH server of the VM's that is up, says that and then echoes; each connection is ended before a word as long as `says` is empty."""
    servers = []

    def start(says=b"SSH-2.0-x\r\n", silent=0):
        server = socket.create_server((b.sandbox.its.at, broker.SSH))
        servers.append(server)
        left = [silent]

        def one(c):
            with c:
                c.sendall(says)
                while data := c.recv(1 << 16):
                    c.sendall(data)

        def serve():
            while True:
                try:
                    c, _ = server.accept()
                except OSError:
                    return
                if left[0]:
                    left[0] -= 1
                    c.close()
                    continue
                threading.Thread(target=one, args=(c,), daemon=True).start()
        threading.Thread(target=serve, daemon=True).start()
    yield start
    for server in servers:
        server.shutdown(socket.SHUT_RDWR)
        server.close()


def test_VIRT_31_VIRT_29_a_connection_is_relayed_whole_and_counted(b, sshd):
    b.kvm("up")
    sshd(silent=1)  # the first finds nobody behind QEMU's port yet
    proxy = b.bg("proxy")
    assert proxy.stdout.readline() == "SSH-2.0-x\n" and b.status()["vm"]["connections"] == 1
    much = "x" * 300_000
    got = []
    reading = threading.Thread(target=lambda: got.append(proxy.stdout.read()))
    reading.start()
    proxy.stdin.write(much)
    proxy.stdin.close()
    reading.join(10)
    assert got == [much] and proxy.wait(10) == 0
    assert until(lambda: b.status()["vm"]["connections"] == 0)


def test_VIRT_32_why_there_is_no_connection_is_said(b, monkeypatch):
    monkeypatch.setattr(broker, "ANSWERS", 1.0)
    done = b.kvm("proxy")
    assert done.returncode == 1 and "run `kvm up` first" in done.stderr
    b.logs_in = False
    b.bg("up")
    assert until(lambda: b.logins)
    assert "still coming up" in b.kvm("proxy").stderr
    b.logs_in = True
    assert until(lambda: b.status()["vm"]["state"] == "up")
    done = b.kvm("proxy")
    assert done.returncode == 1 and "SSH port does not answer within 1 s" in done.stderr and b.status()["vm"]["connections"] == 0


# --- an idle VM (VIRT-42, VIRT-43) ----------------------------------------------------------------------------------------------------------------------

def test_VIRT_42_a_vm_that_nobody_uses_is_ended_and_says_why(b):
    b.broker.idle = 1
    b.kvm("up")
    assert until(lambda: b.status()["vm"] is None, 15) and "idle" in b.status()["last"]["why"]
    assert until(lambda: b.broker.vm is None) and not b.sandbox.its.runs() and "idle" in b.logged[1]  # which it is some moments after it is nobody's any more


@pytest.mark.parametrize("how", ["a process", "a connection", "never"])
def test_VIRT_42_VIRT_43_what_keeps_a_vm(b, sshd, how):
    b.broker.idle, b.busy = 0 if how == "never" else 1, int(how == "a process")
    b.kvm("up")
    sshd()
    proxy = b.bg("proxy") if how == "a connection" else None
    time.sleep(2.5)
    assert b.status()["vm"]["state"] == "up"
    if how == "never":
        return
    b.busy = 0
    if proxy:
        proxy.kill()
    assert until(lambda: b.status()["vm"] is None, 15)


def test_VIRT_43_a_login_that_fails_counts_no_process(b):
    b.broker.idle, b.busy = 1, 1
    b.kvm("up")
    b.logs_in = False
    assert until(lambda: b.status()["vm"] is None, 15)


@pytest.mark.skipif(not os.path.exists("/proc/self/cgroup"), reason="no /proc")
def test_VIRT_43_the_look_counts_the_agents_processes_where_there_are_no_slices(tmp_path):
    """Without a slice of its own the login counts by the user; the user `agent` is here whoever runs this."""
    (tmp_path / "id").write_text(f"#!/bin/sh\necho {os.getuid()}\n")
    (tmp_path / "id").chmod(0o755)
    (tmp_path / "grep").write_text("#!/bin/sh\nexit 1\n")
    (tmp_path / "grep").chmod(0o755)
    look = lambda: int(subprocess.run(["sh", "-c", broker.PROBE], env={"PATH": f"{tmp_path}:{os.environ['PATH']}"}, capture_output=True, text=True).stdout)  # noqa: E731
    assert look() >= 2
    (tmp_path / "id").write_text("#!/bin/sh\nexit 1\n")
    assert look() == 0


# --- its port, and the command --------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("first", [{}, {"secret": None}, {"secret": "7" * 63}, {"secret": "8" * 64}])
def test_SEC_115_a_request_without_the_secret_is_ended_unanswered(b, first):
    with b.ask(**{"op": "up", "key": KEY, "secret": None, **first}) as s:
        assert s.recv(100) == b"" and b.broker.vm is None


def test_an_op_there_is_not_is_an_error(b):
    with b.ask(op="dance") as s:
        assert "dance" in made.line(s)["message"]


def test_VIRT_30_the_command_without_its_secret(b):
    (b.home / "handed/plugin-virtualization").unlink()
    done = b.kvm("status")
    assert done.returncode == 1 and "virtualization:7023" in done.stderr and "another broker" in done.stderr
