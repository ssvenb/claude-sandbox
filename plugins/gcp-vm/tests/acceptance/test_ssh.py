"""gcp-vm's SSH into the VM (REQUIREMENTS.md › Plugins › gcp-vm › SSH; SECURITY.md › Plugins › gcp-vm:
SEC-70..SEC-72): the VM's host keys the broker learns from its guest attributes, the broker's logins
and the agent's `ssh vm` that take those alone, and `vm proxy`.

The VM's SSH is fake_ssh.py's: it takes a host key as OpenSSH would, from the options and known-hosts
files (or KnownHostsCommand) the client is given."""
import os
import stat
import socket
import subprocess
import time

from cryptography.hazmat.primitives import serialization
from support.harness import load

fake = load("plugins/gcp-vm/tests/fake_gce.py")
NAME = "sandbox-vm-abc123"


def metadata(inst) -> dict:
    return {i["key"]: i["value"] for i in inst["metadata"]["items"]}


def guest_attribute_calls(gcp):
    return [(t, q) for t, m, p, q in gcp.gce.timed if p.endswith(f"/instances/{NAME}/getGuestAttributes")]


# --- SEC-70: the host keys, learnt from the guest attributes ------------------------------------

def test_SEC_70_up_turns_the_vms_guest_attributes_on(gcp):
    """SEC-70: the guest agent publishes host keys only where the VM's metadata enable-guest-attributes is TRUE."""
    gcp.start()
    assert gcp.vm("up").returncode == 0
    meta = metadata(gcp.gce.instances[NAME])
    assert str(meta.get("enable-guest-attributes", "")).upper() == "TRUE", meta.keys()


def test_SEC_70_up_learns_the_host_keys_from_the_guest_attributes_before_any_ssh_login(gcp):
    """SEC-70: the guest attributes under hostkeys/ are read before the broker's first SSH login, and
    every login of the broker's checks the VM's host key against them."""
    gcp.start()
    up = gcp.vm("up")
    assert up.returncode == 0, up.stderr
    asked = guest_attribute_calls(gcp)
    assert asked, "the broker never read the VM's guest attributes"
    assert all(q.get("queryPath", q.get("variableKey", "")).startswith("hostkeys/") for _, q in asked), asked
    logins = gcp.logins()
    assert logins, "the broker never logged in to the VM"
    first_answered = min(t for t, q in asked)
    assert first_answered < logins[0]["t"], "the broker logged in before it read the host keys"
    assert all(login.get("checked") for login in logins), logins


def test_SEC_70_SEC_73_the_learnt_host_keys_are_kept_as_the_runs_entries_of_the_plugin_data_service(gcp):
    """SEC-70, SEC-73: the VM's host keys, once learnt, are among the run's entries of the plugin data service."""
    gcp.start()
    assert gcp.vm("up").returncode == 0
    blob = gcp.gce.hostkeys[0].split()[1]
    entries = gcp.entries()
    assert any(blob in str(data) for data in entries.values()), \
        f"SEC-73: the VM's host key is not among the run's entries of the plugin data service: {sorted(entries)}"


# --- SEC-71: the broker's logins and `ssh vm` take those keys alone -----------------------------

def test_SEC_71_the_brokers_logins_refuse_a_vm_presenting_another_host_key(gcp):
    """SEC-71: once the VM is up, a VM presenting another host key gets no login of the broker's (the
    idle watch's): the broker's ssh refuses it."""
    gcp.start()
    assert gcp.vm("up").returncode == 0
    seen = len(gcp.logins())
    gcp.present(gcp.public_key())
    gcp.probe(3)  # were it taken, it would find the agent's processes
    gcp.later(61)
    assert gcp.until(lambda: len(gcp.logins()) > seen, 30), "the broker made no login after a minute"
    after = gcp.logins()[seen:]
    assert all(login.get("refused") for login in after), after


