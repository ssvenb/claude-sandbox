"""plugins/gcp-vm/host/broker.py: the VM it makes, the quota it checks, when it deletes the VM."""
import base64
import hashlib
import hmac
import json
import os
import shlex
import socket
import stat
import subprocess
import threading

import pytest
from support.harness import load

broker = load("plugins/gcp-vm/host/broker.py")
fake = load("plugins/gcp-vm/tests/fake_gce.py")
VM_SA = "image-reader@p.iam.gserviceaccount.com"


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def gce():
    return fake.GceState()


class Files:
    """What the broker keeps (broker.Entries: the run's entries in the plugin data service), stood in
    for by a directory: an entry a file of its own, 0600, as the service keeps it (DATA-12)."""

    def __init__(self, directory):
        self.dir = directory
        self.dir.mkdir(exist_ok=True)

    def get(self, key):
        path = self.dir / key
        return path.read_text() if path.is_file() else None

    def put(self, key, text):
        tmp = self.dir / f".{key}.tmp"
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as fh:
            fh.write(text)
        os.replace(tmp, self.dir / key)

    def remove(self, key):
        (self.dir / key).unlink(missing_ok=True)

    def path(self, key):
        path = self.dir / key
        return str(path) if path.is_file() else None


@pytest.fixture
def make(tmp_path, gce, monkeypatch):
    """make(**kw): a Broker on the fake project, what it keeps in tmp_path/<run_id> (Files); its ssh
    answers what .probe says (None: no login)."""
    monkeypatch.setattr(broker.time, "sleep", lambda s: None)

    def build(run_id="abc123", **kw):
        args = dict(run_id=run_id, region=fake.REGION, machine_type="n2-standard-4",
                    image="projects/debian-cloud/global/images/family/debian-12", disk_gb=50, disk_type="pd-balanced",
                    network="default", subnetwork="", keep=Files(tmp_path / run_id), clock=Clock())
        b = broker.Broker(fake.InMemory(gce, broker.GceError), **{**args, **kw})
        b.probe = "0"
        b.ssh = lambda ip, command: b.probe if command == broker.PROBE else ("" if b.probe is not None else None)
        return b
    return build


# --- creating -------------------------------------------------------------------------------

def test_up_creates_one_nested_kvm_vm_google_deletes_after_five_hours(make, gce):
    b = make()
    answer = b.up()
    assert answer["vm"]["name"] == "sandbox-vm-abc123" and "ip" not in answer["vm"]
    [inst] = gce.instances.values()
    assert inst["advancedMachineFeatures"] == {"enableNestedVirtualization": True}
    assert inst["scheduling"] == {"provisioningModel": "STANDARD", "instanceTerminationAction": "DELETE",
                                  "maxRunDuration": {"seconds": "18000"}}
    assert inst["labels"] == {"claude-sandbox-run": "abc123", "claude-sandbox-host": broker.host_id()}
    assert inst["tags"] == {"items": ["claude-sandbox-vm"]} and inst["serviceAccounts"] == []
    meta = {i["key"]: i["value"] for i in inst["metadata"]["items"]}
    assert meta["block-project-ssh-keys"] == "TRUE" and "ssh-keys" not in meta
    assert b.instance_body()["networkInterfaces"] == [{"network": "global/networks/default", "accessConfigs": [
        {"type": "ONE_TO_ONE_NAT", "name": "External NAT"}]}]


def test_up_works_where_an_organization_policy_requires_os_login(make, gce):
    """constraints/compute.requireOsLogin refuses any VM with enable-oslogin FALSE (issue #175)."""
    gce.require_os_login = True
    assert make().up()["vm"]["name"] == "sandbox-vm-abc123"
    [inst] = gce.instances.values()
    assert "enable-oslogin" not in {i["key"] for i in inst["metadata"]["items"]}


def test_the_startup_script_installs_both_keys_as_local_users_and_gives_the_agent_sudo(make, gce, tmp_path):
    """Local users' authorized_keys work with OS Login on or off, unlike metadata ssh-keys."""
    b = make()
    b.up()
    [inst] = gce.instances.values()
    script = {i["key"]: i["value"] for i in inst["metadata"]["items"]}["startup-script"]
    assert subprocess.run(["bash", "-n"], input=script, text=True).returncode == 0
    assert f"add agent {shlex.quote(b.agent_pub)}" in script and f"add broker {shlex.quote(b.broker_pub)}" in script
    assert "agent ALL=(ALL) NOPASSWD:ALL" in script and "broker ALL" not in script


def test_the_startup_script_makes_each_user_and_its_authorized_keys(make, gce, tmp_path):
    """The script run against stand-ins for useradd and friends, in a scratch root."""
    make().up()
    [inst] = gce.instances.values()
    script = {i["key"]: i["value"] for i in inst["metadata"]["items"]}["startup-script"]
    root, bin_ = tmp_path / "root", tmp_path / "bin"
    (root / "etc/sudoers.d").mkdir(parents=True)
    bin_.mkdir()
    for name, body in {
        "id": 'grep -q "^$2:" "$ROOT/passwd"',
        "useradd": 'u=${!#}; echo "$u:x:1000:1000::$ROOT/home/$u:/bin/bash" >>"$ROOT/passwd"; mkdir -p "$ROOT/home/$u"',
        "getent": 'grep "^$2:" "$ROOT/passwd"',
        "chown": "true",
    }.items():
        (bin_ / name).write_text(f"#!/bin/bash\n{body}\n")
        (bin_ / name).chmod(0o755)
    (root / "passwd").write_text("")
    env = {**os.environ, "ROOT": str(root), "PATH": f"{bin_}:{os.environ['PATH']}"}
    script = script.replace("/etc/sudoers.d/", f"{root}/etc/sudoers.d/")
    for _ in range(2):  # every boot: a second run changes nothing
        assert subprocess.run(["bash", "-c", script], env=env).returncode == 0
    for user in ("agent", "broker"):
        keys = root / "home" / user / ".ssh" / "authorized_keys"
        assert keys.read_text().startswith("ssh-ed25519 ") and keys.read_text().endswith(f" {user}\n")
        assert stat.S_IMODE(keys.stat().st_mode) == 0o600
        assert stat.S_IMODE(keys.parent.stat().st_mode) == 0o700
    assert (root / "passwd").read_text().count("\n") == 2
    assert (root / "etc/sudoers.d/90-claude-sandbox-agent").read_text() == "agent ALL=(ALL) NOPASSWD:ALL\n"


