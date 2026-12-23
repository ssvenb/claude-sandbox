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
    for pid in brokers():
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    server.shutdown()


def settings(**extra):
    return {"GCP_VM_AUTH": "vms", "GCP_VM_SERVICE_ACCOUNT": SA, "GCP_VM_REGION": fake.REGION, **extra}


def brokers(run_id="abc123") -> list[int]:
    """The run's brokers that run, by their command line (host/broker.py … --run-id <run_id>), oldest first."""
    found = []
    for pid in sorted(filter(str.isdigit, os.listdir("/proc")), key=int):
        try:
            args = open(f"/proc/{pid}/cmdline", "rb").read().split(b"\0")
        except OSError:
            continue
        if any(a.endswith(b"broker.py") for a in args) and args[args.index(b"--run-id") + 1:][:1] == [run_id.encode()] \
                if b"--run-id" in args else False:
            if not gone(int(pid)):
                found.append(int(pid))
    return found


def entries(sb, run_id="abc123") -> dict:
    """gcp-vm's entries of the run in the plugin data service (DATA-05): {key: data}."""
    from acceptance.services import run_entries
    try:
        found = run_entries(sb.home, "gcp-vm")
    except OSError:
        return {}
    return {key: data for (run, key), data in found.items() if run.startswith(f"{run_id}-")}


def broker_pid(sb) -> int:
    """The run's broker, as its entry broker.json names it (VM-58)."""
    for _ in range(50):
        named = entries(sb).get("broker.json")
        if named:
            return int(json.loads(named)["pid"])
        time.sleep(0.1)
    raise AssertionError(f"no entry broker.json: {sorted(entries(sb))}")


def passed(stage) -> dict:
    """What a host stage (the hosted fixture's) hands the container's environment."""
    return dict(e[len("env:"):].split("=", 1) for e in stage.spec.entries if e.startswith("env:"))


def broker_argv(sb) -> str:
    """The run's broker's command line, as /proc has it."""
    return open(f"/proc/{broker_pid(sb)}/cmdline").read().replace("\0", " ")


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
    [sock] = [m.rsplit(":", 1)[1] for m in mounts if m.startswith("mount:ro:/run/gcp-vm:")]
    assert len(mounts) == 2, mounts
    # SEC-82, SBX-06: its socket is the sandbox service's, in its directory; the broker serves on it.
    assert sock.startswith(f"{vm_sb.home}/.local/state/claude-sandbox/sessions/") and "--socket-fd " in broker_argv(vm_sb)
    # VM-73, SVC-32: the agent's key goes to the credentials service, with the plugin's token on a
    # descriptor the broker inherits, never on its command line.
    assert "--token-fd " in broker_argv(vm_sb) and "plugin:gcp-vm@" not in broker_argv(vm_sb)
    assert "--credentials-dir" not in broker_argv(vm_sb)
    assert os.listdir(creds) == []
    assert passed(s) == {"GCP_VM_MACHINE_TYPE": "n2-standard-4"}
    assert not any(SA in entry or "ed25519" in entry for entry in s.spec.entries)
    assert os.listdir(sock) == ["vm.sock"] and "--state-dir" not in broker_argv(vm_sb)
    assert not glob.glob(f"{vm_sb.env['TMPDIR']}/gcp-vm-*")  # DATA-10: nothing of its own on the host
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
        log = entries(vm_sb).get("broker.log") or ""  # VM-106: the run's entry broker.log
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


def test_the_runs_keys_are_its_entries_of_the_plugin_data_service(vm_sb, hosted):
    """SEC-73, DATA-10: the broker's key and the agent's are the run's entries, no file of gcp-vm's own."""
    hosted("gcp-vm", **settings())
    found = entries(vm_sb)
    assert "PRIVATE KEY" in found["broker_ed25519"] and "PRIVATE KEY" in found["agent_ed25519"]
    assert not glob.glob(f"{vm_sb.env['TMPDIR']}/gcp-vm-*")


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
    assert entries(vm_sb) == {}  # its exit hook ran all the same (SEC-73)


