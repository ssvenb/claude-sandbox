"""What the broker's identity needs (REQUIREMENTS.md › Plugins › gcp-vm › Setup and required permissions,
VM-89..VM-93), and the image's install (VM-99, VM-60)."""
import re
import subprocess

import pytest
from support.harness import REPO, load

fake = load("plugins/gcp-vm/tests/fake_gce.py")
NAME = "sandbox-vm-abc123"
R = fake.REGION


def listed_permissions() -> set[str]:
    """The permissions of VM-89's custom role (`gcloud iam roles create … --permissions`)."""
    text = (REPO / "plugins/gcp-vm/spec/REQUIREMENTS.md").read_text()
    block = text[text.index("gcloud iam roles create sandboxVmBroker"):]
    block = block[:block.index("gcloud projects add-iam-policy-binding")]
    return set(re.findall(r"compute\.[a-zA-Z]+\.[a-zA-Z]+", block.replace("\\\n", "")))


def needed(method: str, path: str, body: dict | None) -> set[str]:
    """The permissions Compute Engine checks for one call of the broker's."""
    rest = path.strip("/").split("/")[2:]
    if not rest:
        return {"compute.projects.get"}
    if rest[0] == "regions":
        return {"compute.regions.get"}
    if rest == ["zones"]:
        return {"compute.zones.list"}
    if rest[0] == "aggregated":
        return {"compute.instances.list"}
    if rest[2] == "machineTypes":
        return {"compute.machineTypes.get"}
    if rest[2] == "operations":
        return {"compute.zoneOperations.get"}
    if rest[2] == "instances" and len(rest) == 3 and method == "POST":
        got = {"compute.instances.create", "compute.disks.create", "compute.subnetworks.use",
               "compute.subnetworks.useExternalIp"}
        got |= {"compute.instances.setMetadata"} if body.get("metadata") else set()
        got |= {"compute.instances.setLabels"} if body.get("labels") else set()
        got |= {"compute.instances.setTags"} if body.get("tags") else set()
        got |= {"compute.instances.setServiceAccount"} if body.get("serviceAccounts") else set()
        return got
    if rest[2] == "instances" and len(rest) == 5 and rest[4] == "getGuestAttributes":
        return {"compute.instances.getGuestAttributes"}
    if rest[2] == "instances" and len(rest) == 4:
        return {"GET": {"compute.instances.get"}, "DELETE": {"compute.instances.delete", "compute.disks.delete"}}[method]
    return {f"unknown: {method} {path}"}


def test_VM_89_VM_90_the_broker_needs_no_permission_beyond_the_listed_and_reads_the_guest_attributes(gcp):
    """VM-89, VM-90: through up (with vmAuth), status, quota, the idle watch, down, a resumed run and the
    sweep, every call needs only the listed permissions; compute.instances.getGuestAttributes among
    them, for the VM's host keys (SEC-70)."""
    bodies = []
    real = gcp.gce.answer

    def recording(method, path, body, query):
        bodies.append((method, path, body))
        return real(method, path, body, query)
    gcp.gce.answer = recording
    gcp.start(GCP_VM_VM_AUTH="reader", GCP_VM_SERVICE_ACCOUNT_VM="reader@p.iam.gserviceaccount.com")
    assert gcp.vm("up").returncode == 0
    assert gcp.vm("status").returncode == 0 and gcp.vm("quota").returncode == 0
    gcp.ssh_down()
    gcp.later(61)
    gcp.until(lambda: sum(m == "GET" and p.endswith(f"/instances/{NAME}") for m, p, _ in bodies) > 1, 25)
    gcp.ssh_down(False)
    gcp.kill_broker()
    gcp.start(GCP_VM_VM_AUTH="reader", GCP_VM_SERVICE_ACCOUNT_VM="reader@p.iam.gserviceaccount.com")
    assert gcp.vm("down").returncode == 0
    allowed = listed_permissions()
    assert "compute.instances.getGuestAttributes" in allowed
    used = set().union(*(needed(m, p, b) for m, p, b in bodies))
    assert used - allowed == set(), used - allowed
    assert "compute.instances.getGuestAttributes" in used, "the broker never read the VM's guest attributes"


def test_VM_92_the_vm_and_its_boot_disk_are_named_sandbox_vm_run_id(gcp):
    """VM-92: every instance and disk the broker names is sandbox-vm-<RUN_ID>."""
    gcp.start()
    assert gcp.vm("up").returncode == 0
    assert gcp.vm("down").returncode == 0
    body = gcp.gce.bodies[NAME]
    assert body["name"] == NAME and body["disks"][0]["initializeParams"]["diskName"] == NAME
    for _, path in gcp.gce.calls:
        rest = path.strip("/").split("/")[2:]
        if len(rest) >= 4 and rest[2] in ("instances", "disks"):
            assert rest[3] == NAME, path


def test_VM_93_no_disk_type_nor_network_lookups(gcp):
    """VM-93: the disk type is a URL in the request; no compute.diskTypes.get nor compute.networks.use."""
    gcp.start()
    assert gcp.vm("up").returncode == 0
    body = gcp.gce.bodies[NAME]
    assert body["disks"][0]["initializeParams"]["diskType"] == f"zones/{R}-a/diskTypes/pd-balanced"
    assert not [p for _, p in gcp.gce.calls if "/diskTypes" in p or "/networks" in p]


@pytest.mark.parametrize("has_ssh", [False, True])
def test_VM_99_VM_60_install_puts_vm_on_path_and_an_ssh_client_where_the_image_has_none(tmp_path, has_ssh):
    """VM-99: openssh-client installed only where the image has no ssh; VM-60: `gcp` on the agent's PATH."""
    log = tmp_path / "log"
    for name in ["apt-get", "ln", "rm"] + (["ssh"] if has_ssh else []):
        (tmp_path / name).write_text(f'#!/bin/sh\necho "{name} $*" >>"{log}"\n')
        (tmp_path / name).chmod(0o755)
    done = subprocess.run(["/bin/sh", str(REPO / "plugins/gcp-vm/install.sh")], env={"PATH": str(tmp_path)},
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    calls = log.read_text().splitlines()
    assert "ln -sf /opt/plugins/gcp-vm/bin/gcp /usr/local/bin/gcp" in calls
    assert any(c.startswith("apt-get install") and "openssh-client" in c for c in calls) is not has_ssh
