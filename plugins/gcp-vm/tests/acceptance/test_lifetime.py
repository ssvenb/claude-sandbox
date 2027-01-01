"""gcp-vm's VM lifetime (REQUIREMENTS.md › Plugins › gcp-vm › VM lifetime, › Zones' VM-71, › Web UI):
when the broker deletes the VM, the VM it keeps for a resumed run, the VMs it sweeps, and the chip
the web UI shows while the broker has the VM.

The broker's clock is moved forward (gcp.later) as a host finds it after that long; its idle
watch beats every 10 s of real time, so each wait here is up to a beat or two."""
import hashlib
import os
import socket
import subprocess
import sys
import time

import pytest
from acceptance.services import DATA, SANDBOX, StandIn, ask, until
from support.harness import REPO, load

fake = load("plugins/gcp-vm/tests/fake_gce.py")
NAME = "sandbox-vm-abc123"
BEAT = 25  # seconds: past the idle watch's beat (10 s) and a login


def up(gcp, run_id="abc123"):
    done = gcp.vm("up", run_id=run_id)
    assert done.returncode == 0, done.stderr
    return done


# --- VM-79, VM-80: idle -----------------------------------------------------------------------

def test_VM_79_five_minutes_with_nothing_connected_and_nothing_running_delete_the_vm(gcp):
    """VM-79: not before 5 minutes; after them, deleted."""
    gcp.start()
    up(gcp)
    gcp.probe(0)
    gcp.later(240)
    time.sleep(12)
    assert list(gcp.gce.instances) == [NAME], "deleted before 5 minutes went by"
    gcp.later(61)
    assert gcp.until(lambda: gcp.gce.instances == {}, BEAT), "not deleted after 5 idle minutes"
    assert gcp.status() == {"vm": None}


def test_VM_80_a_process_of_the_agents_left_in_the_vm_keeps_it(gcp):
    """VM-80: the broker's login counts the agent's processes (a nohup job, tmux): while there are
    some, the VM stays; once there are none, 5 minutes later it goes."""
    gcp.start()
    up(gcp)
    gcp.probe(2)
    gcp.later(301)
    assert gcp.until(lambda: any("cgroup" in login["command"] and not login.get("refused") for login in gcp.logins()), BEAT), \
        "no login of the broker's counted the agent's processes"
    time.sleep(12)  # what that login found acted on, and another beat
    assert list(gcp.gce.instances) == [NAME], "deleted with the agent's processes running in it"
    gcp.probe(0)
    gcp.later(61)
    time.sleep(12)  # a login that finds none
    gcp.later(301)
    assert gcp.until(lambda: gcp.gce.instances == {}, BEAT), "kept with nothing left in it"


def test_VM_80_an_open_ssh_vm_connection_keeps_the_vm(gcp):
    """VM-79, VM-80: an `ssh gcp` connection open keeps the VM, however long; closed, 5 minutes on it goes."""
    gcp.start()
    up(gcp)
    gcp.probe(0)

    def connections(n: int) -> bool:
        vm = gcp.status()["vm"]
        return bool(vm) and any("connection" in k.lower() and v == n for k, v in vm.items())
    proxy = subprocess.Popen([sys.executable, str(REPO / "plugins/gcp-vm/bin/gcp"), "proxy"], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, env=gcp.vm_env())
    try:
        assert gcp.until(lambda: connections(1), 10)
        gcp.later(400)
        time.sleep(12)
        assert list(gcp.gce.instances) == [NAME], "deleted with `ssh gcp` open"
    finally:
        proxy.stdin.close()
        proxy.wait(10)
    # The broker counts it closed after `ssh gcp` has ended: the 5 minutes run from then
    assert gcp.until(lambda: connections(0), 10), "the closed connection still counts as open"
    gcp.later(301)
    assert gcp.until(lambda: gcp.gce.instances == {}, BEAT)


def test_VM_80_a_login_that_fails_counts_no_process(gcp):
    """VM-80: the broker cannot log in (the VM still running): that counts none, and the VM goes."""
    gcp.start()
    up(gcp)
    gcp.probe(3)
    gcp.ssh_down()
    gcp.later(301)
    assert gcp.until(lambda: gcp.gce.instances == {}, BEAT)


# --- VM-126: a VM Google deleted or stopped -----------------------------------------------------

