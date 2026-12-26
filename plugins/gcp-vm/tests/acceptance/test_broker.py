"""gcp-vm's broker through `vm` in the sandbox (REQUIREMENTS.md › Plugins › gcp-vm › Broker, › VM and
agent tools): what `vm up`, `vm status`, `vm quota` and `vm down` do with the run's one VM."""
import json
import socket
import subprocess
import sys
import time

import pytest
from support.harness import REPO, load

fake = load("plugins/gcp-vm/tests/fake_gce.py")
NAME = "sandbox-vm-abc123"
VM = REPO / "plugins/gcp-vm/bin/vm"


def test_VM_50_at_most_one_vm_for_the_run_with_nested_virtualization(gcp):
    """VM-50: two `vm up` at once and a third after them: one VM, created with nested virtualization on."""
    gcp.start()
    ups = [gcp.vm_bg("up") for _ in range(2)]
    for up in ups:
        out, err = up.communicate(timeout=60)
        assert up.returncode == 0, err
    assert gcp.vm("up").returncode == 0
    assert list(gcp.gce.instances) == [NAME] and len(gcp.gce.inserts()) == 1
    assert gcp.gce.instances[NAME]["advancedMachineFeatures"] == {"enableNestedVirtualization": True}


def test_VM_61_up_creates_the_vm_and_exits_0_once_it_runs_and_takes_the_brokers_login(gcp):
    """VM-61: `vm up` with no VM creates sandbox-vm-<RUN_ID> and exits 0, with the VM's description,
    only once the VM is running and the broker's own SSH login works."""
    gcp.start()
    gcp.gce.new_status = "PROVISIONING"
    gcp.ssh_down()
    up = gcp.vm_bg("up")
    assert gcp.until(lambda: gcp.gce.instances, 30)
    time.sleep(2)
    assert up.poll() is None, "vm up ended before the VM was running"
    gcp.gce.instances[NAME]["status"] = "RUNNING"
    assert gcp.until(gcp.logins, 30), "the broker never tried to log in"
    time.sleep(1)  # that login refused, and what `vm up` makes of it
    assert up.poll() is None, "vm up ended before the broker's SSH login worked"
    gcp.ssh_down(False)
    out, err = up.communicate(timeout=60)
    assert up.returncode == 0, err
    assert json.loads(out)["vm"]["name"] == NAME
    assert any(not login.get("refused") and login["user"] == "broker" for login in gcp.logins())


def test_VM_118_up_while_the_run_has_its_vm_creates_nothing_and_describes_it(gcp):
    """VM-118"""
    gcp.start()
    assert gcp.vm("up").returncode == 0
    again = gcp.vm("up")
    assert again.returncode == 0, again.stderr
    assert json.loads(again.stdout)["vm"]["name"] == NAME and len(gcp.gce.inserts()) == 1


def test_VM_119_VM_69_a_vm_not_running_within_5_minutes_is_deleted_and_up_exits_1(gcp):
    """VM-119: not running within 5 minutes; VM-69: that time-out tries no other zone."""
    gcp.start()
    gcp.gce.new_status = "PROVISIONING"
    up = gcp.vm_bg("up")
    # The 5 minutes run once the broker looks whether the VM runs: the clock is moved on after that
    looks = ("GET", f"/projects/p/zones/{fake.REGION}-a/instances/{NAME}")
    assert gcp.until(lambda: looks in gcp.gce.calls, 30), "the broker never looked whether the VM runs"
    gcp.later(301)
    out, err = up.communicate(timeout=60)
    assert up.returncode == 1 and b"running" in err.lower(), err
    assert gcp.gce.instances == {} and gcp.status() == {"vm": None}
    zone = f"{fake.REGION}-a"
    assert gcp.gce.inserts() == [zone], "VM-69: another zone was tried after VM-119's time-out"
    assert f"/projects/p/zones/{zone}/instances/{NAME}" in gcp.gce.deletes()


def test_VM_119_a_vm_that_stops_before_it_runs_is_deleted_and_up_exits_1(gcp):
    """VM-119: stops before then."""
    gcp.start()
    gcp.gce.new_status = "PROVISIONING"
    up = gcp.vm_bg("up")
    # PROVISIONING is set just after the VM is there: waited for, or it would overwrite TERMINATED
    assert gcp.until(lambda: gcp.gce.instances.get(NAME, {}).get("status") == "PROVISIONING", 30)
    gcp.gce.instances[NAME]["status"] = "TERMINATED"
    out, err = up.communicate(timeout=60)
    assert up.returncode == 1 and b"TERMINATED" in err, err
    assert NAME in gcp.gce.deletes()[-1] and gcp.status() == {"vm": None}


def test_VM_119_a_vm_taking_no_login_of_the_brokers_within_5_minutes_is_deleted_and_up_exits_1(gcp):
    """VM-119: no SSH login of the broker's within 5 minutes after it runs."""
    gcp.start()
    gcp.ssh_down()
    up = gcp.vm_bg("up")
    assert gcp.until(lambda: gcp.logins(), 30), "the broker never tried to log in"
    gcp.later(301)
    out, err = up.communicate(timeout=60)
    assert up.returncode == 1 and (b"ssh" in err.lower() or b"login" in err.lower()), err
    assert gcp.gce.instances == {} and gcp.status() == {"vm": None}