def test_up_again_is_the_same_vm(make, gce):
    b = make()
    b.up()
    b.up()
    assert [c for c in gce.calls if c[0] == "POST" and c[1].endswith("/instances")] == [
        ("POST", f"/projects/p/zones/{fake.ZONE}/instances")]


def test_a_subnetwork_replaces_the_network(make):
    nic = make(subnetwork="vms").instance_body()["networkInterfaces"][0]
    assert nic["subnetwork"] == "regions/europe-west4/subnetworks/vms" and "network" not in nic


def test_up_waits_for_the_brokers_own_ssh_login(make, gce):
    b = make()
    tries = iter([None, None, ""])
    b.ssh = lambda ip, command: next(tries)
    assert "vm" in b.up()


def test_up_gives_up_on_a_vm_that_never_takes_a_login_and_deletes_it(make, gce):
    b = make()
    b.probe = None
    b.clock.now = 0
    real = b.ssh

    def late(ip, command):
        b.clock.now += 100
        return real(ip, command)
    b.ssh = late
    answer = b.up()
    assert answer["error"] == "gce" and "took no SSH login" in answer["message"]
    assert gce.instances == {} and b.vm is None



def test_the_boot_disk_is_named_after_the_vm(make):
    """A custom role's IAM condition on sandbox-vm-* covers the disk only while its name is the VM's."""
    b = make()
    assert b.instance_body()["disks"][0]["initializeParams"]["diskName"] == "sandbox-vm-abc123"


def test_without_a_vm_service_account_the_vm_has_none(make):
    assert make().instance_body()["serviceAccounts"] == []


def test_a_vm_service_account_is_attached_with_the_cloud_platform_scope(make, gce):
    """What the agent may do from the VM is that account's IAM roles (e.g. read one bucket)."""
    make(vm_service_account=VM_SA).up()
    [inst] = gce.instances.values()
    assert inst["serviceAccounts"] == [{"email": VM_SA, "scopes": ["https://www.googleapis.com/auth/cloud-platform"]}]


@pytest.mark.parametrize("status,reason,message", [
    (400, "badRequest", f"The user does not have access to service account '{VM_SA}'. User: 'broker@p.iam.gserviceaccount.com'. "
                        "Ask a project owner to grant you the iam.serviceAccountUser role on the service account"),
    (403, "forbidden", "Required 'compute.instances.setServiceAccount' permission for "
                       "'projects/p/zones/europe-west4-a/instances/sandbox-vm-abc123'"),
])
def test_a_refused_vm_service_account_is_named_with_the_grants_it_needs(make, gce, status, reason, message):
    gce.refuse_insert = (status, reason, message)
    answer = make(vm_service_account=VM_SA).up()
    assert answer["error"] == "service-account"
    assert f"could not attach the service account {VM_SA}" in answer["message"]
    assert f"roles/iam.serviceAccountUser on {VM_SA}" in answer["message"]
    assert "compute.instances.setServiceAccount" in answer["message"] and message in answer["message"]
    assert gce.instances == {}


def test_a_refusal_without_a_vm_service_account_stays_a_gce_error(make, gce):
    gce.refuse_insert = (403, "forbidden", "Required 'compute.instances.create' permission")
    assert make().up() == {"error": "gce", "message": "Required 'compute.instances.create' permission"}

# --- quota ----------------------------------------------------------------------------------

def test_quota_has_room_while_every_metric_does(make):
    assert make().quota() == {"available": True, "blocking": []}


def test_up_without_room_in_the_quota_says_which_and_creates_nothing(make, gce):
    gce.regional["N2_CPUS"] = [22, 24]
    gce.project["CPUS_ALL_REGIONS"] = [30, 32]
    answer = make().up()
    assert answer["error"] == "quota"
    assert answer["blocking"] == [
        {"metric": "N2_CPUS", "scope": "europe-west4", "limit": 24, "usage": 22, "needed": 4},
        {"metric": "CPUS_ALL_REGIONS", "scope": "global", "limit": 32, "usage": 30, "needed": 4}]
    assert "N2_CPUS in europe-west4: 22 of 24 used, 4 needed" in answer["message"]
    assert not any(c[0] == "POST" for c in gce.calls) and gce.instances == {}


def test_a_family_without_its_own_metric_counts_against_cpus(make, gce):
    gce.regional["CPUS"] = [24, 24]
    assert [x["metric"] for x in make(machine_type="n1-standard-4").quota()["blocking"]] == ["CPUS"]
    assert make(machine_type="n2-standard-4").quota()["available"]


def test_pd_standard_counts_against_disks_total_gb(make, gce):
    gce.regional["DISKS_TOTAL_GB"] = [990, 1000]
    assert make(disk_type="pd-standard").quota()["blocking"][0]["metric"] == "DISKS_TOTAL_GB"
    assert make().quota()["available"]


def test_quota_has_room_again_once_another_vm_is_gone(make, gce):
    gce.regional["N2_CPUS"] = [0, 4]
    first, second = make(run_id="aaa111"), make(run_id="bbb222")
    first.up()
    assert second.up()["error"] == "quota" and not second.quota()["available"]
    first.down("asked to")
    assert second.quota()["available"] and "vm" in second.up()


@pytest.mark.parametrize("code,kind", [("QUOTA_EXCEEDED", "quota"), ("SOMETHING_ELSE", "gce")])
def test_an_insert_google_refuses_says_why_and_tries_no_other_zone(make, gce, code, kind):
    """The check passed but Google said no: another project's VM took the room first (the quota is
    the region's: no other zone has more of it), or something no other zone would fix."""
    gce.fail_insert = code
    answer = make().up()
    assert answer["error"] == kind and code in answer["message"]
    assert ("blocking" in answer) == (kind == "quota")
    assert inserts(gce) == [f"{fake.REGION}-a"]


def inserts(gce):
    return [path.split("/")[4] for method, path in gce.calls if method == "POST" and path.endswith("/instances")]