@pytest.mark.parametrize("what", ["STOPPING", "deleted"])
def test_VM_126_a_vm_google_stopped_or_deleted_is_no_longer_the_runs(gcp, what):
    """VM-126: a login fails and Compute Engine has the VM stopping (deleted, where it still exists)
    or gone: the broker no longer has it, and the next `gcp up` creates a new one."""
    gcp.start()
    up(gcp)
    gcp.ssh_down()
    if what == "deleted":
        gcp.gce.instances.clear()
    else:
        gcp.gce.instances[NAME]["status"] = "STOPPING"
    gcp.later(61)
    assert gcp.until(lambda: gcp.status() == {"vm": None}, BEAT), "the broker still has the VM"
    # Its deletion is sent after the broker no longer has it: waited for too (only a deletion takes it out of the project)
    assert gcp.until(lambda: gcp.gce.instances == {}, BEAT), "the stopping VM was not deleted"
    gcp.ssh_down(False)
    up(gcp)
    assert len(gcp.gce.inserts()) == 2 and list(gcp.gce.instances) == [NAME]


# --- VM-81: the run's end -----------------------------------------------------------------------

def test_VM_81_a_broker_told_to_end_sends_the_delete_and_does_not_wait_for_it(gcp):
    """VM-81, SBX-14: the run's session ends: the broker is told so (SIGTERM), sends the VM's deletion and exits, with status 0, though Compute Engine never finishes it."""
    gcp.start()
    up(gcp)
    broker = gcp.broker()
    gcp.gce.hold_deletes = True
    gcp.close(gcp.stages["abc123"], SANDBOX[1])
    assert gcp.until(lambda: not broker.runs(), 60), "VM-81: the broker waits for Compute Engine, or was not told"
    assert broker.exit() == 0, f"VM-81: the broker ended with {broker.exit()}: it was killed, or failed: {broker.log()[-1500:]}"
    assert gcp.gce.held == [NAME], "VM-81: no deletion was sent"


def test_VM_81_the_broker_finds_by_itself_that_its_run_is_open_no_more(gcp, credentials_service):
    """VM-81: the sandbox service is gone, so nobody tells the broker anything, and the run is closed on the other services: it finds that by itself, sends the deletion and exits. (Within 10 s, says the requirement; waited for longer here, for a busy machine's sake.)"""
    stage = gcp.start()
    up(gcp)
    broker = gcp.broker()
    credentials_service.sandbox.kill()
    gcp.close(stage, "credentials", DATA)
    stage.spec.exits.clear()  # nobody is there for them to ask, and they are none of this test's
    assert gcp.until(lambda: not broker.runs(), 40), "VM-81: the broker outlives its run"
    assert broker.exit() == 0 and gcp.gce.instances == {}, f"VM-81: it ended with {broker.exit()}, and there are {list(gcp.gce.instances)}"


def test_VM_81_SVC_38_a_plugin_data_service_that_is_away_or_fails_ends_no_broker(gcp, credentials_service):
    """VM-81, SVC-38: the plugin data service, which knows whether the run is open, is made anew, and meanwhile what answers in its place says to every request that it failed: the broker, which asks it twice and more, takes that for no end of its run: it and its VM are there once the service is back."""
    gcp.start()
    up(gcp)
    broker = gcp.broker()
    data = credentials_service.data
    with data.wire() as w:
        ops = w.call("hello")["ok"]["ops"]
    data.stop()

    def asked(service) -> list:
        return [r for who, r in list(service.whose) if who.startswith("plugin:gcp-vm@") and r.get("op") == "runs"]
    with StandIn(gcp.sb.home, DATA, ops, answer=lambda request: {"error": {"kind": "failed", "message": "not now"}}) as service:
        assert until(lambda: len(asked(service)) >= 2 or not broker.runs(), 90), f"VM-81: the broker does not look whether its run is open (`data.runs()`): it asked {[r.get('op') for r in service.heard]}"
    assert broker.runs() and list(gcp.gce.instances) == [NAME], "SVC-38: the broker took a service that failed for the end of its run"
    data.start()
    assert gcp.status()["vm"]["name"] == NAME


# --- VM-82, VM-85: what Google deletes by itself ----------------------------------------------

def test_VM_82_VM_85_google_deletes_the_vm_after_5_hours_and_its_boot_disk_with_it(gcp):
    """VM-82, VM-85"""
    gcp.start()
    up(gcp)
    body = gcp.gce.bodies[NAME]
    assert body["scheduling"]["maxRunDuration"] == {"seconds": "18000"}
    assert body["scheduling"]["instanceTerminationAction"] == "DELETE"
    [disk] = body["disks"]
    assert disk["boot"] is True and disk["autoDelete"] is True


