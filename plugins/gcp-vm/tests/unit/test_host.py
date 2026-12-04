"""plugins/gcp-vm/host.sh: the broker it starts, what it hands the sandbox, and what it refuses."""
import glob
import json
import os
import signal
import sys

import pytest
from interfaces.driver.host import auth as host_auth
from support.harness import REPO, load

fake = load("plugins/gcp-vm/tests/fake_gce.py")

SA = "vms@p.iam.gserviceaccount.com"


@pytest.fixture
def vm_sb(sb, short_tmp):
    """A run whose broker talks to a fake Compute Engine, with an offline google-auth and an ssh that logs in."""
    gce = fake.GceState()
    server = fake.Server(gce)
    sb.stub("ssh", "echo 0\n")
    sb.env.update(TMPDIR=str(short_tmp), GCP_VM_API=server.url,
                  PYTHONPATH=str(fake.google_stub(sb.tmp / "stub")),
                  PATH=f"{sb.bin}:{os.path.dirname(sys.executable)}:{os.environ['PATH']}")
    sb.gce = gce
    yield sb
    for pid_file in glob.glob(f"{short_tmp}/gcp-vm-*/*/broker.pid"):
        try:
            os.kill(int(open(pid_file).read()), signal.SIGKILL)
        except (OSError, ValueError):
            pass
    server.shutdown()


def settings(**extra):
    return {"GCP_VM_AUTH": "vms", "GCP_VM_SERVICE_ACCOUNT": SA, "GCP_VM_REGION": fake.REGION, **extra}


def run_dir(sb):
    return f"{sb.env['TMPDIR']}/gcp-vm-{os.getuid()}/abc123"


def stage_then(sb, snippet, **env):
    """The host stage, then snippet in its shell, before its exit hooks (run when the shell ends)."""
    return sb.staged(f"ENABLED_PLUGINS=gcp-vm\nplugins_host_stage\n{snippet}", **env).ok()


def test_starts_the_runs_broker_and_hands_over_its_socket_alone(vm_sb):
    run = stage_then(vm_sb, 'ls "$GCP_VM_DIR/sandbox"; stat -c %a "$GCP_VM_ROOT"', **settings())
    assert run.mounts == [f"{run_dir(vm_sb)}/sandbox:/run/gcp-vm:ro"]
    assert run.env == {"GCP_VM_MACHINE_TYPE": "n2-standard-4"}
    assert not any(SA in entry or "ed25519" in entry for entry in run.spec)
    assert run.out.split()[-2:] == ["vm.sock", "700"]
    assert "one n2-standard-4 VM on demand in p/europe-west4" in run.out


def test_the_broker_shows_the_vm_to_the_web_ui_in_the_file_web_sh_names(vm_sb, described):
    items = f"{vm_sb.home}/.local/state/claude-sandbox/gcp-vm/items.json"
    run = stage_then(vm_sb, "tr '\\0' ' ' </proc/$GCP_VM_PID/cmdline", **settings())
    assert f"--items-file {items}" in run.out
    assert described("gcp-vm", **settings())["live"] == [items]


def test_the_project_and_machine_type_come_from_the_settings(vm_sb):
    run = stage_then(vm_sb, 'sleep 0.5; cat "$GCP_VM_LOG"', **settings(GCP_VM_MACHINE_TYPE="n2-standard-8"))
    assert run.env == {"GCP_VM_MACHINE_TYPE": "n2-standard-8"}
    assert "n2-standard-8 in europe-west4, project p" in run.out


def test_the_vms_own_service_account_goes_to_the_broker(vm_sb):
    run = stage_then(vm_sb, "tr '\\0' ' ' </proc/$GCP_VM_PID/cmdline",
                     **settings(GCP_VM_VM_AUTH="reader", GCP_VM_SERVICE_ACCOUNT_VM="reader@p.iam.gserviceaccount.com"))
    assert "--vm-service-account reader@p.iam.gserviceaccount.com" in run.out
    assert run.env == {"GCP_VM_MACHINE_TYPE": "n2-standard-4"}  # the container is not told the account
    assert "--vm-service-account" not in stage_then(vm_sb, "tr '\\0' ' ' </proc/$GCP_VM_PID/cmdline", **settings()).out