@pytest.mark.parametrize("code", ["ZONE_RESOURCE_POOL_EXHAUSTED", "ZONE_RESOURCE_POOL_EXHAUSTED_WITH_DETAILS"])
def test_a_zone_without_room_moves_on_to_the_next(make, gce, code):
    """Issue #177: a zone out of the machine type was exit 4, though the region's others had room."""
    gce.fail_insert = code
    answer = make().up()
    assert answer["vm"]["zone"] == f"{fake.REGION}-b"
    assert inserts(gce) == [f"{fake.REGION}-a", f"{fake.REGION}-b"]
    [inst] = gce.instances.values()
    assert inst["zone"].endswith(f"/{fake.REGION}-b")
    assert inst["machineType"] == f"zones/{fake.REGION}-b/machineTypes/n2-standard-4"
    assert inst["disks"][0]["initializeParams"]["diskType"] == f"zones/{fake.REGION}-b/diskTypes/pd-balanced"


def test_only_the_regions_zones_that_are_up_are_tried(make, gce):
    gce.full_zones = {f"{fake.REGION}-a", f"{fake.REGION}-b", f"{fake.REGION}-c"}
    answer = make().up()
    assert answer["error"] == "capacity"
    assert inserts(gce) == [f"{fake.REGION}-a", f"{fake.REGION}-b", f"{fake.REGION}-c"]  # not -d (DOWN), not us-central1-a
    assert answer["message"].startswith(f"no zone in {fake.REGION} had room for n2-standard-4: {fake.REGION}-a: ")
    assert gce.instances == {}


@pytest.mark.parametrize("message", [
    "Machine type with name 'n2-standard-4' does not exist in zone 'europe-west4-a'.",
    "The zone 'projects/p/zones/europe-west4-a' does not have enough resources available to fulfill the request.",
    "STOCKOUT", "n2-standard-4 is not available in zone europe-west4-a"])
def test_any_capacity_or_availability_refusal_moves_on(make, gce, message):
    gce.refuse_insert = (400, "invalid", message)
    assert make().up()["vm"]["zone"] == f"{fake.REGION}-b"


def test_without_permission_to_list_zones_every_zone_of_the_region_is_tried(make, gce):
    """A role made before the broker listed zones has no compute.zones.list: the region's own list."""
    gce.refuse_zones = True
    b = make()
    assert b.zones() == [f"{fake.REGION}-a", f"{fake.REGION}-b", f"{fake.REGION}-c", f"{fake.REGION}-d"]
    assert b.up()["vm"]["zone"] == f"{fake.REGION}-a"


def test_a_region_without_a_zone_up_says_so(make, gce):
    gce.zones = {"us-central1-a": "UP"}
    answer = make().up()
    assert answer == {"error": "gce", "message": f"no zone of the region {fake.REGION} is UP"}


def test_the_vm_is_found_deleted_and_watched_in_its_own_zone(make, gce):
    """status, down and the idle watch go to the zone the VM landed in."""
    gce.full_zones = {f"{fake.REGION}-a"}
    b = make()
    b.up()
    assert b.handle({"op": "status"})["vm"]["zone"] == f"{fake.REGION}-b"
    b.probe = None
    b.clock.now += broker.PROBE_EVERY
    b.tick()
    assert ("GET", f"/projects/p/zones/{fake.REGION}-b/instances/sandbox-vm-abc123") in gce.calls and b.vm
    b.handle({"op": "down"})
    assert ("DELETE", f"/projects/p/zones/{fake.REGION}-b/instances/sandbox-vm-abc123") in gce.calls
    assert gce.instances == {}


def test_operation_error_names_the_quota_one_first():
    err = broker._operation_error({"error": {"errors": [{"code": "OTHER", "message": "a"},
                                                        {"code": "QUOTA_EXCEEDED", "message": "b"}]}})
    assert err.kind == "quota" and err.message == "a; b"
    assert broker._operation_error({"status": "DONE"}) is None


# --- deleting -------------------------------------------------------------------------------

def test_down_deletes_the_vm(make, gce):
    b = make()
    b.up()
    assert b.handle({"op": "down"}) == {"vm": None}
    assert gce.instances == {} and b.handle({"op": "status"}) == {"vm": None}