# --- VM-83: the sweep ---------------------------------------------------------------------------

def test_VM_83_a_starting_broker_deletes_this_hosts_vms_whose_run_has_no_broker(gcp):
    """VM-83: old111's broker is gone (a reboot), live222's runs, another host's VM is not this host's."""
    gcp.start(RUN_ID="old111")
    up(gcp, "old111")
    gcp.kill_broker("old111")
    gcp.start(RUN_ID="live222")
    up(gcp, "live222")
    theirs = dict(gcp.gce.instances["sandbox-vm-live222"], name="sandbox-vm-other333")
    theirs["labels"] = {k: ("0123456789ab" if "host" in k else "other333") for k in theirs["labels"]}
    gcp.gce.instances["sandbox-vm-other333"] = theirs
    gcp.start()
    assert gcp.until(lambda: "sandbox-vm-old111" not in gcp.gce.instances, 15), "old111's VM was not swept"
    time.sleep(1)
    assert set(gcp.gce.instances) == {"sandbox-vm-live222", "sandbox-vm-other333"}


def label(name: str) -> str:
    """The label a VM of this user's on the host `name` has had since there are any (VM-83): brokers of before labelled theirs so."""
    return hashlib.sha256(f"{name}:{os.getuid()}".encode()).hexdigest()[:12]


def test_USR_10_VM_83_the_broker_takes_its_hosts_name_from_the_plan_and_finds_the_vms_of_before(gcp):
    """USR-10, VM-83: the run's environment names the host (SANDBOX_HOST_NAME), and the broker runs where the machine's own name is another (a container's):
    its VM is labelled with the host the variable names, as a broker on that host labelled its VMs before; it deletes a VM of before with that label whose
    run has no broker, and leaves one of the machine it runs on."""
    host = socket.gethostname()
    gcp.start(RUN_ID="old111")
    up(gcp, "old111")
    before = gcp.gce.instances["sandbox-vm-old111"]
    [key] = [k for k in before["labels"] if "host" in k]
    before["labels"][key] = label(host)
    gcp.gce.instances["sandbox-vm-other333"] = dict(before, name="sandbox-vm-other333", labels={
        k: label("a-container") if k == key else "other333" for k in before["labels"]})
    gcp.kill_broker("old111")
    gcp.start(SANDBOX_HOST_NAME=host, FAKE_HOST_NAME="a-container")
    assert gcp.until(lambda: "sandbox-vm-old111" not in gcp.gce.instances, 15), "USR-10: the host's VM of before was not swept"
    up(gcp)
    assert gcp.gce.instances[NAME]["labels"][key] == label(host), "USR-10: the VM is not labelled with the host SANDBOX_HOST_NAME names"
    assert set(gcp.gce.instances) == {NAME, "sandbox-vm-other333"}, "USR-10: another host's VM was swept"


# --- VM-84: a resumed run's VM ------------------------------------------------------------------

NOT_KEYS = ("broker.log", "broker.json", "items")  # the run's entries that are no keys: its log, its broker, its chip


def keys(gcp) -> dict:
    """gcp-vm's entries of the run in the plugin data service, but its log, its broker and its chip."""
    return {k: data for k, data in gcp.entries().items() if k not in NOT_KEYS}


def remove(gcp, *entries):
    """The run's entries removed from the plugin data service, as gcp-vm's polling job may (DATA-05)."""
    run = gcp.service_run()
    for key in entries:
        said = ask(gcp.sb.home, "remove", {"scope": "run", "key": key, "run": run}, "plugin:gcp-vm")
        assert isinstance(said, dict) and "ok" in said, f"DATA-05: removing {run}'s {key}: {said}"


def test_VM_84_a_resumed_run_keeps_its_running_vm_and_its_host_keys(gcp):
    """VM-84 (and SEC-71): the broker gone without deleting the VM, the run resumed: the VM is the
    run's again, none is created, and `ssh gcp` still takes its host key alone."""
    gcp.start()
    assert gcp.agent_init().code == 0
    up(gcp)
    gcp.kill_broker()
    gcp.start()
    assert gcp.until(lambda: gcp.status()["vm"], 10), "the resumed run does not have its VM"
    assert gcp.status()["vm"]["name"] == NAME and len(gcp.gce.inserts()) == 1 and gcp.gce.deletes() == []
    up(gcp)
    assert len(gcp.gce.inserts()) == 1
    assert gcp.agent_trusts(gcp.gce.hostkeys[0])[0]
    assert not gcp.agent_trusts(gcp.public_key())[0], "`ssh gcp` takes any host key"