@pytest.mark.parametrize("env,message", [
    ({"GCP_VM_VM_AUTH": "reader", "GCP_VM_SERVICE_ACCOUNT_VM": "reader@example.com"},
     "authentication 'reader' (.plugins[\"gcp-vm\"].vmAuth, the VM's) must be a gcp-service-account with a serviceAccount"),
    ({"GCP_VM_VM_AUTH": "reader"}, "authentication 'reader' (.plugins[\"gcp-vm\"].vmAuth, the VM's) must be"),
    ({"GCP_VM_SERVICE_ACCOUNT": "me@example.com"}, "must be a gcp-service-account with a serviceAccount"),
    ({"GCP_VM_REGION": "europe-west4-a"}, "is not a region"),
    ({"GCP_VM_REGION": ""}, "set .plugins[\"gcp-vm\"].region"),
    ({"GCP_VM_SERVICE_ACCOUNT": "x@developer.gserviceaccount.com"}, "cannot tell the project"),
    ({"GCP_VM_CREDENTIAL_FILE": "/nonexistent"}, "credentialFile of authentication 'vms' is not readable"),
])
def test_refuses_what_it_cannot_run_with(vm_sb, env, message):
    vm_sb.plugin("gcp-vm", **{**settings(), **env}).dies(message)


def test_a_broker_that_cannot_reach_compute_engine_fails_the_start_with_its_log(vm_sb):
    vm_sb.env["GCP_VM_API"] = "http://127.0.0.1:9/compute/v1"
    died = vm_sb.plugin("gcp-vm", **settings()).dies("the broker exited during startup")
    assert "Compute Engine is not reachable" in died.err and "Traceback" not in died.err


def test_the_exit_hook_stops_the_broker_and_removes_the_runs_keys(vm_sb):
    run = stage_then(vm_sb, 'gcp_vm_stop; kill -0 "$GCP_VM_PID" 2>/dev/null && echo still-running || echo stopped',
                     **settings())
    assert run.out.strip().endswith("stopped") and not os.path.exists(run_dir(vm_sb))


def test_where_the_vms_run_is_the_groups_and_what_vm_the_projects(vm_sb):
    """auth, vmAuth, region, project and network are set once for a project group; the switch and the
    VM's size per project. Each authentication's service account fills the stage's variable."""
    reader = "reader@p.iam.gserviceaccount.com"
    auth = vm_sb.tmp / "auth.json"
    auth.write_text(json.dumps({"vms": {"type": "gcp-service-account", "serviceAccount": SA},
                                "reader": {"type": "gcp-service-account", "serviceAccount": reader}}))
    auth.chmod(0o600)
    project = vm_sb.config({"plugins": {"gcp-vm": {"enabled": True, "auth": "vms", "vmAuth": "reader",
                                                   "region": fake.REGION, "machineType": "n2-standard-8"}}})
    group = json.loads((vm_sb.tmp / "groups" / "test.json").read_text())
    assert group["plugins"]["gcp-vm"] == {"auth": "vms", "vmAuth": "reader", "region": fake.REGION}
    assert json.loads(project.read_text())["plugins"]["gcp-vm"] == {"enabled": True, "machineType": "n2-standard-8"}
    # run.sh fills the authentication's fields in (the driver interface's auth.py), then sources the stage.
    env = {"SANDBOX_AUTH_FILE": str(auth), "GCP_VM_AUTH": "vms", "GCP_VM_VM_AUTH": "reader"}
    host_auth.apply_auth(env, [("gcp-vm", json.loads((REPO / "plugins/gcp-vm/plugin.json").read_text())["settings"])])
    assert env["GCP_VM_SERVICE_ACCOUNT"] == SA and env["GCP_VM_SERVICE_ACCOUNT_VM"] == reader
    run = stage_then(vm_sb, 'echo "region=$GCP_VM_REGION"; tr \'\\0\' \' \' </proc/$GCP_VM_PID/cmdline', **env)
    assert f"region={fake.REGION}" in run.out and f"--vm-service-account {reader}" in run.out and run.env == {"GCP_VM_MACHINE_TYPE": "n2-standard-8"}