def test_SEC_71_the_agents_ssh_vm_takes_the_vms_host_key_alone(gcp):
    """SEC-71: after `vm up`, the agent's `ssh vm` (as agent-init.sh set it up) takes the host key the
    broker learnt and refuses any other."""
    gcp.start()
    assert gcp.agent_init().code == 0
    assert gcp.vm("up").returncode == 0
    ok, why = gcp.agent_trusts(gcp.gce.hostkeys[0])
    assert ok, why
    ok, why = gcp.agent_trusts(gcp.public_key())
    assert not ok, f"`ssh vm` would take a host key the broker never learnt: {why}"


def test_SEC_71_a_new_vm_is_trusted_by_its_own_host_keys_not_the_last_ones(gcp):
    """SEC-71: after `vm down` and a new `vm up`, `ssh vm` takes the new VM's host key, not the old one's."""
    gcp.start()
    assert gcp.agent_init().code == 0
    assert gcp.vm("up").returncode == 0
    old = gcp.gce.hostkeys[0]
    assert gcp.vm("down").returncode == 0
    gcp.gce.hostkeys = [gcp.public_key(), gcp.public_key("ecdsa")]
    gcp.present(gcp.gce.hostkeys[0])
    assert gcp.vm("up").returncode == 0
    ok, why = gcp.agent_trusts(gcp.gce.hostkeys[0])
    assert ok, why
    ok, why = gcp.agent_trusts(old)
    assert not ok, f"`ssh vm` would still take the deleted VM's host key: {why}"


# --- SEC-72: no host keys, or another key: no VM ------------------------------------------------

def test_SEC_72_host_keys_not_learnt_within_5_minutes_delete_the_vm_and_up_exits_1(gcp):
    """SEC-72: the guest agent publishes no host keys; 5 minutes on, the VM is deleted and `vm up` exits 1."""
    gcp.start()
    gcp.gce.publish_hostkeys = False
    up = gcp.vm_bg("up")
    gcp.until(lambda: guest_attribute_calls(gcp), 20)
    gcp.later(301)
    out, err = up.communicate(timeout=60)
    assert up.returncode == 1, (up.returncode, err)
    assert b"host key" in err.lower(), err
    assert gcp.gce.instances == {} and gcp.status() == {"vm": None}
    assert not [login for login in gcp.logins() if not login.get("refused")], "the broker logged in all the same"


def test_SEC_72_a_vm_presenting_another_host_key_at_the_first_login_is_deleted_and_up_exits_1(gcp):
    """SEC-72: the VM's SSH presents a host key that is not one of its guest attributes'."""
    gcp.start()
    gcp.present(gcp.public_key())
    up = gcp.vm("up", timeout=90)
    assert up.returncode == 1, (up.returncode, up.stderr)
    assert b"host key" in up.stderr.lower(), up.stderr
    assert gcp.gce.instances == {} and gcp.status() == {"vm": None}


# --- VM-55, VM-76, VM-125: `ssh vm` ------------------------------------------------------------

