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
import types

import pytest
from support.harness import REPO, load

from acceptance import services

fake = load("plugins/gcp-vm/tests/fake_gce.py")
BROKER = REPO / "plugins/gcp-vm/host/broker.py"
VM = REPO / "plugins/gcp-vm/bin/vm"
RUN = "abc123-00000000"  # the run's id on the services


@pytest.fixture
def running(tmp_path, short_tmp, request):
    """A broker for run abc123, its socket, the fake project's state, and `vm`; with indirect
    parametrization, the broker's extra arguments, or "services": the run open on the plugin data service and the credentials service
    in a HOME of its own (`vm.home`), the broker their plugin of the run (--token-fd); "owned": that,
    the run's process one of its own (`vm.owner`)."""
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
    extra, fds, daemons, owner = [], (), [], None
    param = getattr(request, "param", None)
    if param in ("services", "owned"):  # the run open on the services, the broker their plugin of it
        home = short_tmp / "home"
        home.mkdir()
        env["HOME"] = str(home)
        daemons = [services.data_daemon(home, env), services.Daemon(home, env).start()]
        # "owned": the run's process one of its own (not this one), for a test to kill.
        owner = subprocess.Popen(["sleep", "600"]) if param == "owned" else None
        pid = owner.pid if owner else os.getpid()
        for name in ("plugin-data", "credentials"):
            assert "ok" in services.ask(home, "open_run", {"run": RUN, "pid": pid, "env": {"HOME": str(home)}}, name=name)
        r, w = os.pipe()
        os.write(w, services.token(home, f"plugin:gcp-vm@{RUN}").encode())
        os.close(w)
        extra, fds = ["--token-fd", str(r)], (r,)
    elif param:  # the broker's extra arguments
        extra = list(param)
    proc = subprocess.Popen([sys.executable, str(BROKER), "--state-dir", str(state), "--run-id", "abc123",
                             "--project", fake.PROJECT, "--region", fake.REGION, "--service-account", "vms@p.iam.gserviceaccount.com",
                             "--owner-pid", str(owner.pid if owner else os.getpid()), *extra],
                            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, pass_fds=fds)
    for fd in fds:
        os.close(fd)
    sock = state / "sandbox" / "vm.sock"
    for _ in range(100):
        if sock.exists() or proc.poll() is not None:
            break
        time.sleep(0.05)
    assert sock.exists(), proc.stderr.read() if proc.poll() is not None else "no socket"

    def vm(*args, stdin=b""):
        return subprocess.run([sys.executable, str(VM), *args], input=stdin, capture_output=True, timeout=30,
                              env={**os.environ, "GCP_VM_SOCKET": str(sock)})
    vm.gce, vm.proc, vm.home, vm.owner = gce, proc, env["HOME"], owner
    yield vm
    proc.kill()
    proc.wait()
    if owner is not None:
        owner.kill()
        owner.wait()
    for d in daemons:
        if d is not None:
            d.stop()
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


def items(running) -> list:
    """The run's entry `items` of gcp-vm in the plugin data service (DATA-09): the items it lists."""
    return json.loads(services.run_entries(running.home, "gcp-vm").get((RUN, "items"), "[]"))


def shown(running) -> list:
    """The chips gcp-vm's source `vms` shows, as its polling job (plugin:gcp-vm) runs it."""
    from services.plugin_data.host.client import PluginData
    plugin = load("plugins/gcp-vm/plugin.py")
    view = types.SimpleNamespace(data=PluginData(services.token(running.home, "plugin:gcp-vm"), {"HOME": str(running.home)}))
    return plugin.vms(view)["live"]


@pytest.mark.parametrize("running", ["owned"], indirect=True)
def test_the_chip_goes_once_the_broker_deleted_the_vm_of_a_run_whose_process_was_killed(running):
    """VM-72, VM-81: the run's process killed (no exit hook): the plugin data service closes the run
    within 2 s, the broker finds the process gone within 10 s, deletes the VM and exits, its removal of
    the chip refused (the run is closed); the source shows no chip all the same."""
    assert running("up").returncode == 0
    assert [c["run_id"] for c in shown(running)] == ["abc123"]
    running.owner.kill()
    running.owner.wait()
    assert running.proc.wait(timeout=30) == 0 and running.gce.instances == {}
    assert shown(running) == []


@pytest.mark.parametrize("running", ["services"], indirect=True)
def test_the_vm_is_on_the_web_uis_session_while_it_exists(running):
    """DATA-09: the broker keeps its chip as the run's entry items, as the plugin of the run its token names."""
    assert running("up").returncode == 0
    [item] = items(running)
    assert (item["run_id"], item["ref"], item["icon"]) == ("abc123", "VM", "vm")
    assert running("down").returncode == 0 and items(running) == []
    assert running("up").returncode == 0 and items(running)
    running.proc.send_signal(signal.SIGTERM)  # the run ends
    assert running.proc.wait(timeout=20) == 0 and items(running) == []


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
