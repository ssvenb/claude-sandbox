"""plugins/gcp-vm running: bin/gcp in the sandbox, host/broker.py beside it, a fake Compute Engine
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
from acceptance.plugin_containers import names_env

fake = load("plugins/gcp-vm/tests/fake_gce.py")
BROKER = REPO / "plugins/gcp-vm/host/broker.py"
VM = REPO / "plugins/gcp-vm/bin/gcp"
RUN = "abc123-00000000"  # the run's id on the services


@pytest.fixture
def running(tmp_path, short_tmp, request):
    """A broker for run abc123, the fake project's state, and `vm`: the run open on the
    plugin data service and the credentials service in a HOME of its own (`vm.home`), the broker their
    plugin of the run, which keeps its keys, known hosts and log there (SEC-73, DATA-10); its token and the secret it takes a request by handed as its container's
    are (SBX-38, SBX-39), and an address of its own. With
    indirect parametrization, the broker's extra arguments. `vm.killed()`: the run's process and its job
    killed: nothing holds the run open on the services (VM-81)."""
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
    home = short_tmp / "home"
    home.mkdir()
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "GCP_VM_API": server.url, "HOME": str(home), "SANDBOX_HOST_NAME": "a-host",
           "GCP_VM_SSH_PORT": str(sshd.getsockname()[1]), "PYTHONPATH": str(fake.google_stub(tmp_path / "stub"))}
    daemons = [services.data_daemon(home, env), services.Daemon(home, env).start()]
    for name in ("plugin-data", "credentials"):
        assert "ok" in services.open_run(home, RUN, {"HOME": str(home)}, name=name)
    address = f"127.{os.getpid() % 250 + 1}.{os.urandom(1)[0]}.{os.urandom(1)[0] % 250 + 1}"
    for folder, held in (("broker", {"token": services.token(home, f"plugin:gcp-vm@{RUN}"), "secret": "5" * 64}), ("agent", {"plugin-gcp-vm": "5" * 64})):
        (short_tmp / folder).mkdir()
        for name, value in held.items():
            (short_tmp / folder / name).write_text(value)
            (short_tmp / folder / name).chmod(0o600)
    extra = list(getattr(request, "param", ()))
    proc = subprocess.Popen([sys.executable, str(BROKER), "--port", "7022",
                             "--run-id", "abc123", "--project", fake.PROJECT, "--region", fake.REGION,
                             "--service-account", "vms@p.iam.gserviceaccount.com", *extra],
                            env={**names_env(env), "FAKE_CONTAINER_ADDRESS": address, "SANDBOX_HANDED": str(short_tmp / "broker")},
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    for _ in range(100):
        if "serving" in services.run_entries(home, "gcp-vm").get((RUN, "broker.log"), "") or proc.poll() is not None:
            break
        time.sleep(0.05)
    assert proc.poll() is None, proc.stderr.read()

    def vm(*args, stdin=b""):
        return subprocess.run([sys.executable, str(VM), *args], input=stdin, capture_output=True, timeout=30,
                              env=names_env({**os.environ, "SANDBOX_HANDED": str(short_tmp / "agent")}, gcp_vm=address))

    def killed():
        for name in ("plugin-data", "credentials"):
            services.let_go(home, RUN, name)
    vm.gce, vm.proc, vm.home, vm.killed = gce, proc, env["HOME"], killed
    yield vm
    proc.kill()
    proc.wait()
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
    from interfaces.service.host.plugin_data import PluginData
    plugin = load("plugins/gcp-vm/plugin.py")
    view = types.SimpleNamespace(data=PluginData(services.token(running.home, "plugin:gcp-vm"), {**os.environ, "HOME": str(running.home)}))
    return plugin.vms(view)["live"]


def test_the_chip_goes_once_the_broker_deleted_the_vm_of_a_run_whose_process_was_killed(running):
    """VM-72, VM-81: the run's process and its job killed (no exit hook), and nobody tells the broker: once the plugin data service has closed the run, which
    nothing holds any more, the broker deletes the VM and exits, and the source shows no chip, whatever was left of it."""
    assert running("up").returncode == 0
    assert [c["run_id"] for c in shown(running)] == ["abc123"]
    running.killed()
    assert running.proc.wait(timeout=30) == 0 and running.gce.instances == {}
    assert services.until(lambda: shown(running) == [], 15)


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
    """Issue #175: `gcp up` was refused, "Constraint constraints/compute.requireOsLogin violated"."""
    running.gce.require_os_login = True
    up = running("up")
    assert up.returncode == 0, up.stderr
    assert list(running.gce.instances) == ["sandbox-vm-abc123"]


def test_no_room_in_the_quota_is_said_and_polled_until_there_is(running):
    running.gce.regional["N2_CPUS"] = [24, 24]  # another sandbox's VMs fill it
    up = running("up")
    assert up.returncode == 3 and b"N2_CPUS in europe-west4: 24 of 24 used, 4 needed" in up.stderr
    assert b"poll `gcp quota`" in up.stderr and running.gce.instances == {}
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