def run_startup_script(script: str, tmp) -> "os.PathLike":
    """The VM's startup script run against stand-ins for useradd and friends, in a scratch root."""
    root, bin_ = tmp / "root", tmp / "vm-bin"
    (root / "etc/sudoers.d").mkdir(parents=True)
    bin_.mkdir()
    for name, body in {
        "id": 'grep -q "^$2:" "$ROOT/passwd"',
        "useradd": 'u=${!#}; echo "$u:x:1000:1000::$ROOT/home/$u:/bin/bash" >>"$ROOT/passwd"; mkdir -p "$ROOT/home/$u"',
        "getent": 'grep "^$2:" "$ROOT/passwd"',
        "chown": "true", "chmod": 'command -p chmod "$@"',
    }.items():
        (bin_ / name).write_text(f"#!/bin/bash\n{body}\n")
        (bin_ / name).chmod(0o755)
    (root / "passwd").write_text("")
    env = {**os.environ, "ROOT": str(root), "PATH": f"{bin_}:{os.environ['PATH']}"}
    done = subprocess.run(["bash", "-c", script.replace("/etc/", f"{root}/etc/")], env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return root


def test_VM_55_ssh_vm_logs_in_as_agent_with_its_key_and_agent_has_sudo(gcp, tmp_path):
    """VM-55: `ssh vm` (and scp, rsync -e ssh, which read the same config) logs in as `agent` with the
    key the broker hands over (VM-73: in /run/credentials); the VM's startup script makes `agent` with that key and sudo."""
    stage = gcp.start()
    assert gcp.agent_init().code == 0
    assert gcp.vm("up").returncode == 0
    options: dict = {}
    home = str(gcp.agent_home)
    load("plugins/gcp-vm/tests/acceptance/fake_ssh.py").read_config(f"{home}/.ssh/config", "vm", options, home)
    assert options.get("user") == "agent", options
    identity = options["identityfile"].replace("~", home, 1)
    assert identity.startswith("/run/credentials/"), identity  # VM-73
    mounts = [e.split(":", 3)[1:] for e in stage.spec.entries if e.startswith("mount:")]
    source = [src for mode, target, src in mounts if target == "/run/credentials" and mode == "ro"]
    assert source, mounts
    identity = source[0] + identity[len("/run/credentials"):]
    key = gcp.vm("key").stdout.decode()
    assert open(identity).read() == key and stat.S_IMODE(os.stat(identity).st_mode) == 0o600
    root = run_startup_script(metadata(gcp.gce.instances[NAME])["startup-script"], tmp_path)
    authorized = (root / "home/agent/.ssh/authorized_keys").read_text()
    public = serialization.load_ssh_private_key(key.encode(), password=None).public_key().public_bytes(
        serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH).decode()
    assert authorized.split()[:2] == public.split()[:2]
    sudoers = "".join(p.read_text() for p in (root / "etc/sudoers.d").iterdir())
    assert "agent ALL=(ALL) NOPASSWD:ALL" in sudoers


def test_VM_76_ssh_vm_goes_through_vm_proxy_to_the_vms_port_22(gcp):
    """VM-76: `ssh vm`'s ProxyCommand is `vm proxy`, which the broker relays over its socket to port 22."""
    gcp.start()
    assert gcp.agent_init().code == 0
    options: dict = {}
    home = str(gcp.agent_home)
    load("plugins/gcp-vm/tests/acceptance/fake_ssh.py").read_config(f"{home}/.ssh/config", "vm", options, home)
    assert options.get("proxycommand", "").endswith("bin/vm proxy"), options
    assert gcp.vm("up").returncode == 0
    relayed = gcp.vm("proxy", stdin=b"SSH-2.0-OpenSSH_9.2\r\n")
    assert relayed.returncode == 0 and relayed.stdout == b"SSH-2.0-OpenSSH_9.2\r\n"


def test_VM_125_proxy_without_a_vm_exits_1_saying_to_run_vm_up(gcp):
    """VM-125: no VM."""
    gcp.start()
    done = gcp.vm("proxy", stdin=b"SSH-2.0-x\r\n")
    assert done.returncode == 1 and b"vm up" in done.stderr, done.stderr


def test_VM_125_proxy_to_a_port_22_that_does_not_answer_exits_1_saying_so(gcp):
    """VM-125: the VM's port 22 does not answer."""
    gcp.start()
    assert gcp.vm("up").returncode == 0
    gcp.sshd.shutdown(socket.SHUT_RDWR)  # wakes its accept(), which would go on listening otherwise
    gcp.sshd.close()
    time.sleep(0.2)
    done = gcp.vm("proxy", stdin=b"SSH-2.0-x\r\n", timeout=90)
    assert done.returncode == 1 and b"answer" in done.stderr, done.stderr


def test_VM_77_the_vm_has_an_external_address_and_the_network_tag(gcp):
    """VM-77"""
    gcp.start()
    assert gcp.vm("up").returncode == 0
    body = gcp.gce.bodies[NAME]
    assert body["tags"] == {"items": ["claude-sandbox-vm"]}
    assert [c.get("type") for c in body["networkInterfaces"][0]["accessConfigs"]] == ["ONE_TO_ONE_NAT"]
