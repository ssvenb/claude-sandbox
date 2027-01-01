"""plugins/gcp-vm/bin/gcp and agent-init.sh: what the agent runs, and what its boot sets up."""
import json
import os
import socket
import subprocess
import sys
import threading
import time

import pytest
from acceptance.plugin_containers import names_env
from support.harness import REPO, stage

VM = REPO / "plugins/gcp-vm/bin/gcp"
PORT, SECRET = 7022, "5" * 64
NOWHERE = "127.0.0.2"  # where nobody listens


def listening():
    """A socket on the broker's port, at an address of its own on this machine, as its container has one."""
    return socket.create_server((f"127.{os.getpid() % 250 + 1}.{os.urandom(1)[0]}.{os.urandom(1)[0] % 250 + 1}", PORT))


def container(folder, address, **env) -> dict:
    """What a process in the agent's container has: the name `gcp-vm`, which leads to `address`, and the secret in `folder` (SBX-39)."""
    folder.mkdir(exist_ok=True)
    (folder / "plugin-gcp-vm").write_text(SECRET)
    return names_env({**os.environ, "SANDBOX_HANDED": str(folder), **env}, gcp_vm=address)


@pytest.fixture
def broker_there(short_tmp):
    """answers(dict op -> answer, or a function giving it: one that waits holds that request back
    while others are answered): a broker answering each request with the answer for its op; `ssh`
    answers its answer and then echoes. The requests made are in .seen."""
    server = listening()
    answers, seen = {}, []

    def one(conn):
        with conn:
            f = conn.makefile("rb")
            request = json.loads(f.readline())
            seen.append(request)
            said = answers[request["op"]]
            said = said() if callable(said) else said
            conn.sendall(json.dumps(said).encode() + b"\n")
            if request["op"] == "ssh" and said.get("ok"):
                while data := conn.recv(1024):
                    conn.sendall(data)
            f.close()

    def serve():
        while True:
            try:
                conn, _ = server.accept()
            except OSError:
                return
            threading.Thread(target=one, args=(conn,), daemon=True).start()
    threading.Thread(target=serve, daemon=True).start()
    serve.env, serve.answers, serve.seen = container(short_tmp / "handed", server.getsockname()[0]), answers, seen
    yield serve
    # Wakes the accept() blocked in serve(): closed alone, it would go on accepting on the fd number,
    # which a later test's socket may get, and answer that test's requests with these answers.
    try:
        server.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    server.close()


def vm(sock, *args, stdin=b""):
    return subprocess.run([sys.executable, str(VM), *args], input=stdin, capture_output=True, timeout=30, env=sock.env)


def test_up_prints_the_vm(broker_there):
    broker_there.answers["up"] = {"vm": {"name": "sandbox-vm-abc123"}}
    done = vm(broker_there, "up")
    assert done.returncode == 0 and json.loads(done.stdout) == {"vm": {"name": "sandbox-vm-abc123"}}
    assert broker_there.seen == [{"op": "up", "secret": SECRET}]  # SEC-115


@pytest.mark.parametrize("error,code,hint", [("quota", 3, "poll `gcp quota`"), ("capacity", 4, "no zone of the region has room"),
                                             ("gce", 1, "")])
def test_up_exits_with_what_kept_it_from_a_vm(broker_there, error, code, hint):
    broker_there.answers["up"] = {"error": error, "message": "N2_CPUS is full"}
    done = vm(broker_there, "up")
    assert done.returncode == code and b"gcp: N2_CPUS is full" in done.stderr and hint.encode() in done.stderr


@pytest.mark.parametrize("available,code", [(True, 0), (False, 3)])
def test_quota_exits_0_while_there_is_room_and_3_while_not(broker_there, available, code):
    broker_there.answers["quota"] = {"available": available, "blocking": []}
    assert vm(broker_there, "quota").returncode == code