@pytest.mark.parametrize("full,machine_type,metric", [
    ({"N2_CPUS": [22, 24]}, "", "N2_CPUS"),
    ({"CPUS": [24, 24]}, "n1-standard-4", "CPUS"),
    ({"CPUS_ALL_REGIONS": [30, 32]}, "", "CPUS_ALL_REGIONS"),
    ({"INSTANCES": [10, 10]}, "", "INSTANCES"),
    ({"SSD_TOTAL_GB": [990, 1000]}, "", "SSD_TOTAL_GB"),
    ({"IN_USE_ADDRESSES": [8, 8]}, "", "IN_USE_ADDRESSES"),
])
def test_VM_62_quota_says_which_quota_is_full_and_exits_3(gcp, full, machine_type, metric):
    """VM-62: the machine family's vCPUs (else CPUS), CPUS_ALL_REGIONS, INSTANCES, the pd-balanced boot
    disk's SSD_TOTAL_GB, IN_USE_ADDRESSES; exit 0 with room, 3 without."""
    gcp.start(**({"GCP_VM_MACHINE_TYPE": machine_type} if machine_type else {}))
    assert gcp.vm("quota").returncode == 0
    for name, usage in full.items():
        (gcp.gce.project if name == "CPUS_ALL_REGIONS" else gcp.gce.regional)[name] = usage
    done = gcp.vm("quota")
    assert done.returncode == 3 and metric.encode() in done.stdout + done.stderr


def test_VM_63_status_says_what_the_vm_is_or_that_there_is_none(gcp):
    """VM-63: its name, zone, machine type, when Google deletes it, its open connections and idle seconds."""
    gcp.start()
    assert gcp.status() == {"vm": None}
    assert gcp.vm("up").returncode == 0
    said = gcp.status()["vm"]
    text = json.dumps(said)
    assert NAME in text and fake.ZONE in text and "n2-standard-4" in text
    assert any(k.lower().startswith("deleted") or "delete" in k.lower() for k in said), said
    assert any("connection" in k.lower() and isinstance(v, int) for k, v in said.items()), said
    assert any("idle" in k.lower() and isinstance(v, int) for k, v in said.items()), said


def test_VM_64_down_deletes_the_vm_and_waits_until_compute_engine_has(gcp):
    """VM-64"""
    gcp.start()
    assert gcp.vm("up").returncode == 0
    gcp.gce.hold_deletes = True
    down = gcp.vm_bg("down")
    assert gcp.until(lambda: gcp.gce.held, 30)
    time.sleep(1.5)
    assert down.poll() is None, "vm down ended before Compute Engine had deleted the VM"
    gcp.gce.release_deletes()
    out, err = down.communicate(timeout=30)
    assert down.returncode == 0, err
    assert gcp.gce.instances == {} and gcp.status() == {"vm": None}


def test_VM_64_down_without_a_vm_or_with_the_vm_already_gone_exits_0(gcp):
    """VM-64: no VM, nothing deleted; a VM Compute Engine no longer has is found gone."""
    gcp.start()
    assert gcp.vm("down").returncode == 0 and gcp.gce.deletes() == []
    assert gcp.vm("up").returncode == 0
    gcp.gce.instances.clear()
    done = gcp.vm("down")
    assert done.returncode == 0, done.stderr
    assert gcp.status() == {"vm": None}


@pytest.mark.parametrize("how", ["refused", "operation"])
def test_VM_120_down_whose_delete_fails_keeps_the_vm_and_exits_1_naming_googles_error(gcp, how):
    """VM-120: Compute Engine refuses the delete, or its operation ends with an error."""
    gcp.start()
    assert gcp.vm("up").returncode == 0
    if how == "refused":
        gcp.gce.refuse_delete = (403, "forbidden", "Required 'compute.instances.delete' permission for 'sandbox-vm-abc123'")
        google = b"Required 'compute.instances.delete' permission"
    else:
        gcp.gce.fail_delete = "RESOURCE_IN_USE"
        google = b"RESOURCE_IN_USE"
    down = gcp.vm("down")
    assert down.returncode == 1, (down.returncode, down.stderr)
    assert google in down.stderr
    assert gcp.status()["vm"]["name"] == NAME


def test_VM_65_up_without_room_by_its_own_check_creates_nothing_and_exits_3(gcp):
    """VM-65: its own check."""
    gcp.start()
    gcp.gce.regional["N2_CPUS"] = [24, 24]
    up = gcp.vm("up")
    assert up.returncode == 3 and b"N2_CPUS" in up.stderr
    assert gcp.gce.inserts() == [] and gcp.gce.instances == {}


