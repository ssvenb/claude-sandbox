"""The agent's SSH key for the VM (SECURITY.md › Plugins › gcp-vm › VM-73; › Security model › SEC-10):
made anew for each VM the broker creates, handed to the sandbox only in a file of its own in
/run/credentials (mounted read-only) from the VM's creation until its deletion, and the key `ssh vm`
logs in with; never written to the agent's ~/.ssh."""
from cryptography.hazmat.primitives import serialization
from support.harness import load
from support.plugins import credentials_of

NAME = "sandbox-vm-abc123"
fake_ssh = load("plugins/gcp-vm/tests/acceptance/fake_ssh.py")


def private_keys(stage) -> dict:
    """The SSH private keys among the run's credentials: {name: key}."""
    return {n: v for n, v in credentials_of(stage).items() if "PRIVATE KEY-----" in v}


def public_of(key: str) -> str:
    public = serialization.load_ssh_private_key(key.encode(), password=None).public_key().public_bytes(
        serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH).decode()
    return " ".join(public.split()[:2])


def startup_script(gcp) -> str:
    inst = gcp.gce.instances[NAME]
    return {i["key"]: i["value"] for i in inst["metadata"]["items"]}["startup-script"]


def agent_key(gcp, stage) -> str:
    """The agent's key in /run/credentials, once the VM is up (waited for up to 15 s)."""
    keys = gcp.until(lambda: private_keys(stage), 15)
    assert len(keys) == 1, f"VM-73: one agent key in /run/credentials, found {sorted(keys)}"
    return next(iter(keys.values()))


def test_VM_73_SEC_10_the_agents_key_is_in_run_credentials_and_is_the_vms_agent_key(gcp):
    """VM-73, SEC-10: after `vm up`, a file of its own in /run/credentials holds the agent's private
    key, whose public key the VM's startup script authorizes."""
    stage = gcp.start()
    assert gcp.vm("up").returncode == 0
    key = agent_key(gcp, stage)
    assert public_of(key) in startup_script(gcp)


def test_VM_73_before_a_vm_is_created_no_agent_key_is_handed_over(gcp):
    """VM-73: from the VM's creation: no VM, no key in /run/credentials and none from `vm key`."""
    stage = gcp.start()
    assert private_keys(stage) == {}
    done = gcp.vm("key")
    assert done.returncode != 0 or "PRIVATE KEY" not in done.stdout.decode(), \
        "VM-73: the agent's key is handed over before any VM exists"


def test_VM_73_each_vm_gets_a_new_agent_key_and_a_deleted_vms_key_is_gone(gcp):
    """VM-73: until its deletion: `vm down` takes the key out of /run/credentials; the next `vm up`
    makes a new one, which that VM's startup script authorizes and the old one's no longer."""
    stage = gcp.start()
    assert gcp.vm("up").returncode == 0
    first = agent_key(gcp, stage)
    assert gcp.vm("down").returncode == 0
    assert gcp.until(lambda: not private_keys(stage), 15), "VM-73: the deleted VM's key is still in /run/credentials"
    assert gcp.vm("up").returncode == 0
    second = agent_key(gcp, stage)
    assert public_of(second) != public_of(first), "VM-73: the second VM reuses the first's agent key"
    script = startup_script(gcp)
    assert public_of(second) in script and public_of(first) not in script


def test_VM_73_ssh_vm_logs_in_with_the_key_in_run_credentials_and_none_is_in_dot_ssh(gcp):
    """VM-73: `ssh vm`'s IdentityFile is the agent's key in /run/credentials; agent-init.sh writes no
    key to ~/.ssh (no ~/.ssh/gcp-vm)."""
    gcp.start()
    assert gcp.vm("up").returncode == 0
    assert gcp.agent_init().code == 0
    options: dict = {}
    home = str(gcp.agent_home)
    fake_ssh.read_config(f"{home}/.ssh/config", "vm", options, home)
    assert options.get("identityfile", "").startswith("/run/credentials/"), options.get("identityfile")
    assert not (gcp.agent_home / ".ssh/gcp-vm").exists(), "VM-73: the agent's key was written to ~/.ssh/gcp-vm"


def test_VM_73_the_agents_key_is_put_with_the_credentials_service_and_removed_with_it(gcp, sb):
    """VM-73: the broker hands the agent's key over through the credentials service (put_credential,
    CRED-02): /run/credentials is the run's directory in the credentials service's
    ($HOME/.local/state/claude-sandbox/credentials, CRED-01), where the key is from `vm up` and gone
    after `vm down` (remove_credential, CRED-03)."""
    from pathlib import Path
    stage = gcp.start()
    assert gcp.vm("up").returncode == 0
    agent_key(gcp, stage)
    sources = [Path(e.rsplit(":", 1)[1]) for e in stage.spec.entries if e.startswith("mount:ro:/run/credentials:")]
    service = Path(sb.env["HOME"]) / ".local/state/claude-sandbox/credentials"
    assert sources and all(service in s.parents for s in sources), \
        f"VM-73: /run/credentials is {sources}, not the run's directory in the credentials service's {service}"
    assert gcp.vm("down").returncode == 0
    assert gcp.until(lambda: not private_keys(stage), 15), "VM-73: the deleted VM's key is still there"