def test_key_prints_the_key_alone(broker_there):
    broker_there.answers["key"] = {"key": "-----BEGIN OPENSSH PRIVATE KEY-----\nx\n"}
    assert vm(broker_there, "key").stdout == b"-----BEGIN OPENSSH PRIVATE KEY-----\nx\n"


def test_hostkeys_prints_known_hosts_lines_for_vm(broker_there):
    broker_there.answers["hostkeys"] = {"hostkeys": ["ssh-ed25519 AAAAed", "ecdsa-sha2-nistp256 AAAAec"]}
    done = vm(broker_there, "hostkeys")
    assert done.returncode == 0 and done.stdout == b"gcp ssh-ed25519 AAAAed\ngcp ecdsa-sha2-nistp256 AAAAec\n"
    broker_there.answers["hostkeys"] = {"hostkeys": []}
    assert vm(broker_there, "hostkeys").stdout == b""


def test_a_broker_that_closes_without_an_answer_is_an_error(short_tmp):
    """VM-121: the broker's answer lost (it failed on the request) is no `{}` and exit 0."""
    server = listening()

    def mute():
        conn, _ = server.accept()
        conn.recv(1024)
        conn.close()
    threading.Thread(target=mute, daemon=True).start()
    done = subprocess.run([sys.executable, str(VM), "up"], capture_output=True, timeout=30, env=container(short_tmp / "handed", server.getsockname()[0]))
    server.close()
    assert done.returncode == 1 and done.stdout == b"" and b"without an answer" in done.stderr


def test_proxy_relays_stdin_and_stdout_through_the_broker(broker_there):
    broker_there.answers["ssh"] = {"ok": True}
    done = vm(broker_there, "proxy", stdin=b"SSH-2.0-test\r\n")
    assert done.returncode == 0 and done.stdout == b"SSH-2.0-test\r\n"


def test_proxy_without_a_vm_says_so(broker_there):
    broker_there.answers["ssh"] = {"error": "no-vm", "message": "this sandbox has no VM: run `gcp up` first"}
    done = vm(broker_there, "proxy")
    assert done.returncode == 1 and b"run `gcp up` first" in done.stderr


def test_an_unknown_command_prints_the_usage(broker_there):
    done = vm(broker_there, "rm")
    assert done.returncode == 1 and b"gcp up" in done.stderr and broker_there.seen == []


def test_VM_122_no_broker_is_a_clear_error_that_names_its_address(short_tmp):
    env = container(short_tmp / "handed", NOWHERE)
    for names in (env["FAKE_CONTAINER_NAMES"], "another=127.0.0.1"):  # its container ended, or is gone, and its name with it
        done = subprocess.run([sys.executable, str(VM), "status"], capture_output=True, timeout=30, env={**env, "FAKE_CONTAINER_NAMES": names})
        assert done.returncode == 1 and b"gcp: the broker does not answer at gcp-vm:7022: " in done.stderr and b"Traceback" not in done.stderr
    (short_tmp / "handed/plugin-gcp-vm").unlink()
    done = subprocess.run([sys.executable, str(VM), "status"], capture_output=True, timeout=30, env=env)
    assert done.returncode == 1 and b"no secret for the broker at gcp-vm:7022" in done.stderr and b"Traceback" not in done.stderr


# --- agent-init.sh --------------------------------------------------------------------------

def test_agent_stage_does_nothing_without_the_brokers_secret(sb, short_tmp):
    run = sb.sh(f'. {REPO}/plugins/gcp-vm/agent-init.sh\necho "[${{AGENT_MCP_SERVERS:-}}]"',
                SANDBOX_HANDED=short_tmp / "none", PLUGIN_DIR=REPO / "plugins/gcp-vm").ok()
    assert run.prompt == "" and run.out == "[]\n" and not (sb.home / ".ssh").exists()