def idle_for(b, seconds, step=broker.TICK):
    for _ in range(int(seconds // step)):
        b.clock.now += step
        b.tick()


def test_idle_with_nothing_connected_and_nothing_running_deletes_it_after_five_minutes(make, gce):
    b = make()
    b.up()
    idle_for(b, broker.IDLE - broker.TICK)
    assert gce.instances
    idle_for(b, broker.TICK)
    assert gce.instances == {} and b.vm is None


def test_an_open_connection_keeps_it(make, gce):
    b = make()
    b.up()
    b.opened()
    idle_for(b, 3 * broker.IDLE)
    assert gce.instances
    b.closed()
    idle_for(b, broker.IDLE)
    assert gce.instances == {}


def test_a_process_left_running_keeps_it_with_nothing_connected(make, gce):
    """A detached test: the probe finds the agent's processes, and the 5 minutes start once they are gone."""
    b = make()
    b.up()
    b.probe = "3\n"
    idle_for(b, 3 * broker.IDLE)
    assert gce.instances
    b.probe = "0\n"
    idle_for(b, broker.PROBE_EVERY + broker.IDLE - broker.TICK)
    assert gce.instances == {}


def test_the_probe_runs_only_while_nothing_is_connected(make):
    b = make()
    b.up()
    probes = []
    b.agent_busy = lambda: probes.append(1) or False
    b.opened()
    idle_for(b, 3 * broker.PROBE_EVERY)
    assert probes == []
    b.closed()
    idle_for(b, 2 * broker.PROBE_EVERY)
    assert len(probes) == 2


def test_a_vm_the_probe_cannot_reach_counts_as_idle(make, gce):
    b = make()
    b.up()
    b.probe = None
    idle_for(b, broker.IDLE)
    assert gce.instances == {}


def test_the_probe_counts_the_agents_processes(make):
    b = make()
    b.up()
    for out, busy in (("2\n", True), ("0\n", False), ("garbage", False), (None, False)):
        b.probe = out
        assert b.agent_busy() is busy
    assert "user-$u.slice" in broker.PROBE and "! -path '*/init.scope/*'" in broker.PROBE


def test_a_vm_google_deleted_is_forgotten_and_up_makes_another(make, gce):
    """maxRunDuration: Google deletes it after 5 hours; the next up is a new VM."""
    b = make()
    b.up()
    b.opened()  # still connected, as far as the broker knows
    gce.instances.clear()
    b.closed()
    b.probe = None
    b.clock.now += broker.PROBE_EVERY
    b.tick()
    assert b.vm is None
    b.probe = "0"
    assert "vm" in b.up() and gce.instances


# --- the web UI -----------------------------------------------------------------------------

class Data:
    """The plugin data service as the run's gcp-vm plugin, stood in for: its entries of the run, or
    an error for every call (fails)."""

    def __init__(self, fails=False):
        self.entries, self.fails = {}, fails

    def put(self, scope, key, data, run=None):
        if self.fails:
            raise broker_error("the plugin data service does not answer")
        self.entries[(scope, key)] = data

    def remove(self, scope, key, run=None):
        if self.fails:
            raise broker_error("the plugin data service does not answer")
        self.entries.pop((scope, key), None)

    def items(self):
        return json.loads(self.entries.get(("run", "items"), "[]"))


def broker_error(message):
    e = Exception(message)
    e.message = message
    return e


def test_the_vm_is_a_chip_on_its_runs_session_while_it_exists(make):
    """DATA-09: the run's entry items, put whole while the VM exists, removed with it."""
    data = Data()
    b = make(data=data)
    assert data.entries == {}
    b.up()
    [mine] = data.items()
    assert mine == {"run_id": "abc123", "ref": "VM", "icon": "vm",
                    "title": f"VM sandbox-vm-abc123: n2-standard-4 in {b.zone}",
                    "url": f"https://console.cloud.google.com/compute/instancesDetail/zones/{b.zone}/instances/"
                           f"sandbox-vm-abc123?project={fake.PROJECT}"}
    b.down("asked to")
    assert data.entries == {}


def test_a_vm_google_deleted_is_no_chip_any_more(make, gce):
    data = Data()
    b = make(data=data)
    b.up()
    gce.instances.clear()
    b.probe = None
    b.clock.now += broker.PROBE_EVERY
    b.tick()
    assert data.items() == []


def test_a_plugin_data_service_that_refuses_is_logged_and_the_vm_kept(make, capsys):
    b = make(data=Data(fails=True))
    b.up()
    assert b.vm and "publishing the VM to the web UI failed: the plugin data service does not answer" in capsys.readouterr().err


def test_the_broker_says_that_its_run_has_one(make, capsys):
    """VM-72, VM-83: to the source, which shows no chip of a run without a broker, the run's entry broker.json; to the brokers of
    other runs the plugin's own entry brokers/<RUN_ID>. No process ID is in either (it means nothing across machines)."""
    data = Data()
    make(data=data).announce()
    assert set(data.entries) == {("run", "broker.json"), ("plugin", "brokers/abc123")}
    assert not any(str(os.getpid()) in said for said in data.entries.values())
    make(data=Data(fails=True)).announce()
    assert "announcing the broker to the web UI failed: the plugin data service does not answer" in capsys.readouterr().err
    make().announce()  # no service: nothing to say


def test_without_the_plugin_data_service_nothing_is_published(make, tmp_path):
    b = make()
    b.up()
    assert not list(tmp_path.glob("**/*.json"))


# --- the run's start ------------------------------------------------------------------------

def test_a_resumed_run_keeps_its_vm_while_its_keys_are_still_there(make, gce, tmp_path):
    make().up()
    again = make()
    again.resume()
    assert again.vm and again.vm["name"] == "sandbox-vm-abc123" and gce.instances
    assert again.vm["deletedBy"] == "2026-12-03T15:00:00+00:00"


def test_a_resumed_run_finds_its_vm_in_whichever_zone_it_is(make, gce):
    gce.full_zones = {f"{fake.REGION}-a", f"{fake.REGION}-b"}
    make().up()
    again = make()
    again.resume()
    assert again.vm["zone"] == f"{fake.REGION}-c"
    again.down("asked to")
    assert gce.instances == {}


def test_a_vm_left_from_before_without_its_keys_is_deleted(make, gce, tmp_path):
    make().up()
    for name in ("agent_ed25519", "broker_ed25519"):
        (tmp_path / "abc123" / name).unlink()
    again = make()
    again.resume()
    assert again.vm is None and gce.instances == {}


class Runs(Data):
    """The plugin data service with the runs of `open_` ({RUN_ID: whether it is open}), those of `said` having said that they have
    a broker."""

    def __init__(self, open_, said):
        super().__init__()
        self.open = {f"{run}-0a0b0c0d": is_open for run, is_open in open_.items()}
        self.entries = {("plugin", f"brokers/{run}"): "" for run in said}

    def runs(self):
        return dict(self.open)

    def list(self, scope, prefix=None, run=None):
        return [key for of, key in self.entries if of == scope and key.startswith(prefix or "")]


def test_VM_83_sweep_deletes_this_hosts_vms_whose_run_has_no_broker(make, gce):
    """A run has a broker while it has said so and is open: one that is closed (killed, the host restarted) though it said so has
    none, nor has an open one that said nothing, or that the service knows nothing of. Another host's VM is not this one's."""
    for run in ("live00", "closed", "silent", "unknown", "abc123"):
        make(run_id=run).up()
    gce.instances["other-host"] = {**gce.instances["sandbox-vm-closed"], "name": "other-host",
                                   "labels": {"claude-sandbox-run": "x", "claude-sandbox-host": "elsewhere"}}
    data = Runs({"live00": True, "closed": False, "silent": True, "abc123": True}, ["live00", "closed", "unknown"])
    assert make(data=data).brokers() == {"live00"}
    make(data=data).sweep()
    assert sorted(gce.instances) == ["other-host", "sandbox-vm-abc123", "sandbox-vm-live00"]


def test_a_plugin_data_service_that_does_not_say_which_runs_have_a_broker_has_no_vm_swept(make, gce, monkeypatch):
    make(run_id="other0").up()
    data = Runs({}, [])
    monkeypatch.setattr(data, "runs", lambda: (_ for _ in ()).throw(broker_error("the plugin data service does not answer")))
    with pytest.raises(Exception, match="does not answer"):
        make(data=data).sweep()
    assert list(gce.instances) == ["sandbox-vm-other0"]


# --- the socket's other ops and the keys ----------------------------------------------------

def test_keys_are_made_once_and_kept_where_the_broker_keeps_them(tmp_path):
    """SEC-73: a key is the run's entry (Entries; here Files), made where there is none, kept after."""
    keep = Files(tmp_path / "keep")
    first, made = broker.ed25519_pair(keep, "k", "agent")
    again, made_again = broker.ed25519_pair(keep, "k", "agent")
    assert first == again and made and not made_again and first.startswith("ssh-ed25519 ")
    assert "PRIVATE KEY" in keep.get("k") and stat.S_IMODE((tmp_path / "keep/k").stat().st_mode) == 0o600


class KeptEntries:
    """The plugin data service as Entries asks it: what it holds of the run, and each change asked for."""

    def __init__(self, **held):
        self.held, self.changed = held, []

    def get(self, scope, key):
        assert scope == "run"
        return self.held.get(key)

    def put(self, scope, key, data):
        self.changed.append(("put", scope, key))
        self.held[key] = data

    def remove(self, scope, key):
        self.changed.append(("remove", scope, key))
        self.held.pop(key, None)


def test_SEC_73_entries_are_the_runs_in_the_plugin_data_service():
    service = KeptEntries(known_hosts="text")
    keep = broker.Entries(service)
    assert keep.get("known_hosts") == "text" and keep.get("broker_ed25519") is None
    keep.put("agent_ed25519", "pem")
    keep.remove("agent_ed25519")
    assert service.changed == [("put", "run", "agent_ed25519"), ("remove", "run", "agent_ed25519")] and service.held == {"known_hosts": "text"}


def test_SEC_73_ssh_is_handed_a_file_of_what_an_entry_holds_as_it_is_now_the_users_alone_and_gone_with_the_broker():
    """ssh takes paths alone: under /tmp, which is its container's own; put whole, so that an ssh that has it open reads what it opened."""
    service = KeptEntries(broker_ed25519="the key", known_hosts="one")
    keep = broker.Entries(service)
    folder = keep.folder.name
    before = os.umask(0)
    try:
        key, hosts = keep.path("broker_ed25519"), keep.path("known_hosts")
    finally:
        os.umask(before)
    assert os.path.dirname(folder) == "/tmp" and (key, hosts) == (f"{folder}/broker_ed25519", f"{folder}/known_hosts")
    assert [stat.S_IMODE(os.stat(p).st_mode) for p in (folder, key, hosts)] == [0o700, 0o600, 0o600]
    with open(hosts) as reading:
        service.held["known_hosts"] = "one\ntwo"
        assert keep.path("known_hosts") == hosts and reading.read() == "one"
    with open(key) as k, open(hosts) as h:
        assert (k.read(), h.read()) == ("the key", "one\ntwo") and sorted(os.listdir(folder)) == ["broker_ed25519", "known_hosts"]
    assert keep.path("agent_ed25519") is None and service.changed == []  # no entry, no file
    keep.folder.cleanup()
    assert not os.path.exists(folder)


def test_VM_73_key_hands_over_nothing_without_a_vm(make):
    assert make().handle({"op": "key"})["error"] == "request"


def test_VM_73_each_vm_gets_a_new_agent_key_which_its_startup_script_authorizes(make, gce):
    b = make()
    b.up()
    first = b.handle({"op": "key"})["key"]
    first_pub = b.agent_pub
    assert first_pub in b.startup_script()
    b.down("asked to")
    b.up()
    assert b.handle({"op": "key"})["key"] != first and b.agent_pub != first_pub
    script = {i["key"]: i["value"] for i in gce.instances["sandbox-vm-abc123"]["metadata"]["items"]}["startup-script"]
    assert b.agent_pub.split()[1] in script and first_pub.split()[1] not in script


class Service:
    """The credentials service as the broker reaches it (as the run's gcp-vm plugin): what it holds."""

    def __init__(self, fails=False):
        self.held, self.fails = {}, fails

    def put(self, name, data):
        if self.fails:
            raise RuntimeError("the credentials service does not answer")
        self.held[name] = data

    def remove(self, name):
        self.held.pop(name, None)


def test_VM_73_the_agents_key_is_put_with_the_credentials_service_while_the_vm_exists(make):
    service = Service()
    b = make(credentials=service)
    assert service.held == {}
    b.up()
    assert service.held == {"gcp-vm-agent-key": b.handle({"op": "key"})["key"]}
    b.down("asked to")
    assert service.held == {}


def test_VM_73_a_credentials_service_that_refuses_is_logged_and_the_vm_kept(make, capsys):
    b = make(credentials=Service(fails=True))
    b.up()
    assert b.vm and "handing over the agent's key failed: the credentials service does not answer" in capsys.readouterr().err


def test_a_broker_that_was_handed_no_token_or_no_secret_says_so_and_ends(monkeypatch, capsys):
    monkeypatch.delenv("SANDBOX_HANDED", raising=False)
    for token in ("", "plugin:gcp-vm@abc123.mac"):
        monkeypatch.setenv("SANDBOX_SERVICE_TOKEN", token)
        assert broker.main(["--port", "0", "--run-id", "abc123", "--project", "p", "--region", "r"]) == 2
        assert "no token or no secret" in capsys.readouterr().err


@pytest.mark.parametrize("error, over", [(None, False), (broker.Error("refused", "its run is not open"), True), (broker.Error("failed", "not now"), False)])
def test_VM_81_the_run_is_over_once_the_service_refuses_and_not_where_it_is_away(error, over):
    class Data:
        def runs(self):
            if error is not None:
                raise error
            return {}
    assert broker.closed(Data()) is over


def test_VM_81_as_the_run_ends_the_vms_deletion_is_sent_before_any_service_is_told(make, gce):
    """They may be gone by then, and each is waited for; the broker has 30 s."""
    left = []

    class Late(Service):
        def remove(self, name):
            left.append(list(gce.instances))
    b = make(credentials=Late())
    b.up()
    left.clear()
    b.down("the run ended", wait=False)
    assert left == [[]] and b.vm is None


def test_key_hands_over_the_agents_key_never_the_brokers(make, tmp_path):
    b = make()
    b.up()
    key = b.handle({"op": "key"})["key"]
    assert key == (tmp_path / "abc123" / "agent_ed25519").read_text()
    assert key != (tmp_path / "abc123" / "broker_ed25519").read_text()


def test_an_unknown_op_is_refused(make):
    assert make().handle({"op": "rm"}) == {"error": "request", "message": "unknown op 'rm'"}


def test_a_google_error_is_an_answer_not_a_crash(make, gce):
    b = make()
    b.compute.get = lambda *a, **k: (_ for _ in ()).throw(broker.GceError("forbidden", "no permission", 403))
    assert b.handle({"op": "quota"}) == {"error": "gce", "message": "no permission"}


SECRET = "5" * 64


@pytest.fixture
def serving(monkeypatch):
    """serving(broker): its server, on a port of this machine's loopback: ask(line, more=b"") a connection, what was sent on it: the file of its answer."""
    servers = []

    def start(b):
        monkeypatch.setattr(broker.Server, "server_bind", lambda self: (self.socket.bind(("127.0.0.1", 0)), setattr(self, "server_address", self.socket.getsockname()))[0])
        server = broker.serve(b, 0, SECRET)
        servers.append(server)
        threading.Thread(target=server.serve_forever, daemon=True).start()

        def ask(line):
            c = socket.create_connection(server.server_address, 10)
            c.sendall(line if isinstance(line, bytes) else json.dumps(line).encode() + b"\n")
            return c
        return ask
    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize("first", [{"op": "down"}, {"op": "down", "secret": None}, {"op": "down", "secret": ""}, {"op": "down", "secret": SECRET[:-1]}, {"op": "down", "secret": SECRET + "5"},
                                   {"op": "down", "secret": "\u00e9"}, {"op": "down", "secret": 5}, [SECRET], b"no JSON\n", b"\xff\n", b"[" * 60000 + b"\n", b"\n"])
def test_SEC_115_a_request_without_the_secret_is_ended_unanswered_and_carried_out_not(make, gce, serving, first):
    b = make()
    b.up()
    with serving(b)(first) as c:
        c.settimeout(10)
        try:
            said = c.recv(100)
        except ConnectionResetError:
            said = b""
    assert said == b"" and gce.instances and b.vm


def test_SEC_115_one_that_sends_nothing_is_not_waited_for_for_good(make, serving, monkeypatch):
    monkeypatch.setattr(broker, "FIRST", 0.2)
    with serving(make())(b"") as c:
        c.settimeout(10)
        assert c.recv(1) == b""


def test_ssh_on_its_port_relays_to_the_vm_and_counts_the_connection(make, serving):
    """Its port: `ssh` answers ok and then relays bytes both ways; the connection counts while open."""
    vm = socket.create_server(("127.0.0.1", 0))
    port = vm.getsockname()[1]

    def echo():
        conn, _ = vm.accept()
        while data := conn.recv(1024):
            conn.sendall(data.upper())
        conn.close()
    threading.Thread(target=echo, daemon=True).start()
    b = make(ssh_port=port)
    ask = serving(b)
    try:
        with ask({"op": "ssh", "secret": SECRET}) as c:
            assert json.loads(c.makefile("rb").readline()) == {"error": "no-vm", "message": "this sandbox has no VM: run `vm up` first"}
        b.up()
        with ask({"op": "ssh", "secret": SECRET}) as c:
            f = c.makefile("rb")
            assert json.loads(f.readline()) == {"ok": True}
            c.sendall(b"hello")
            assert c.recv(5) == b"HELLO"
            assert b.describe()["connections"] == 1
            f.close()  # its reference holds the socket open
        for _ in range(100):
            if b.connections == 0:
                break
            threading.Event().wait(0.02)
        assert b.connections == 0
    finally:
        vm.close()


def test_relay_passes_a_half_close_on_and_still_carries_the_reply():
    """The client's input ends (`ssh vm cmd < file`): the VM must still be able to answer."""
    client, client_end = socket.socketpair()
    vm_end, vm = socket.socketpair()
    t = threading.Thread(target=broker.relay, args=(client_end, vm_end), daemon=True)
    t.start()
    client.sendall(b"input")
    client.shutdown(socket.SHUT_WR)
    assert vm.recv(5) == b"input" and vm.recv(1) == b""  # the VM sees the end of input
    vm.sendall(b"reply")
    vm.close()
    assert client.recv(5) == b"reply"
    t.join(5)
    assert not t.is_alive()


# --- SEC-69: the VM may not carry the broker's identity ------------------------------------

def test_up_refuses_a_vm_carrying_the_brokers_own_account_before_listing_zones(make, gce):
    b = make(vm_service_account="VMS@p.iam.gserviceaccount.com", service_account="vms@p.iam.gserviceaccount.com")
    answer = b.up()
    assert answer["error"] == "gce" and "may not carry the broker's identity" in answer["message"]
    assert gce.calls == [] and b.vm is None


def test_a_run_that_has_its_vm_gets_it_whatever_vm_auth_is(make, gce):
    make().up()
    again = make(vm_service_account="vms@p.iam.gserviceaccount.com", service_account="vms@p.iam.gserviceaccount.com")
    again.resume()
    assert again.up()["vm"]["name"] == "sandbox-vm-abc123"


# --- SEC-70..SEC-72: the VM's host keys ------------------------------------------------------

def test_up_turns_guest_attributes_on_and_learns_the_host_keys_before_logging_in(make, gce, tmp_path):
    gce.hostkeys = ["ssh-ed25519 AAAAed", "ecdsa-sha2-nistp256 AAAAec"]
    b = make(ssh_port=2222)
    logins = []

    def ssh(ip, command):
        logins.append((ip, b.hostkeys[:], (tmp_path / "abc123" / "known_hosts").read_text()))
        return ""
    b.ssh = ssh
    b.up()
    meta = {i["key"]: i["value"] for i in gce.instances["sandbox-vm-abc123"]["metadata"]["items"]}
    assert meta["enable-guest-attributes"] == "TRUE"
    assert ("GET", "/projects/p/zones/europe-west4-a/instances/sandbox-vm-abc123/getGuestAttributes") in gce.calls
    ip, keys, known = logins[0]
    assert ip == "127.0.0.1" and keys == ["ssh-ed25519 AAAAed", "ecdsa-sha2-nistp256 AAAAec"]
    assert [line.split()[1:] for line in known.splitlines()] == [k.split() for k in keys]
    assert all(hashed_name_is(line.split()[0], "[127.0.0.1]:2222") for line in known.splitlines())
    assert stat.S_IMODE((tmp_path / "abc123" / "known_hosts").stat().st_mode) == 0o600
    assert b.handle({"op": "hostkeys"}) == {"hostkeys": ["ssh-ed25519 AAAAed", "ecdsa-sha2-nistp256 AAAAec"]}


def test_the_host_keys_are_read_again_after_the_first_appears_so_all_types_are_learnt(make, gce):
    """#397: the guest agent publishes the key types one by one."""
    gce.hostkeys = ["ssh-ed25519 AAAAed"]
    b = make()
    sleeps = []
    broker.time.sleep = lambda s: (sleeps.append(s), gce.hostkeys.append("ecdsa-sha2-nistp256 AAAAec")
                                   if s == broker.HOSTKEYS_SETTLE else None)
    b.up()
    assert broker.HOSTKEYS_SETTLE in sleeps
    assert b.hostkeys == ["ssh-ed25519 AAAAed", "ecdsa-sha2-nistp256 AAAAec"]


def hashed_name_is(field: str, host: str) -> bool:
    """A known_hosts name hashed as `ssh-keygen -H` writes it (|1|salt|HMAC-SHA1(salt, host)) names host."""
    salt, digest = (base64.b64decode(x) for x in field.removeprefix("|1|").split("|"))
    return field.startswith("|1|") and hmac.new(salt, host.encode(), hashlib.sha1).digest() == digest


def test_on_port_22_the_known_hosts_name_the_address_alone(make, tmp_path):
    make().up()
    [line] = (tmp_path / "abc123" / "known_hosts").read_text().splitlines()
    assert hashed_name_is(line.split()[0], "127.0.0.1") and line.split(" ", 1)[1] == fake.GceState().hostkeys[0]


def test_host_keys_never_published_delete_the_vm_within_five_minutes(make, gce, tmp_path):
    gce.hostkeys = []
    b = make()
    real = b.compute.get

    def later(path, **query):
        b.clock.now += 100
        return real(path, **query)
    b.compute.get = later
    answer = b.up()
    assert answer["error"] == "gce" and "published no SSH host keys" in answer["message"]
    assert gce.instances == {} and b.vm is None and not (tmp_path / "abc123" / "known_hosts").exists()


def test_another_host_key_at_the_first_login_deletes_the_vm(make, gce, tmp_path):
    b = make()

    def refused(ip, command):
        raise broker.HostKeyError("sandbox-vm-abc123 presented an SSH host key it did not publish")
    b.ssh = refused
    answer = b.up()
    assert answer == {"error": "gce", "message": "sandbox-vm-abc123 presented an SSH host key it did not publish"}
    assert gce.instances == {} and b.vm is None and b.hostkeys == []
    assert not (tmp_path / "abc123" / "known_hosts").exists()


def test_without_a_vm_there_are_no_host_keys(make, gce, tmp_path):
    b = make()
    assert b.handle({"op": "hostkeys"}) == {"hostkeys": []}
    b.up()
    b.down("asked to")
    assert b.handle({"op": "hostkeys"}) == {"hostkeys": []} and not (tmp_path / "abc123" / "known_hosts").exists()


@pytest.fixture
def ran(make, monkeypatch):
    """The broker's real ssh(), its subprocess.run stood in for: (broker, the argv it ran, set(result))."""
    b = make()
    del b.ssh
    seen, result = [], {"code": 0, "out": "1\n", "err": ""}

    def run(argv, **kw):
        seen.append(argv)
        return subprocess.CompletedProcess(argv, result["code"], result["out"], result["err"])
    monkeypatch.setattr(broker.subprocess, "run", run)
    return b, seen, result


def test_the_brokers_ssh_takes_the_learnt_host_keys_alone(ran):
    b, seen, _ = ran
    assert b.ssh("10.0.0.1", "true") == "1\n"
    argv = seen[0]
    options = [argv[i + 1] for i, a in enumerate(argv) if a == "-o"]
    assert "StrictHostKeyChecking=yes" in options and f"UserKnownHostsFile={b.known_hosts}" in options
    assert "GlobalKnownHostsFile=/dev/null" in options
    assert not any(o.startswith("StrictHostKeyChecking=no") or o == "UserKnownHostsFile=/dev/null" for o in options)


def test_the_brokers_ssh_raises_on_another_host_key_and_is_none_on_other_failures(ran):
    b, _, result = ran
    result.update(code=255, out="", err="ssh: connect to host 10.0.0.1 port 22: Connection refused\n")
    assert b.ssh("10.0.0.1", "true") is None
    result.update(err="@@@ WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED! @@@\nHost key verification failed.\n")
    with pytest.raises(broker.HostKeyError, match="host key it did not publish"):
        b.ssh("10.0.0.1", "true")


def test_the_idle_watch_counts_a_vm_with_another_host_key_as_idle(make):
    b = make()
    b.up()

    def refused(ip, command):
        raise broker.HostKeyError("another host key")
    b.ssh = refused
    assert b.agent_busy() is False


# --- VM-84: a resumed run's VM and its host keys ---------------------------------------------

def test_a_resumed_run_keeps_its_vm_and_host_keys(make, gce, tmp_path):
    make().up()
    again = make()
    again.resume()
    assert again.vm and again.hostkeys == fake.GceState().hostkeys
    assert again.handle({"op": "hostkeys"}) == {"hostkeys": fake.GceState().hostkeys}


def test_a_resumed_runs_vm_without_its_host_keys_is_deleted(make, gce, tmp_path):
    make().up()
    (tmp_path / "abc123" / "known_hosts").unlink()
    again = make()
    again.resume()
    assert again.vm is None and gce.instances == {}


# --- VM-120: a delete that fails on `vm down` ------------------------------------------------

def test_down_whose_delete_is_refused_keeps_the_vm_and_names_googles_error(make, gce):
    b = make()
    b.up()
    real = b.compute.call

    def refuse(method, path, body=None, query=None):
        if method == "DELETE":
            raise broker.GceError("forbidden", "Required 'compute.instances.delete' permission", 403)
        return real(method, path, body, query)
    b.compute.call = refuse
    answer = b.handle({"op": "down"})
    assert answer["error"] == "gce" and "Required 'compute.instances.delete' permission" in answer["message"]
    assert b.vm and b.handle({"op": "hostkeys"})["hostkeys"] and gce.instances


def test_down_whose_delete_operation_fails_keeps_the_vm(make, gce):
    b = make()
    b.up()
    real = b.compute.wait

    def failed(op, zone):
        if op["name"].startswith("delete-"):
            op = {**op, "error": {"errors": [{"code": "RESOURCE_IN_USE", "message": "RESOURCE_IN_USE: in use"}]}}
        return real(op, zone)
    b.compute.wait = failed
    answer = b.handle({"op": "down"})
    assert answer["error"] == "gce" and "RESOURCE_IN_USE: in use" in answer["message"] and b.vm


def test_down_of_a_vm_already_gone_is_done(make, gce):
    b = make()
    b.up()
    gce.instances.clear()
    assert b.handle({"op": "down"}) == {"vm": None} and b.vm is None


# --- VM-121: Compute Engine out of reach -----------------------------------------------------

def test_compute_engine_out_of_reach_is_a_gce_error(short_tmp):
    s = socket.create_server(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()  # nothing listens there now
    compute = broker.Compute("p", lambda: "t", f"http://127.0.0.1:{port}/compute/v1")
    with pytest.raises(broker.GceError) as e:
        compute.get("zones")
    assert e.value.reason == "unreachable" and "Compute Engine is not reachable" in e.value.message


class SlowDelete(fake.GceState):
    """A delete whose operation's first `wait` Google holds past the client's time-out."""

    def __init__(self):
        super().__init__()
        self.waits = 0

    def answer(self, method, path, body, query):
        if method == "POST" and "/operations/delete-" in path:
            self.waits += 1
            if self.waits == 1:
                threading.Event().wait(1.0)  # time.sleep is stubbed by make
            return 200, {"name": path.split("/")[-2], "status": "DONE"}
        status, out = super().answer(method, path, body, query)
        if method == "DELETE" and status == 200:
            out = {**out, "status": "RUNNING"}
        return status, out


def test_down_whose_delete_outlasts_a_wait_call_waits_on_and_is_done(make, monkeypatch):
    """VM-64, not VM-120: Google holds `operations/wait` up to 2 minutes, past the client's time-out:
    the delete is slow, not failed."""
    monkeypatch.setattr(broker, "TIMEOUT", 0.3)
    slow = SlowDelete()
    server = fake.Server(slow)
    try:
        b = make()
        b.compute = fake.InMemory(slow, broker.GceError)
        b.up()
        b.compute = broker.Compute(fake.PROJECT, lambda: "fake-token", server.url)
        assert b.handle({"op": "down"}) == {"vm": None}
        assert b.vm is None and slow.instances == {} and slow.waits == 2
    finally:
        server.shutdown()


def test_wait_gives_up_after_ready_timeout_of_unanswered_waits(monkeypatch):
    """#397: a `wait` that never answers does not hold the broker's lock for ever."""
    now = [0.0]
    monkeypatch.setattr(broker.time, "monotonic", lambda: now[0])
    compute = broker.Compute("p", lambda: "t")

    def call(*a, **k):
        now[0] += 120
        raise broker.GceError("timeout", "no answer")
    compute.call = call
    with pytest.raises(broker.GceError) as e:
        compute.wait({"name": "op1", "status": "RUNNING"}, "z")
    assert e.value.reason == "timeout" and "not done in 300s" in str(e.value) and now[0] <= 480


def test_a_call_without_an_answer_in_time_is_a_timeout(monkeypatch):
    monkeypatch.setattr(broker, "TIMEOUT", 0.2)
    s = socket.create_server(("127.0.0.1", 0))  # listens, never answers
    try:
        compute = broker.Compute("p", lambda: "t", f"http://127.0.0.1:{s.getsockname()[1]}/compute/v1")
        with pytest.raises(broker.GceError) as e:
            compute.get("zones")
        assert e.value.reason == "timeout"
    finally:
        s.close()


# --- its log (VM-106, LOG-15, LOG-34..LOG-36) -------------------------------------------------------

STAMPED = r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d (ERROR|WARNING|INFO|DEBUG) gcp-vm: (.*)$"


class Appended:
    """The plugin data service's append, as the broker's log uses it."""

    def __init__(self, fails=False):
        self.lines, self.fails = [], fails

    def append(self, scope, key, line):
        if self.fails:
            raise OSError("the plugin data service does not answer")
        self.lines.append((scope, key, line))


def test_the_brokers_log_is_broker_log_in_the_diagnostics_format_debug_only_where_asked(monkeypatch, capsys):
    """LOG-15 (LOG-10, LOG-12): each line appended to the run's entry broker.log stamped, its level
    and gcp-vm; debug only with CLAUDE_SANDBOX_LOG=debug; the service gone, its standard error."""
    import re
    log, data = broker.BrokerLog(), Appended()
    log.to.append(data)
    monkeypatch.delenv("CLAUDE_SANDBOX_LOG", raising=False)
    log.info("created it")
    log.debug("not written")
    monkeypatch.setenv("CLAUDE_SANDBOX_LOG", "debug")
    log.debug("written")
    assert [(s, k) for s, k, _ in data.lines] == [("run", "broker.log")] * 2
    found = [re.match(STAMPED, line.rstrip("\n")).groups() for _, _, line in data.lines]
    assert found == [("INFO", "created it"), ("DEBUG", "written")]
    data.fails = True
    log.warning("the service is gone")
    assert "WARNING gcp-vm: the service is gone" in capsys.readouterr().err


def test_a_watch_that_fails_the_same_way_again_warns_once_and_says_when_it_works_again(monkeypatch):
    """LOG-34..LOG-36: the idle watch's beat failing the same way warns once, then debug; working
    again, one info line saying how long it failed."""
    data = Appended()
    monkeypatch.setattr(broker, "log", broker.BrokerLog())
    broker.log.to.append(data)
    monkeypatch.setattr(broker, "_failing", {})
    monkeypatch.delenv("CLAUDE_SANDBOX_LOG", raising=False)
    failing = [True]

    def tick():
        if failing[0]:
            raise OSError("no route")
    for _ in range(3):
        broker._quietly(tick)
    failing[0] = False
    broker._quietly(tick)
    broker._quietly(tick)
    said = [line.split(" gcp-vm: ", 1)[1].rstrip("\n") for _, _, line in data.lines]
    assert said == ["the idle watch's tick failed: no route; tried again at its next beat",
                    "the idle watch's tick succeeded after failing for 0 s"], said