def test_VM_84_a_resumed_runs_vm_that_is_not_running_is_deleted(gcp):
    """VM-84: not running."""
    gcp.start()
    up(gcp)
    gcp.kill_broker()
    gcp.gce.instances[NAME]["status"] = "TERMINATED"
    gcp.start()
    assert gcp.until(lambda: any(NAME in d for d in gcp.gce.deletes()), 10)
    assert gcp.status() == {"vm": None}


def test_VM_84_a_resumed_runs_vm_whose_ssh_keys_are_gone_is_deleted(gcp):
    """VM-84: the run's SSH keys no longer among the run's entries of the plugin data service."""
    gcp.start()
    ssh_keys = keys(gcp)
    assert ssh_keys, f"VM-84: the run's entries hold no SSH keys: {sorted(gcp.entries())}"
    up(gcp)
    gcp.kill_broker()
    remove(gcp, *ssh_keys)
    gcp.start()
    assert gcp.until(lambda: any(NAME in d for d in gcp.gce.deletes()), 10)
    assert gcp.status() == {"vm": None}


def test_VM_84_a_resumed_runs_vm_whose_host_keys_are_gone_is_deleted(gcp):
    """VM-84: the VM's host keys from its creation no longer among the run's entries of the plugin data service."""
    gcp.start()
    before = keys(gcp)
    up(gcp)
    learnt = [k for k, data in keys(gcp).items() if before.get(k) != data]
    assert learnt, f"VM-84: `gcp up` kept no host keys among the run's entries: {sorted(gcp.entries())}"
    gcp.kill_broker()
    remove(gcp, *learnt)
    gcp.start()
    assert gcp.until(lambda: any(NAME in d for d in gcp.gce.deletes()), 10), "kept without its host keys"
    assert gcp.status() == {"vm": None}


# --- VM-71: the VM's zone -----------------------------------------------------------------------

def test_VM_71_down_the_idle_watch_and_a_resumed_run_go_to_the_vms_zone(gcp):
    """VM-71"""
    zone = f"{fake.REGION}-b"
    gcp.gce.full_zones = {f"{fake.REGION}-a"}
    gcp.start()
    up(gcp)
    gcp.kill_broker()
    gcp.start()
    assert gcp.until(lambda: gcp.status()["vm"], 10)
    assert gcp.status()["vm"]["zone"] == zone
    seen = len(gcp.gce.calls)
    gcp.ssh_down()
    gcp.later(61)
    assert gcp.until(lambda: ("GET", f"/projects/p/zones/{zone}/instances/{NAME}") in gcp.gce.calls[seen:], BEAT)
    gcp.ssh_down(False)
    assert gcp.vm("down").returncode == 0
    assert gcp.gce.deletes()[-1] == f"/projects/p/zones/{zone}/instances/{NAME}"


# --- VM-72, VM-102: the web UI's chip ---------------------------------------------------------

def test_VM_72_VM_102_the_web_ui_shows_the_vm_chip_while_the_broker_has_the_vm(gcp, sb, viewed):
    """VM-72: on the run's session while the broker has its VM, gone once it no longer has it (and
    kept where `gcp down` failed to delete it, VM-120); VM-102: it opens the VM in the Cloud console."""
    gcp.start()
    sb.config({"plugins": {"gcp-vm": {"enabled": True}}})
    assert viewed(**gcp.settings()).get("live", []) == []
    up(gcp)
    [chip] = viewed(**gcp.settings())["live"]
    assert (chip["run_id"], chip["ref"], chip["icon"]) == ("abc123", "VM", "vm")
    assert chip["url"].startswith(
        f"https://console.cloud.google.com/compute/instancesDetail/zones/{fake.ZONE}/instances/{NAME}")
    assert "project=p" in chip["url"]
    gcp.gce.refuse_delete = (403, "forbidden", "Required 'compute.instances.delete' permission")
    gcp.vm("down")
    assert [c["run_id"] for c in viewed(**gcp.settings())["live"]] == ["abc123"], "the chip went with the VM still there"
    gcp.gce.refuse_delete = None
    assert gcp.vm("down").returncode == 0
    assert viewed(**gcp.settings())["live"] == []
