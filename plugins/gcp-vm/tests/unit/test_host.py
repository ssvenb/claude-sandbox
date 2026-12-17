"""plugins/gcp-vm/plugin.py: the broker it starts, what it hands the sandbox, what it refuses, and the
VMs it shows the web UI."""
import glob
import json
import os
import signal
import subprocess
import sys
import time

import pytest
from common.host import Die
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
                  SANDBOX_SETTINGS_DIR=str(sb.tmp),  # auth.json, and where sb.config writes the sandbox's files (SET-31)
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


def passed(stage) -> dict:
    """What a host stage (the hosted fixture's) hands the container's environment."""
    return dict(e[len("env:"):].split("=", 1) for e in stage.spec.entries if e.startswith("env:"))


def broker_argv(sb) -> str:
    """The run's broker's command line, as /proc has it."""
    pid = int(open(f"{run_dir(sb)}/broker.pid").read())
    return open(f"/proc/{pid}/cmdline").read().replace("\0", " ")


def gone(pid: int) -> bool:
    """Whether the process has ended (a zombie not reaped yet has)."""
    try:
        return open(f"/proc/{pid}/stat").read().rsplit(") ", 1)[1][0] == "Z"
    except OSError:
        return True


def test_starts_the_runs_broker_and_hands_over_its_socket_alone(vm_sb, hosted, capfd):
    s = hosted("gcp-vm", **settings())
    assert f"--owner-pid {os.getpid()} " in broker_argv(vm_sb) + " "  # the run's process: here, the hosted stage's
    mounts = [e for e in s.spec.entries if e.startswith("mount:")]
    [creds] = [m.rsplit(":", 1)[1] for m in mounts if m.startswith("mount:ro:/run/credentials:")]
    assert sorted(mounts) == sorted([f"mount:ro:/run/gcp-vm:{run_dir(vm_sb)}/sandbox", f"mount:ro:/run/credentials:{creds}"])
    # VM-73, SVC-32: the agent's key goes to the credentials service, with the plugin's token on a
    # descriptor the broker inherits, never on its command line.
    assert "--token-fd " in broker_argv(vm_sb) and "plugin:gcp-vm@" not in broker_argv(vm_sb)
    assert "--credentials-dir" not in broker_argv(vm_sb)
    assert os.listdir(creds) == []
    assert passed(s) == {"GCP_VM_MACHINE_TYPE": "n2-standard-4"}
    assert not any(SA in entry or "ed25519" in entry for entry in s.spec.entries)
    assert os.listdir(f"{run_dir(vm_sb)}/sandbox") == ["vm.sock"]
    assert oct(os.stat(os.path.dirname(run_dir(vm_sb))).st_mode)[-3:] == "700"
    assert "one n2-standard-4 VM on demand in p/europe-west4" in capfd.readouterr().out


def test_the_broker_shows_the_vm_to_the_web_ui_in_the_entry_its_source_reads(vm_sb, hosted, viewed):
    """The runs' VMs, as `live` items of a source every 2 s: each run's entry `items` in the plugin data
    service (DATA-09), which the broker keeps as the plugin of the run (its token, no file of its own)."""
    from acceptance.services import ask, data_daemon
    hosted("gcp-vm", **settings())
    assert "--items-file" not in broker_argv(vm_sb) and "--token-fd" in broker_argv(vm_sb)
    vm_sb.config({"plugins": {"gcp-vm": {"enabled": True}}})
    daemon = data_daemon(vm_sb.home, vm_sb._env({}))
    try:
        assert viewed(**settings())["live"] == []  # no VM yet
        vm = {"run_id": "abc123", "ref": "vm", "icon": "vm", "title": "n2-standard-4 in europe-west4-a", "url": ""}
        run = "0a1b2c-00000000"
        assert "ok" in ask(vm_sb.home, "open_run", {"run": run, "pid": os.getpid(), "env": {"HOME": str(vm_sb.home)}})
        assert "ok" in ask(vm_sb.home, "put", {"scope": "run", "key": "items", "data": json.dumps([vm, "not an item"])},
                           f"plugin:gcp-vm@{run}")
        said = viewed(**settings())
        assert said["live"] == [vm]
        assert {"plugin": "gcp-vm", "name": "vms", "seconds": 2, "timeout": 30} in said["catalog"]["sources"]
    finally:
        if daemon is not None:
            daemon.stop()