def test_agent_stage_sets_up_ssh_vm_and_gives_the_agent_its_tools(sb, broker_there):
    """What the VM is and how long it lives is in the tools' description: the briefing says nothing."""
    (sb.home / ".ssh").mkdir(mode=0o700)
    (sb.home / ".ssh" / "config").write_text("Host other\n  User me\n")
    env = dict(SANDBOX_HANDED=broker_there.env["SANDBOX_HANDED"], PLUGIN_DIR=REPO / "plugins/gcp-vm", GCP_VM_MACHINE_TYPE="n2-standard-8")
    run = sb.sh(f'. {REPO}/plugins/gcp-vm/agent-init.sh\necho "$AGENT_MCP_SERVERS"', **env).ok()
    # VM-73: the key the broker hands over in /run/credentials while a VM exists; none copied to ~/.ssh.
    assert not (sb.home / ".ssh" / "gcp-vm").exists()
    conf = (sb.home / ".ssh" / "gcp-vm.conf").read_text()
    assert f"ProxyCommand {REPO}/plugins/gcp-vm/bin/gcp proxy" in conf and "IdentityFile /run/credentials/gcp-vm-agent-key\n" in conf
    assert "User agent" in conf
    # SEC-71: the VM's host keys, as the broker learnt them, and no other.
    assert f"KnownHostsCommand {REPO}/plugins/gcp-vm/bin/gcp hostkeys" in conf and "HostKeyAlias gcp" in conf and "Host gcp\n" in conf
    assert "StrictHostKeyChecking yes" in conf and "UserKnownHostsFile none" in conf
    assert "StrictHostKeyChecking no" not in conf and "/dev/null" not in conf
    assert (sb.home / ".ssh" / "config").read_text() == "Include gcp-vm.conf\n\nHost other\n  User me\n"
    assert run.prompt == ""
    assert json.loads(run.out.splitlines()[-1]) == {
        "gcp-vm": {"command": "python3", "args": ["-I", f"{REPO}/plugins/gcp-vm/bin/mcp-server"]}}
    stage(sb, "gcp-vm", **env)  # a second boot (a resumed run) includes it once
    assert (sb.home / ".ssh" / "config").read_text().count("Include gcp-vm.conf") == 1


# --- the agent's tools: bin/mcp-server -----------------------------------------------------------

MCP_SERVER = REPO / "plugins/gcp-vm/bin/mcp-server"


class Mcp:
    """bin/mcp-server as the agent runs it, for the whole test: call(name) is a tool's (text, isError)."""

    def __init__(self, sock, state, **env):
        self.proc = subprocess.Popen(["python3", "-I", str(MCP_SERVER)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     text=True, env={**sock.env, "SANDBOX_LIB": str(REPO / "src"), "GCP_VM_MCP_STATE": str(state), **env})
        self.id = 0
        assert self.send("initialize", {"protocolVersion": "2025-06-18"})["serverInfo"]["name"] == "gcp-vm"

    def send(self, method, params=None):
        self.id += 1
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.id, "method": method, "params": params or {}}) + "\n")
        self.proc.stdin.flush()
        return json.loads(self.proc.stdout.readline())["result"]

    def call(self, name):
        result = self.send("tools/call", {"name": name, "arguments": {}})
        return result["content"][0]["text"], result["isError"]

    def until(self, name, done, tries=100):
        for _ in range(tries):
            said = self.call(name)
            if done(said[0]):
                return said
            time.sleep(0.05)
        raise AssertionError(f"{name} kept saying {said}")


@pytest.fixture
def mcp(broker_there, short_tmp):
    servers = []

    def start(**env):
        servers.append(Mcp(broker_there, short_tmp / "state", **env))
        return servers[-1]
    yield start
    for s in servers:
        s.proc.kill()


def test_the_agent_has_a_start_and_a_status_tool_that_say_what_the_vm_is(mcp, broker_there):
    tools = mcp(GCP_VM_MACHINE_TYPE="n2-standard-8",
                GCP_VM_BRIEFING="The Windows image is gs://images/win11.qcow2.").send("tools/list")["tools"]
    assert [t["name"] for t in tools] == ["start", "status"]
    for tool in tools:
        text = tool["description"]
        assert "n2-standard-8" in text and "`ssh gcp`" in text and "5 minutes" in text and "5 hours" in text
        assert text.endswith("From the project: The Windows image is gs://images/win11.qcow2.")
    assert "returns at once" in tools[0]["description"]