def test_VM_65_up_google_refuses_with_quota_exceeded_leaves_no_vm_and_exits_3(gcp):
    """VM-65: Google refusing with QUOTA_EXCEEDED."""
    gcp.start()
    gcp.gce.fail_insert = "QUOTA_EXCEEDED"
    up = gcp.vm("up")
    assert up.returncode == 3 and b"QUOTA_EXCEEDED" in up.stderr
    assert gcp.gce.instances == {} and gcp.status() == {"vm": None}


def test_VM_121_a_call_google_refuses_ends_up_and_quota_with_exit_1_and_its_message(gcp):
    """VM-121: a refusal no other requirement names, on `vm up` and on `vm quota`."""
    gcp.start()
    gcp.gce.refuse_insert = (403, "forbidden", "Required 'compute.instances.create' permission for 'projects/p'")
    up = gcp.vm("up")
    assert up.returncode == 1 and b"Required 'compute.instances.create' permission" in up.stderr
    assert gcp.gce.instances == {} and gcp.status() == {"vm": None}
    real = gcp.gce.answer

    def refused(method, path, body, query):
        if path.startswith(f"/projects/p/regions/{fake.REGION}"):
            return 403, {"error": {"code": 403, "message": "Required 'compute.regions.get' permission",
                                   "errors": [{"reason": "forbidden"}]}}
        return real(method, path, body, query)
    gcp.gce.answer = refused
    quota = gcp.vm("quota")
    assert quota.returncode == 1 and b"Required 'compute.regions.get' permission" in quota.stderr


def test_VM_121_compute_engine_out_of_reach_ends_up_with_exit_1(gcp):
    """VM-121: Compute Engine cannot be reached during `vm up`."""
    gcp.start()
    gcp.gce.unreachable = True
    up = gcp.vm("up")
    assert up.returncode == 1, (up.returncode, up.stdout, up.stderr)
    assert up.stderr.strip(), "vm up said nothing of why"
    gcp.gce.unreachable = False
    assert gcp.gce.instances == {} and gcp.status() == {"vm": None}


def test_VM_122_vm_without_the_broker_exits_1_naming_the_socket(gcp, short_tmp):
    """VM-122"""
    sock = short_tmp / "none.sock"
    for op in ("up", "status", "down", "quota"):
        done = subprocess.run([sys.executable, str(VM), op], capture_output=True, timeout=30,
                              env={**gcp.vm_env(), "GCP_VM_SOCKET": str(sock)})
        assert done.returncode == 1 and str(sock).encode() in done.stderr, (op, done.stderr)


def test_VM_58_a_run_started_again_has_one_broker_the_earlier_one_having_ended_with_its_job(gcp):
    """VM-58, VM-81: the run's job killed, a VM up; the run started again: the earlier broker has ended with that job,
    deleting its VM, and the run has one broker, a new one, with no VM."""
    job = gcp.job()
    try:
        assert gcp.vm("up").returncode == 0
        before = gcp.broker_pid()
    finally:
        job.kill()
        job.wait()
    assert gcp.until(lambda: gcp.gone(before), 15), "VM-81: the earlier broker outlives its job"
    assert gcp.until(lambda: gcp.gce.instances == {}, 10), "VM-81: the earlier broker's VM is still there"
    gcp.start()
    assert gcp.broker_pid() != before
    assert list(gcp._announced()) == ["abc123"]
    assert gcp.status() == {"vm": None}


def test_VM_58_a_start_that_is_refused_leaves_the_earlier_broker_alone(gcp):
    """VM-58: a start VM-112 stops does not stop the run's broker that runs."""
    from common.host import Die
    gcp.start()
    assert gcp.vm("up").returncode == 0
    before = gcp.broker_pid()
    with pytest.raises(Die):
        gcp.start(GCP_VM_REGION="europe-west4-a")
    assert not gcp.gone(before)
    assert list(gcp.gce.instances) == [NAME]


def test_VM_108_the_quota_is_checked_on_every_up_that_would_create_a_vm(gcp):
    """SECURITY.md VM-108: before it creates one, on every `vm up` that would; with no way to skip it."""
    gcp.start()
    for _ in range(2):
        before = len(gcp.gce.timed)
        assert gcp.vm("up").returncode == 0
        calls = [(m, p) for _, m, p, _ in gcp.gce.timed[before:]]
        insert = next(i for i, (m, p) in enumerate(calls) if m == "POST" and p.endswith("/instances"))
        assert ("GET", f"/projects/p/regions/{fake.REGION}") in calls[:insert]
        assert ("GET", "/projects/p") in calls[:insert]
        assert gcp.vm("down").returncode == 0
    for ask in ({"op": "up", "quota": False}, {"op": "up", "skipQuota": True, "force": True}):
        gcp.gce.regional["N2_CPUS"] = [24, 24]
        with socket.socket(socket.AF_UNIX) as s:
            s.connect(str(gcp.socket()))
            s.sendall(json.dumps(ask).encode() + b"\n")
            answer = json.loads(s.makefile().readline())
        assert "vm" not in answer or not answer["vm"], answer
        assert gcp.gce.instances == {}