def test_the_project_and_machine_type_come_from_the_settings(vm_sb, hosted):
    s = hosted("gcp-vm", **settings(GCP_VM_MACHINE_TYPE="n2-standard-8"))
    assert passed(s) == {"GCP_VM_MACHINE_TYPE": "n2-standard-8"}
    for _ in range(50):
        log = open(f"{run_dir(vm_sb)}/broker.log").read()
        if "n2-standard-8 in europe-west4, project p" in log:
            break
        time.sleep(0.1)
    assert "n2-standard-8 in europe-west4, project p" in log


def test_the_vms_own_service_account_goes_to_the_broker(vm_sb, hosted):
    s = hosted("gcp-vm", **settings(GCP_VM_VM_AUTH="reader", GCP_VM_SERVICE_ACCOUNT_VM="reader@p.iam.gserviceaccount.com"))
    assert "--vm-service-account reader@p.iam.gserviceaccount.com" in broker_argv(vm_sb)
    assert passed(s) == {"GCP_VM_MACHINE_TYPE": "n2-standard-4"}  # the container is not told the account
    s.finish()
    hosted("gcp-vm", **settings())
    assert "--vm-service-account" not in broker_argv(vm_sb)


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
def test_refuses_what_it_cannot_run_with(vm_sb, hosted, capfd, env, message):
    with pytest.raises(Die):
        hosted("gcp-vm", **{**settings(), **env})
    err = capfd.readouterr().err
    assert "Plugin 'gcp-vm': " in err and message in err


def test_refuses_a_directory_for_the_runs_that_is_not_its_own(vm_sb, hosted, capfd, tmp_path):
    """The runs' keys go in a directory no one else can enter: a link planted in its place is refused."""
    (tmp_path / "elsewhere").mkdir()
    os.symlink(tmp_path / "elsewhere", os.path.dirname(run_dir(vm_sb)))
    with pytest.raises(Die):
        hosted("gcp-vm", **settings())
    assert "is not yours; remove it and run again" in capfd.readouterr().err
    assert os.listdir(tmp_path / "elsewhere") == []


def test_needs_ssh_on_this_machine(vm_sb, hosted, capfd, tmp_path):
    bare = tmp_path / "no-ssh"  # every command of the stage's PATH but ssh
    bare.mkdir()
    for d in vm_sb.env["PATH"].split(os.pathsep):  # the first of a name on PATH, as a lookup finds it
        for tool in os.scandir(d) if os.path.isdir(d) else []:
            if tool.name != "ssh" and not os.path.lexists(bare / tool.name):
                os.symlink(tool.path, bare / tool.name)
    with pytest.raises(Die):
        hosted("gcp-vm", **settings(PATH=f"{os.path.dirname(sys.executable)}:{bare}"))
    assert "the broker needs ssh (openssh-client) on this machine" in capfd.readouterr().err


def test_a_broker_that_cannot_reach_compute_engine_fails_the_start_with_its_log(vm_sb, hosted, capfd):
    vm_sb.env["GCP_VM_API"] = "http://127.0.0.1:9/compute/v1"
    with pytest.raises(Die):
        hosted("gcp-vm", **settings())
    err = capfd.readouterr().err
    assert "the broker exited during startup" in err
    assert "Compute Engine is not reachable" in err and "Traceback" not in err
    assert not os.path.exists(run_dir(vm_sb))  # its exit hook ran all the same


def test_the_exit_hook_stops_the_broker_and_removes_the_runs_keys(vm_sb, hosted):
    s = hosted("gcp-vm", **settings())
    pid = int(open(f"{run_dir(vm_sb)}/broker.pid").read())
    s.finish()
    assert gone(pid) and not os.path.exists(run_dir(vm_sb))


def test_a_broker_the_run_left_running_is_stopped_before_its_new_one_starts(vm_sb, hosted):
    """A run resumed after its run.sh was killed: the broker of before ends, and its VM with it."""
    hosted("gcp-vm", **settings())
    before = int(open(f"{run_dir(vm_sb)}/broker.pid").read())
    hosted("gcp-vm", **settings())
    for _ in range(50):
        if gone(before):
            break
        time.sleep(0.1)
    assert gone(before) and int(open(f"{run_dir(vm_sb)}/broker.pid").read()) != before


