"""plugins/gcp-vm running: bin/vm in the sandbox, host/broker.py on the host, a fake Compute Engine
behind it and an echo server for the VM's SSH. What each part decides is in ../unit/."""
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time

import pytest
from support.harness import REPO, load

fake = load("plugins/gcp-vm/tests/fake_gce.py")
BROKER = REPO / "plugins/gcp-vm/host/broker.py"
VM = REPO / "plugins/gcp-vm/bin/vm"


@pytest.fixture
def running(tmp_path, short_tmp, request):
    """A broker for run abc123, its socket, the fake project's state, and `vm`; with
    indirect parametrization, the broker's extra arguments."""
    gce = fake.GceState()
    server = fake.Server(gce)
    sshd = socket.create_server(("127.0.0.1", 0))

    def echo():
        while True:
            try:
                conn, _ = sshd.accept()
            except OSError:
                return
            threading.Thread(target=answer, args=(conn,), daemon=True).start()

    def answer(conn):  # echoes until the client's input ends, then closes, as sshd would
        with conn:
            while data := conn.recv(1024):
                conn.sendall(data)
    threading.Thread(target=echo, daemon=True).start()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "ssh").write_text("#!/bin/sh\necho 0\n")  # the broker's own login: in, nothing of the agent's running
    (bin_dir / "ssh").chmod(0o755)
    state = short_tmp / "abc123"
    state.mkdir()
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "GCP_VM_API": server.url,
           "GCP_VM_SSH_PORT": str(sshd.getsockname()[1]), "PYTHONPATH": str(fake.google_stub(tmp_path / "stub"))}
    proc = subprocess.Popen([sys.executable, str(BROKER), "--state-dir", str(state), "--run-id", "abc123",
                             "--project", fake.PROJECT, "--region", fake.REGION, "--service-account", "vms@p.iam.gserviceaccount.com",
                             "--owner-pid", str(os.getpid()),
                             *(a.replace("{items}", str(short_tmp / "items.json")) for a in getattr(request, "param", ()))],
                            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    sock = state / "sandbox" / "vm.sock"
    for _ in range(100):
        if sock.exists() or proc.poll() is not None:
            break
        time.sleep(0.05)
    assert sock.exists(), proc.stderr.read() if proc.poll() is not None else "no socket"

    def vm(*args, stdin=b""):
        return subprocess.run([sys.executable, str(VM), *args], input=stdin, capture_output=True, timeout=30,
                              env={**os.environ, "GCP_VM_SOCKET": str(sock)})
    vm.gce, vm.proc = gce, proc
    yield vm
    proc.kill()
    proc.wait()
    sshd.close()
    server.shutdown()


def test_up_ssh_down(running):
    assert running("quota").returncode == 0
    up = running("up")
    assert up.returncode == 0, up.stderr
    assert json.loads(up.stdout)["vm"]["name"] == "sandbox-vm-abc123" and list(running.gce.instances) == ["sandbox-vm-abc123"]
    proxied = running("proxy", stdin=b"SSH-2.0-OpenSSH_9.2\r\n")
    assert proxied.returncode == 0 and proxied.stdout == b"SSH-2.0-OpenSSH_9.2\r\n"
    assert json.loads(running("status").stdout)["vm"]["machineType"] == "n2-standard-4"
    assert running("down").returncode == 0 and running.gce.instances == {}
    assert json.loads(running("status").stdout) == {"vm": None}


@pytest.fixture
def items_file(short_tmp):
    return short_tmp / "items.json"


@pytest.mark.parametrize("running", [("--items-file", "{items}")], indirect=True)
def test_the_vm_is_on_the_web_uis_session_while_it_exists(running, items_file):
    assert running("up").returncode == 0
    [item] = json.loads(items_file.read_text())
    assert (item["run_id"], item["ref"], item["icon"]) == ("abc123", "VM", "vm")
    assert running("down").returncode == 0 and json.loads(items_file.read_text()) == []
    assert running("up").returncode == 0 and json.loads(items_file.read_text())
    running.proc.send_signal(signal.SIGTERM)  # the run ends
    assert running.proc.wait(timeout=20) == 0 and json.loads(items_file.read_text()) == []


def test_up_where_an_organization_policy_requires_os_login(running):
    """Issue #175: `vm up` was refused, "Constraint constraints/compute.requireOsLogin violated"."""
    running.gce.require_os_login = True
    up = running("up")
    assert up.returncode == 0, up.stderr
    assert list(running.gce.instances) == ["sandbox-vm-abc123"]


def test_no_room_in_the_quota_is_said_and_polled_until_there_is(running):
    running.gce.regional["N2_CPUS"] = [24, 24]  # another sandbox's VMs fill it
    up = running("up")
    assert up.returncode == 3 and b"N2_CPUS in europe-west4: 24 of 24 used, 4 needed" in up.stderr
    assert b"poll `vm quota`" in up.stderr and running.gce.instances == {}
    polled = running("quota")
    assert polled.returncode == 3 and json.loads(polled.stdout)["blocking"][0]["metric"] == "N2_CPUS"
    running.gce.regional["N2_CPUS"] = [20, 24]  # one of them was deleted
    assert running("quota").returncode == 0
    assert running("up").returncode == 0 and running.gce.instances


def test_the_run_ending_deletes_the_vm(running):
    assert running("up").returncode == 0
    running.proc.send_signal(signal.SIGTERM)
    assert running.proc.wait(timeout=20) == 0
    assert running.gce.instances == {}


@pytest.mark.parametrize("running", [("--vm-service-account", "reader@p.iam.gserviceaccount.com")], indirect=True)
def test_the_vms_service_account_is_attached(running):
    assert running("up").returncode == 0
    [inst] = running.gce.instances.values()
    assert inst["serviceAccounts"] == [{"email": "reader@p.iam.gserviceaccount.com",
                                        "scopes": ["https://www.googleapis.com/auth/cloud-platform"]}]


@pytest.mark.parametrize("running", [("--vm-service-account", "reader@p.iam.gserviceaccount.com")], indirect=True)
def test_a_refused_service_account_is_a_readable_error(running):
    running.gce.refuse_insert = (400, "badRequest", "The user does not have access to service account 'reader@p.iam.gserviceaccount.com'.")
    up = running("up")
    assert up.returncode == 1 and b"could not attach the service account reader@p.iam.gserviceaccount.com" in up.stderr


def test_up_tries_the_regions_zones_until_one_has_room(running):
    """Issue #177: one zone out of the machine type is not the region out of it."""
    running.gce.full_zones = {f"{fake.REGION}-a"}
    up = running("up")
    assert up.returncode == 0, up.stderr
    assert json.loads(running("status").stdout)["vm"]["zone"] == f"{fake.REGION}-b"
    assert running("down").returncode == 0 and running.gce.instances == {}
    running.gce.full_zones = {f"{fake.REGION}-a", f"{fake.REGION}-b", f"{fake.REGION}-c"}
    up = running("up")
    assert up.returncode == 4 and f"no zone in {fake.REGION} had room for n2-standard-4".encode() in up.stderr
    assert b"no zone of the region has room" in up.stderr and running.gce.instances == {}