def test_a_broker_that_exits_after_it_serves_is_logged_and_its_user_warned(vm_sb, hosted, capfd):
    """LOG-25: its exit status and last lines of standard error on one info line of broker.log;
    LOG-05: the run's user warned. Its stop by the exit hook is neither."""
    s = hosted("gcp-vm", **settings())
    pid = broker_pid(vm_sb)
    capfd.readouterr()
    os.kill(pid, signal.SIGKILL)
    for _ in range(100):
        if "the broker failed (exit -9)" in (entries(vm_sb).get("broker.log") or ""):
            break
        time.sleep(0.1)
    log = entries(vm_sb).get("broker.log") or ""
    assert [line for line in log.splitlines() if " INFO gcp-vm: run abc123: the broker failed (exit -9)" in line], log
    assert "⚠️  gcp-vm: the broker exited (status -9)" in capfd.readouterr().err
    s.finish()


def test_the_exit_hook_stops_the_broker_and_removes_the_runs_keys(vm_sb, hosted, capfd):
    s = hosted("gcp-vm", **settings())
    pid = broker_pid(vm_sb)
    assert "agent_ed25519" in entries(vm_sb)
    s.finish()
    assert gone(pid) and entries(vm_sb) == {}  # SEC-73: the run's entries, keys and log and all
    assert "the broker exited" not in capfd.readouterr().err  # stopped, not exited on its own (LOG-25)


def test_a_broker_the_run_left_running_is_stopped_before_its_new_one_starts(vm_sb, hosted):
    """A run resumed after its run.sh was killed: the broker of before ends, and its VM with it."""
    hosted("gcp-vm", **settings())
    before = broker_pid(vm_sb)
    hosted("gcp-vm", **settings())
    for _ in range(50):
        if gone(before):
            break
        time.sleep(0.1)
    assert gone(before) and broker_pid(vm_sb) != before  # VM-58: as the run's entry broker.json named it


# A run's host stage over gcp-vm, in a process of its own (the run's), which then waits: what the
# run's process is to the broker. It says when its host stage is done ("staged").
RUN = """
import os, sys, time
sys.path.insert(0, sys.argv[1])
sys.path.insert(0, sys.argv[3])
from interfaces.driver.host import config, runs, views
from interfaces.plugin.host import api, plugins
from interfaces.driver.host.stage import Stage
from support.stages import on_the_service
env = dict(os.environ)
project = config.load_project(env)
config.apply_settings(env, project)
root = plugins.plugin_root()  # the checkout's (SEC-28)
enabled = [p for p in plugins.discover(root) if p.name == "gcp-vm"]
stage_env = runs.environ(env, config=project.config or {"plugins": {}}, agent_dir=sys.argv[2], enabled=["gcp-vm"], resume="0")
loaded = {p.name: api.load(p, root) for p in enabled}
stage = Stage(stage_env)
on_the_service(stage, None, loaded)  # the run opened on the services as a hook needs them, as runs.py has it
api.plugins_host_stage(stage.spec, enabled, loaded, root, stage.env)
stage.after_host_stages()
print("staged", flush=True)
time.sleep(600)
"""


def test_the_broker_ends_with_the_runs_process(vm_sb):
    """Its --owner-pid is the run's process, whose death (a SIGKILL: no exit hook runs, stage.py)
    the broker watches: it goes, its VM with it, once the run's process is gone, and not before."""
    script, agent = vm_sb.tmp / "run.py", vm_sb.tmp / "agent"
    script.write_text(RUN)
    agent.mkdir()
    run = subprocess.Popen([sys.executable, str(script), str(REPO / "src"), str(agent), str(REPO / "tests")],
                           stdout=subprocess.PIPE, text=True, env=vm_sb._env(settings()))
    try:
        next(line for line in run.stdout if line.startswith("staged"))
        assert f"--owner-pid {run.pid} " in broker_argv(vm_sb) + " "
        broker = broker_pid(vm_sb)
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