# A run's host stage over gcp-vm, in a process of its own (the run's), which then waits: what the
# run's process is to the broker. It says when its host stage is done ("staged").
RUN = """
import os, sys, time
sys.path.insert(0, sys.argv[1])
from interfaces.driver.host import config, runs, views
from interfaces.driver.host.credentials import RunCredentials
from interfaces.plugin.host import api, plugins
from services.sandbox.host.stage import Stage
env = dict(os.environ)
project = config.load_project(env)
config.apply_settings(env, project)
root = plugins.plugin_root()  # the checkout's (SEC-28)
enabled = [p for p in plugins.discover(root) if p.name == "gcp-vm"]
stage_env = runs.environ(env, config=project.config or {"plugins": {}}, agent_dir=sys.argv[2], enabled=["gcp-vm"], resume="0")
loaded = {p.name: api.load(p, root) for p in enabled}
stage = Stage(stage_env)
RunCredentials(stage, None, loaded, views.JOB).open()
api.plugins_host_stage(stage.spec, enabled, loaded, root, stage.env)
stage.after_host_stages()
print("staged", flush=True)
time.sleep(600)
"""


def test_the_broker_ends_with_the_runs_process(vm_sb):
    """Its --owner-pid is the run's process, whose death (a SIGKILL: no exit hook runs, stage.py)
    the broker watches: it goes, its VM with it, once the run's process is gone, and not before."""
    from support.stages import ensure_daemon
    script, agent = vm_sb.tmp / "run.py", vm_sb.tmp / "agent"
    script.write_text(RUN)
    agent.mkdir()
    daemon = ensure_daemon(vm_sb._env({}))  # the credentials service the run opens on
    run = subprocess.Popen([sys.executable, str(script), str(REPO / "src"), str(agent)], stdout=subprocess.PIPE, text=True,
                           env=vm_sb._env(settings()))
    try:
        next(line for line in run.stdout if line.startswith("staged"))
        assert f"--owner-pid {run.pid} " in broker_argv(vm_sb) + " "
        broker = int(open(f"{run_dir(vm_sb)}/broker.pid").read())
        time.sleep(12)  # past the broker's beat (its TICK, 10 s)
        assert not gone(broker)
        run.kill()
        run.wait()
        for _ in range(250):
            if gone(broker):
                break
            time.sleep(0.1)
        assert gone(broker)
    finally:
        run.kill()
        run.wait()
        if daemon is not None:
            daemon.stop()


def test_where_the_vms_run_is_the_groups_and_what_vm_the_projects(vm_sb, hosted):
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
    env = {"SANDBOX_SETTINGS_DIR": str(vm_sb.tmp), "GCP_VM_AUTH": "vms", "GCP_VM_VM_AUTH": "reader"}
    host_auth.apply_auth(env, [("gcp-vm", json.loads((REPO / "plugins/gcp-vm/plugin.json").read_text())["settings"])])
    assert env["GCP_VM_SERVICE_ACCOUNT"] == SA and env["GCP_VM_SERVICE_ACCOUNT_VM"] == reader
    s = hosted("gcp-vm", **env)
    assert f"--region {fake.REGION}" in broker_argv(vm_sb) and f"--vm-service-account {reader}" in broker_argv(vm_sb)
    assert passed(s) == {"GCP_VM_MACHINE_TYPE": "n2-standard-8"}


def test_the_source_shows_no_chip_of_a_run_whose_broker_no_longer_runs():
    """VM-72: a run's entry items shown while the process its entry broker.json names runs (or where
    there is none); not once that process is gone (its run's process killed, the broker's removal of the
    chip refused) or the entry is not one."""
    from types import SimpleNamespace
    plugin = load("plugins/gcp-vm/plugin.py")
    dead = subprocess.Popen(["true"])
    dead.wait()
    chip = lambda run: json.dumps([{"run_id": run}])  # noqa: E731
    entries = {
        "a-1": {"items": chip("a"), "broker.json": json.dumps({"pid": os.getpid(), "start": plugin.started(os.getpid())})},
        "b-1": {"items": chip("b"), "broker.json": json.dumps({"pid": dead.pid, "start": "1"})},
        "c-1": {"items": chip("c")},
        "d-1": {"items": chip("d"), "broker.json": json.dumps({"pid": os.getpid(), "start": "0"})},  # its pid taken again
        "e-1": {"items": chip("e"), "broker.json": "[]"},
    }
    data = SimpleNamespace(list=lambda scope: {r: sorted(e) for r, e in entries.items()},
                           get=lambda scope, key, run=None: entries[run].get(key))
    assert plugin.vms(SimpleNamespace(data=data)) == {"live": [{"run_id": "a"}, {"run_id": "c"}]}
