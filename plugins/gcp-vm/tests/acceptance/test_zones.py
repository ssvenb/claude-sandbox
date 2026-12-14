"""The zones `vm up` tries (REQUIREMENTS.md › Plugins › gcp-vm › Zones, and › VM service account's VM-88,
› Setup and required permissions' VM-91)."""
import time

from support.harness import load

fake = load("plugins/gcp-vm/tests/fake_gce.py")
NAME = "sandbox-vm-abc123"
R = fake.REGION


def deleted_in(gcp, zone):
    return f"/projects/p/zones/{zone}/instances/{NAME}" in gcp.gce.deletes()


def test_VM_67_up_tries_the_regions_zones_that_are_up_in_name_order(gcp):
    """VM-67: the region's zones that are UP, by name, the VM in the first with room."""
    gcp.gce.zones = {f"{R}-c": "UP", f"{R}-b": "UP", f"{R}-a": "DOWN", f"{R}-d": "UP", "us-central1-a": "UP"}
    gcp.gce.full_zones = {f"{R}-b"}
    gcp.start()
    up = gcp.vm("up")
    assert up.returncode == 0, up.stderr
    assert gcp.gce.inserts() == [f"{R}-b", f"{R}-c"]
    assert gcp.status()["vm"]["zone"] == f"{R}-c"


def test_VM_123_no_zone_up_exits_1_naming_the_region_before_the_quota_check(gcp):
    """VM-123"""
    gcp.gce.zones = {f"{R}-a": "DOWN", "us-central1-a": "UP"}
    gcp.start()
    up = gcp.vm("up")
    assert up.returncode == 1 and R.encode() in up.stderr, up.stderr
    assert gcp.gce.inserts() == []
    assert not [p for _, p in gcp.gce.calls if p in (f"/projects/p/regions/{R}", "/projects/p")], gcp.gce.calls


def test_VM_124_no_zone_offering_the_machine_type_exits_1_naming_it_before_the_quota_check(gcp):
    """VM-124"""
    gcp.gce.no_machine_type = True
    gcp.start()
    up = gcp.vm("up")
    assert up.returncode == 1 and b"n2-standard-4" in up.stderr, up.stderr
    assert gcp.gce.inserts() == []
    assert not [p for _, p in gcp.gce.calls if p in (f"/projects/p/regions/{R}", "/projects/p")], gcp.gce.calls


def test_VM_68_a_zone_out_of_the_machine_type_is_cleaned_up_and_the_next_tried(gcp):
    """VM-68: ZONE_RESOURCE_POOL_EXHAUSTED in -a: what was made there deleted, -b tried."""
    gcp.gce.full_zones = {f"{R}-a"}
    gcp.start()
    assert gcp.vm("up").returncode == 0
    assert gcp.gce.inserts() == [f"{R}-a", f"{R}-b"] and deleted_in(gcp, f"{R}-a")
    assert gcp.status()["vm"]["zone"] == f"{R}-b"


def test_VM_68_a_type_not_offered_in_a_zone_moves_on(gcp):
    """VM-68: the type not offered there."""
    gcp.gce.refuse_insert = (400, "invalid", f"Machine type with name 'n2-standard-4' does not exist in zone '{R}-a'.")
    gcp.start()
    assert gcp.vm("up").returncode == 0
    assert gcp.gce.inserts() == [f"{R}-a", f"{R}-b"]


def test_VM_69_another_failure_in_a_zone_is_cleaned_up_and_no_other_zone_tried(gcp):
    """VM-69: an operation error that is not the zone's capacity."""
    gcp.gce.fail_insert = "SOMETHING_ELSE"
    gcp.start()
    up = gcp.vm("up")
    assert up.returncode == 1 and b"SOMETHING_ELSE" in up.stderr
    assert gcp.gce.inserts() == [f"{R}-a"] and deleted_in(gcp, f"{R}-a")


def test_VM_69_a_time_out_of_VM_119_tries_no_other_zone(gcp):
    """VM-69: VM-119's time-outs."""
    gcp.gce.new_status = "PROVISIONING"
    gcp.start()
    up = gcp.vm_bg("up")
    assert gcp.until(lambda: gcp.gce.instances, 30)
    time.sleep(1)
    gcp.later(301)
    up.communicate(timeout=60)
    assert up.returncode == 1 and gcp.gce.inserts() == [f"{R}-a"] and deleted_in(gcp, f"{R}-a")


def test_VM_70_no_zone_with_room_exits_4_with_each_zones_answer(gcp):
    """VM-70"""
    gcp.gce.full_zones = {f"{R}-a", f"{R}-b", f"{R}-c"}
    gcp.start()
    up = gcp.vm("up")
    assert up.returncode == 4
    for zone in ("a", "b", "c"):
        assert f"{R}-{zone}".encode() in up.stderr
    assert gcp.gce.instances == {}


def test_VM_91_refused_the_list_of_zones_up_tries_every_zone_the_region_lists(gcp):
    """VM-91: in name order."""
    gcp.gce.zones = {f"{R}-c": "UP", f"{R}-a": "UP", f"{R}-b": "UP"}
    gcp.gce.refuse_zones = True
    gcp.gce.full_zones = {f"{R}-a"}
    gcp.start()
    assert gcp.vm("up").returncode == 0
    assert gcp.gce.inserts() == [f"{R}-a", f"{R}-b"]


def test_VM_88_a_vm_service_account_compute_engine_refuses_is_named_with_what_the_broker_needs(gcp):
    """VM-88: what it made deleted, no other zone tried, exit 1 naming the account and the permissions."""
    sa = "reader@p.iam.gserviceaccount.com"
    gcp.gce.refuse_insert = (400, "badRequest", f"The user does not have access to service account '{sa}'.")
    gcp.start(GCP_VM_VM_AUTH="reader", GCP_VM_SERVICE_ACCOUNT_VM=sa)
    up = gcp.vm("up")
    assert up.returncode == 1 and sa.encode() in up.stderr
    assert b"iam.serviceAccounts.actAs" in up.stderr and b"compute.instances.setServiceAccount" in up.stderr
    assert gcp.gce.inserts() == [f"{R}-a"] and deleted_in(gcp, f"{R}-a")