def test_start_returns_at_once_and_status_says_when_the_vm_is_up(mcp, broker_there):
    release = threading.Event()
    up = {"vm": {"name": "sandbox-vm-abc123", "zone": "europe-west4-a"}}
    broker_there.answers["status"] = {"vm": None}
    broker_there.answers["up"] = lambda: (release.wait(10), broker_there.answers.update(status=up), up)[2]
    agent = mcp()
    assert agent.call("status") == ("There is no VM: start creates one.", False)
    assert agent.call("start") == ("Starting the VM: that takes a minute or two. Call status until it says it is up.", False)
    assert agent.until("status", lambda t: "starting" in t)[0].startswith("The VM is starting (")
    assert agent.call("start") == ("The VM is already starting: call status until it is up.", False)
    release.set()
    text, failed = agent.until("status", lambda t: "is up" in t)
    assert not failed and text.startswith("The VM is up: `ssh gcp` reaches it.") and "sandbox-vm-abc123" in text
    assert agent.call("start")[0].startswith("The VM is already up")
    assert [r["op"] for r in broker_there.seen].count("up") == 1


def test_a_start_outlives_the_server_that_began_it(mcp, broker_there):
    """The agent restarted mid-start: its next server still knows the VM is starting."""
    release = threading.Event()
    broker_there.answers["status"] = {"vm": None}
    broker_there.answers["up"] = lambda: (release.wait(10), {"error": "gce", "message": "boom"})[1]
    first = mcp()
    first.call("start")
    first.proc.kill()
    second = mcp()
    assert second.until("status", lambda t: "starting" in t)[0].startswith("The VM is starting")
    release.set()
    assert second.until("status", lambda t: "failed" in t) == ("The last start failed: boom", True)


@pytest.mark.parametrize("room, says", [
    (True, "There is room now: call start again."),
    (False, "There is still no room. That is not an error to work around: call status again every minute or so"),
])
def test_status_after_a_start_the_quota_refused_says_whether_there_is_room_now(mcp, broker_there, room, says):
    broker_there.answers["status"] = {"vm": None}
    broker_there.answers["up"] = {"error": "quota", "message": "N2_CPUS is full"}
    broker_there.answers["quota"] = {"available": room, "blocking": []}
    agent = mcp()
    agent.call("start")
    text, failed = agent.until("status", lambda t: "failed" in t)
    assert not failed and text.startswith("The last start failed: N2_CPUS is full ") and says in text
    assert "gcp quota" not in text  # the CLI's advice is not the tools'


def test_status_after_no_zone_had_room_says_to_start_again_later(mcp, broker_there):
    broker_there.answers["status"] = {"vm": None}
    broker_there.answers["up"] = {"error": "capacity", "message": "no zone in europe-west4 had room"}
    agent = mcp()
    agent.call("start")
    assert agent.until("status", lambda t: "failed" in t) == (
        "The last start failed: no zone in europe-west4 had room Call start again in a few minutes.", False)


def test_a_start_killed_before_it_ended_is_not_starting_forever(mcp, broker_there, short_tmp):
    broker_there.answers["status"] = {"vm": None}
    state = short_tmp / "state"
    state.mkdir()
    (state / "pid").write_text("999999999")  # no such process, and no exit status written
    assert mcp().call("status") == ("There is no VM: start creates one.", False)


def test_the_tools_say_when_the_broker_is_not_there(mcp, short_tmp):
    agent = Mcp(type("S", (), {"env": container(short_tmp / "handed", NOWHERE)}), short_tmp / "state")
    try:
        text, failed = agent.call("start")
        assert failed and "the broker does not answer at gcp-vm:7022" in text
        assert agent.call("status")[1]
    finally:
        agent.proc.kill()
