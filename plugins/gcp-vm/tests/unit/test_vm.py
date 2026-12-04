"""plugins/gcp-vm/bin/vm and agent-init.sh: what the agent runs, and what its boot sets up."""
import json
import os
import socket
import stat
import subprocess
import sys
import threading

import pytest
from support.harness import REPO, stage

VM = REPO / "plugins/gcp-vm/bin/vm"


@pytest.fixture
def broker_sock(short_tmp):
    """answers(dict op -> answer): a socket answering each request with the answer for its op;
    `ssh` answers its answer and then echoes. The requests made are in .seen."""
    path = short_tmp / "vm.sock"
    server = socket.socket(socket.AF_UNIX)
    server.bind(str(path))
    server.listen()
    answers, seen = {}, []

    def serve():
        while True:
            try:
                conn, _ = server.accept()
            except OSError:
                return
            with conn:
                f = conn.makefile("rb")
                request = json.loads(f.readline())
                seen.append(request)
                conn.sendall(json.dumps(answers[request["op"]]).encode() + b"\n")
                if request["op"] == "ssh" and answers["ssh"].get("ok"):
                    while data := conn.recv(1024):
                        conn.sendall(data)
                f.close()
    threading.Thread(target=serve, daemon=True).start()
    serve.path, serve.answers, serve.seen = path, answers, seen
    yield serve
    server.close()


def vm(sock, *args, stdin=b""):
    return subprocess.run([sys.executable, str(VM), *args], input=stdin, capture_output=True, timeout=10,
                          env={**os.environ, "GCP_VM_SOCKET": str(sock.path)})


def test_up_prints_the_vm(broker_sock):
    broker_sock.answers["up"] = {"vm": {"name": "sandbox-vm-abc123"}}
    done = vm(broker_sock, "up")
    assert done.returncode == 0 and json.loads(done.stdout) == {"vm": {"name": "sandbox-vm-abc123"}}


@pytest.mark.parametrize("error,code,hint", [("quota", 3, "poll `vm quota`"), ("capacity", 4, "no zone of the region has room"),
                                             ("gce", 1, "")])
def test_up_exits_with_what_kept_it_from_a_vm(broker_sock, error, code, hint):
    broker_sock.answers["up"] = {"error": error, "message": "N2_CPUS is full"}
    done = vm(broker_sock, "up")
    assert done.returncode == code and b"vm: N2_CPUS is full" in done.stderr and hint.encode() in done.stderr


@pytest.mark.parametrize("available,code", [(True, 0), (False, 3)])
def test_quota_exits_0_while_there_is_room_and_3_while_not(broker_sock, available, code):
    broker_sock.answers["quota"] = {"available": available, "blocking": []}
    assert vm(broker_sock, "quota").returncode == code


def test_key_prints_the_key_alone(broker_sock):
    broker_sock.answers["key"] = {"key": "-----BEGIN OPENSSH PRIVATE KEY-----\nx\n"}
    assert vm(broker_sock, "key").stdout == b"-----BEGIN OPENSSH PRIVATE KEY-----\nx\n"


def test_proxy_relays_stdin_and_stdout_through_the_socket(broker_sock):
    broker_sock.answers["ssh"] = {"ok": True}
    done = vm(broker_sock, "proxy", stdin=b"SSH-2.0-test\r\n")
    assert done.returncode == 0 and done.stdout == b"SSH-2.0-test\r\n"


def test_proxy_without_a_vm_says_so(broker_sock):
    broker_sock.answers["ssh"] = {"error": "no-vm", "message": "this sandbox has no VM: run `vm up` first"}
    done = vm(broker_sock, "proxy")
    assert done.returncode == 1 and b"run `vm up` first" in done.stderr


def test_an_unknown_command_prints_the_usage(broker_sock):
    done = vm(broker_sock, "rm")
    assert done.returncode == 1 and b"vm up" in done.stderr and broker_sock.seen == []


def test_no_broker_is_a_clear_error(short_tmp):
    done = subprocess.run([sys.executable, str(VM), "status"], capture_output=True, timeout=10,
                          env={**os.environ, "GCP_VM_SOCKET": str(short_tmp / "none.sock")})
    assert done.returncode == 1 and b"the broker is not reachable" in done.stderr


# --- agent-init.sh --------------------------------------------------------------------------

def test_agent_stage_does_nothing_without_the_socket(sb, short_tmp):
    run = stage(sb, "gcp-vm", GCP_VM_SOCKET=short_tmp / "none.sock", PLUGIN_DIR=REPO / "plugins/gcp-vm")
    assert run.prompt == "" and not (sb.home / ".ssh").exists()


def test_agent_stage_sets_up_ssh_vm_and_briefs_the_agent(sb, broker_sock):
    broker_sock.answers["key"] = {"key": "PRIVATE\n"}
    (sb.home / ".ssh").mkdir(mode=0o700)
    (sb.home / ".ssh" / "config").write_text("Host other\n  User me\n")
    env = dict(GCP_VM_SOCKET=broker_sock.path, PLUGIN_DIR=REPO / "plugins/gcp-vm", GCP_VM_MACHINE_TYPE="n2-standard-8")
    run = stage(sb, "gcp-vm", **env)
    key = sb.home / ".ssh" / "gcp-vm"
    assert key.read_text() == "PRIVATE\n" and stat.S_IMODE(key.stat().st_mode) == 0o600
    conf = (sb.home / ".ssh" / "gcp-vm.conf").read_text()
    assert f"ProxyCommand {REPO}/plugins/gcp-vm/bin/vm proxy" in conf and f"IdentityFile {key}" in conf
    assert "User agent" in conf
    assert (sb.home / ".ssh" / "config").read_text() == "Include gcp-vm.conf\n\nHost other\n  User me\n"
    assert "n2-standard-8" in run.prompt and "vm quota" in run.prompt and "5 minutes" in run.prompt
    stage(sb, "gcp-vm", **env)  # a second boot (a resumed run) includes it once
    assert (sb.home / ".ssh" / "config").read_text().count("Include gcp-vm.conf") == 1


def test_agent_stage_adds_the_projects_own_briefing(sb, broker_sock):
    broker_sock.answers["key"] = {"key": "PRIVATE\n"}
    run = stage(sb, "gcp-vm", GCP_VM_SOCKET=broker_sock.path, PLUGIN_DIR=REPO / "plugins/gcp-vm",
                GCP_VM_BRIEFING="The Windows image is gs://images/win11.qcow2: `gcloud storage cp` it in the VM.")
    assert run.prompt.rstrip().endswith("The Windows image is gs://images/win11.qcow2: `gcloud storage cp` it in the VM.")
    assert "## Your Google Cloud VM" in run.prompt
