"""The virtualization plugin's VMs, booted by KVM, in runs on the services' stack (kvm_host.py): REQUIREMENTS.md › Plugins › virtualization: VIRT-20, VIRT-21, VIRT-23, VIRT-24, VIRT-27 to VIRT-29, VIRT-31 to VIRT-37, VIRT-39, VIRT-40; SECURITY.md: SEC-154, SEC-156 to SEC-158. All of it needs a /dev/kvm that answers to root on the test's
host, a privileged container: where this machine has none, or may not open it (a sandbox under Sysbox), each test is skipped and says why. What goes without: test_stack_kvm.py and test_stack_kvm_runs.py; what takes minutes: test_stack_kvm_waits.py.

The project `own` has the plugin's own Debian 13 image; the agent's image is Debian's cloud image of the same release, booted by its own boot loader. The machine's settings are not the defaults, so that a VM is seen to go by them; `idleMinutes` is 1. Not here: `svm=off` on an AMD CPU unless this machine has one (SEC-156), and a QEMU that meets
its bound (SEC-154: lab/073)."""
import json
import re
import shlex

import pytest

from acceptance import stack_host
from acceptance.stack_host import Up, answering
from real.acceptance.stack import kvm_host
from real.acceptance.stack.kvm_host import agent, background, broker, kvm, project, settings, state, url, vm, vms, volume
from real.acceptance.stack.test_stack_runs import everywhere

DEBIAN = "https://cloud.debian.org/images/cloud/trixie/20261217-2695/debian-13-genericcloud-amd64-20261217-2695.qcow2"
SHA256 = "439392024a2d372cd83d32f115196f3eec70436ae98a5d3adbf3f9232b1b4369"
CPUS, MEMORY, DISK = 1, 2, 7  # of each VM: GiB
GIB = 1 << 30
BUILT = 1200


@pytest.fixture(scope="module")
def host():
    stack_host.needed()
    h = kvm_host.made(kvm=True, skip=pytest.skip)
    try:
        settings(h, cpus=CPUS, memoryGb=MEMORY, idleMinutes=1)
        project(h, "own", diskGb=DISK)
        yield h
    finally:
        h.close()


@pytest.fixture
def stack(host):
    up = Up(host)
    yield up
    if up.looked and host.installed.status == 0:
        answering(host)
        host.runs.end()


def started(stack):
    return stack.h.runs.start(project="own").up(BUILT)


def in_vm(stack, s, command: str, timeout: int = 120):
    return agent(stack, s, f"ssh kvm {shlex.quote(command)}", timeout=timeout)


def ok(stack, s, command: str) -> str:
    done = in_vm(stack, s, command)
    assert done.status == 0, f"VIRT-31: ssh kvm {command}: {done.status}: {done.said}"
    return done.said.strip()


def is_up(stack, s, command: str = "up", within: int = 400):
    done = kvm(stack, s, command, timeout=within)
    assert done.status == 0, f"VIRT-20: kvm {command}: {done.status}: {done.said}"
    return done


def qemu(stack, c: dict) -> tuple[int, list[str]]:
    """QEMU in the VM's container: its process on the test's host, and its arguments."""
    listed = [line.split(None, 1) for line in stack.sh(f"docker top {c['Name'].lstrip('/')} -eo pid,args").splitlines()[1:]]
    [pid] = [int(pid) for pid, args in listed if re.match(r"\S*qemu-system-", args)]
    return pid, stack.sh(f"tr '\\0' '\\n' </proc/{pid}/cmdline").splitlines()


def test_VIRT_20_VIRT_31_VIRT_34_SEC_154_SEC_156_the_projects_vm_is_as_the_settings_say_and_has_no_kvm(stack):
    """VIRT-20, VIRT-16, VIRT-31, VIRT-33, VIRT-34, VIRT-24, VIRT-28, VIRT-29, SEC-154, SEC-156: `kvm up` exits 0 with a description once the VM takes a login; `ssh kvm` is `agent`, with sudo, and scp, rsync and many bytes go through; the VM has this machine's CPUs and memory and the project's disk; its kernel was started by QEMU, whose address space is
    bounded to the memory and 2 GiB, with one arena; it has no hardware virtualization and no KVM. A second `kvm up` exits 0 and starts nothing. After `kvm down` the next VM has nothing of the first one's disk."""
    s = started(stack)
    up = is_up(stack, s)
    c = vm(stack, s)
    assert ok(stack, s, "id -un; sudo -n id -un").split() == ["agent", "root"], "VIRT-31"
    cpus, memory, disk = ok(stack, s, "nproc; awk '/MemTotal/ {print $2}' /proc/meminfo; df --output=size -B1 / | tail -1").split()
    assert int(cpus) == CPUS and 0.8 * MEMORY * GIB < int(memory) * 1024 <= MEMORY * GIB and 0.8 * DISK * GIB < int(disk) <= DISK * GIB, f"VIRT-16: {cpus} CPUs, {memory} KiB, a disk of {disk}"
    status = kvm(stack, s, "status")
    assert status.status == 0 and state(status.said) == "up" and state(up.said) == "up", f"VIRT-29: {status.said}; {up.said}"
    whole = agent(stack, s, "head -c 3000000 /dev/urandom >/tmp/much; ssh kvm cat </tmp/much | cmp - /tmp/much && scp -q /tmp/much kvm:one && rsync -e ssh /tmp/much kvm:two && ssh kvm cmp one two && echo the same")
    assert whole.status == 0 and "the same" in whole.said, f"VIRT-31: {whole.said}"
    pid, args = qemu(stack, c)
    assert "-kernel" in args and "-initrd" in args, f"VIRT-34: {args}"
    bound = re.search(r"Max address space\s+(\d+)\s+(\d+)", stack.sh(f"cat /proc/{pid}/limits"))
    assert bound and {int(b) for b in bound.groups()} == {(MEMORY + 2) * GIB}, f"SEC-154: {bound and bound[0]}"
    assert "MALLOC_ARENA_MAX=1" in stack.sh(f"tr '\\0' '\\n' </proc/{pid}/environ").splitlines(), "SEC-154: QEMU has more arenas than one"
    intel = "GenuineIntel" in stack.sh("grep -m1 vendor_id /proc/cpuinfo")
    assert any(("vmx=off" if intel else "svm=off") in a for a in args), f"SEC-156: {args}"
    assert ok(stack, s, "grep -cwE 'vmx|svm' /proc/cpuinfo; ls /dev/kvm 2>/dev/null; sudo modprobe kvm_intel 2>/dev/null; sudo modprobe kvm_amd 2>/dev/null; ls /dev/kvm 2>/dev/null; true") == "0", "SEC-156: the VM has hardware virtualization"
    again = is_up(stack, s, within=30)
    assert vm(stack, s)["Id"] == c["Id"] and state(again.said) == "up", f"VIRT-24: {again.said}"
    refused = kvm(stack, s, f"up --image {url(stack, 'image', 'good.qcow2')}")
    assert refused.status == 1 and "kvm down" in refused.said, f"VIRT-24: {refused.status}: {refused.said}"
    down = kvm(stack, s, "down", timeout=30)
    assert down.status == 0 and not vms(stack, s) and not volume(stack, s), f"VIRT-28, VIRT-40: {down.said}, {volume(stack, s)}"
    is_up(stack, s)
    assert vm(stack, s)["Id"] != c["Id"] and in_vm(stack, s, "ls one two").status != 0, "VIRT-20: the next VM has the disk of the one before"


def test_VIRT_33_SEC_157_SEC_158_two_vms_of_one_image_have_a_disk_and_keys_of_their_own(stack):
    """VIRT-33, SEC-157, SEC-158, VIRT-31: two runs' VMs run from the project's image at once, each with its own disk. The agent's SSH key was made in its own container: its private half is in neither the broker's nor the VM's; no other key of a VM's or of the broker's is in the agent's. Each VM has a host key of its own, which `ssh kvm` takes, and once the VM has another, it refuses."""
    a, b = started(stack), started(stack)
    for s in (a, b):
        is_up(stack, s)
        ok(stack, s, "nohup sleep 3000 >/dev/null 2>&1 </dev/null & exit 0")  # neither is idle meanwhile
    ok(stack, a, f"echo {a.run} >only-here; sync")
    assert in_vm(stack, b, "cat only-here").status != 0, "VIRT-33: the two VMs share a disk"
    host_keys = [ok(stack, s, "cat /etc/ssh/ssh_host_ed25519_key.pub").split()[1] for s in (a, b)]
    assert host_keys[0] != host_keys[1], "SEC-158: two VMs have one host key"
    publics = agent(stack, a, "for f in $(ssh -G kvm | awk '$1 == \"identityfile\" {print $2}'); do eval f=$f; [ ! -f $f ] || ssh-keygen -y -f $f; done").said.split()
    assert "ssh-ed25519" in publics or any(p.startswith(("ssh-", "ecdsa-")) for p in publics), f"SEC-157: the agent has no key of its own: {publics}"
    key = next(p for p in publics if len(p) > 40)
    assert key in ok(stack, a, "cat ~/.ssh/authorized_keys"), "SEC-157: the VM does not take the agent's key"
    for name in (broker(stack, a), vm(stack, a)["Name"].lstrip("/")):
        has = everywhere(stack, name)
        privates = re.findall(r"-----BEGIN OPENSSH PRIVATE KEY-----.*?-----END OPENSSH PRIVATE KEY-----", has, re.S)
        for private in privates:
            public = stack.run("umask 077; cat >/tmp/a-key; ssh-keygen -y -f /tmp/a-key 2>&1 || docker run --rm -i -v /tmp/a-key:/k:ro --entrypoint ssh-keygen $(docker inspect --format '{{.Image}}' " + a.agent + ") -y -f /k; rm -f /tmp/a-key", input=private + "\n").said
            assert key not in public, f"SEC-157: {name} has the agent's private key"
    mine = agent(stack, a, "find /root /home /tmp /run -type f -size -20k -exec grep -lsF 'PRIVATE KEY-----' {} + 2>/dev/null").said.split()
    assert len(mine) == 1, f"SEC-157: the agent's container has the private keys {mine}"
    # The VM presents another host key, as another one in its place would.
    ok(stack, a, "sudo rm /etc/ssh/ssh_host_*; sudo ssh-keygen -q -t ed25519 -N '' -f /etc/ssh/ssh_host_ed25519_key; sudo systemctl restart ssh")
    refused = in_vm(stack, a, "true")
    assert refused.status == 255 and re.search("host key", refused.said, re.I), f"SEC-158: {refused.status}: {refused.said}"
    assert ok(stack, b, "echo on") == "on", "the check itself: the other VM"


def test_VIRT_39_VIRT_29_a_guest_that_powers_off_is_the_runs_vm_no_more(stack):
    """VIRT-39, VIRT-29, VIRT-40: the guest powers off: within 10 s of its end `kvm status` says that there is no VM, when the last one ended and that QEMU ended with status 0; nothing of its disk is left, and `kvm up` starts a new one."""
    s = started(stack)
    is_up(stack, s)
    c = vm(stack, s)
    pid, _ = qemu(stack, c)
    in_vm(stack, s, "sudo systemctl poweroff")
    assert stack.until(lambda: stack.run(f"kill -0 {pid}").status != 0, 120), "the check itself: the guest does not power off"
    assert stack.until(lambda: state(kvm(stack, s, "status").said) == "none", 10, 0.5), f"VIRT-39: {kvm(stack, s, 'status').said}"
    said = kvm(stack, s, "status").said
    assert re.search(r"(status|exit)\D{0,12}0\b", said, re.I), f"VIRT-39: {said}"
    assert stack.until(lambda: not vms(stack, s) and not volume(stack, s), 30), f"VIRT-40: {volume(stack, s)}"
    is_up(stack, s)
    assert vm(stack, s)["Id"] != c["Id"]


def test_VIRT_32_an_ssh_port_that_does_not_answer_is_said_so(stack):
    """VIRT-32: the VM is up and its SSH server is not: `ssh kvm` fails within 90 s and says that the VM's SSH port does not answer."""
    s = started(stack)
    is_up(stack, s)
    in_vm(stack, s, "sudo systemctl disable --now ssh.socket ssh.service; sudo pkill -x sshd")
    said = agent(stack, s, "ssh kvm true", timeout=90)
    assert said.status != 0 and "answer" in said.said and "Traceback" not in said.said, f"VIRT-32: {said.status}: {said.said}"


def test_VIRT_21_VIRT_27_VIRT_35_VIRT_36_an_image_of_the_agents_boots_by_its_own_boot_loader(stack):
    """VIRT-21, VIRT-35, VIRT-36, VIRT-27, VIRT-23, SEC-152, SEC-156, SEC-157: Debian's cloud image, by its URL and SHA-256, boots by its own boot loader, with a graphics device, and has the users `agent`, whom `ssh kvm` reaches with sudo, and `broker`; no KVM in it either. The `kvm up` that streamed it is killed once it waits for the login: the VM comes up all the same. A second one, not killed,
    exits 0, and has said the image's SHA-256 and that it waits for the login."""
    s = started(stack)
    up = background(stack, s, f"up --image {DEBIAN} --sha256 {SHA256}")
    assert stack.until(lambda: up.status() is not None or SHA256 in up.said(), 600) and up.status() is None, f"VIRT-21: {up.status()}: {up.said()}"
    up.kill()
    assert stack.until(lambda: state(kvm(stack, s, "status").said) != "coming up", 330, 3), "VIRT-22: it is coming up for longer than it may"
    assert state(kvm(stack, s, "status").said) == "up", f"VIRT-27: the VM of a `kvm up` that ended once the image was whole: {kvm(stack, s, 'status').said}"
    _, args = qemu(stack, vm(stack, s))
    assert "-kernel" not in args and any("VGA" in a for a in args), f"VIRT-35: {args}"
    assert ok(stack, s, "id -un; sudo -n id -un; id -un broker; grep -cwE 'vmx|svm' /proc/cpuinfo; true").split() == ["agent", "root", "broker", "0"], "VIRT-36, SEC-156"
    assert kvm(stack, s, "down").status == 0
    fetched = agent(stack, s, f"python3 -c \"import urllib.request as u; u.urlretrieve('{DEBIAN}', '/tmp/debian.qcow2')\"", timeout=600)
    assert fetched.status == 0, fetched.said
    done = is_up(stack, s, "up --image /tmp/debian.qcow2", 700)
    assert SHA256 in done.said and re.search("login|ssh", done.said, re.I), f"VIRT-21, VIRT-23: {done.said}"


def test_VIRT_29_status_counts_the_open_connections_and_the_seconds_without_one(stack):
    """VIRT-29, VIRT-37: of a VM that is up `kvm status` has its image, CPUs, memory and disk; it tells one open `ssh kvm` connection from none, and with none the seconds the VM has been idle grow. The session's end takes the VM along within 10 s."""
    s = started(stack)
    is_up(stack, s)

    def numbers() -> list[str]:
        return re.findall(r"\d+", kvm(stack, s, "status").said)
    said = kvm(stack, s, "status").said
    for its in (CPUS, MEMORY, DISK):
        assert re.search(rf"\b{its}\b", said), f"VIRT-29: it does not say {its}: {said}"
    first = numbers()
    stack.until(lambda: False, 5)
    assert numbers() != first, f"VIRT-29: the idle seconds do not grow: {said}"
    agent(stack, s, "ssh kvm sleep 20 >/dev/null 2>&1 & sleep 5")
    held = kvm(stack, s, "status").said
    assert re.search(r"connection\w*\W{0,6}1\b|\b1\b[^\n,]*connection", held, re.I) and not re.search(r"connection\w*\W{0,6}1\b|\b1\b[^\n,]*connection", said, re.I), f"VIRT-29: with a connection: {held}; without: {said}"
    s.stop()
    s.over()
    assert stack.until(lambda: not vms(stack, s), 10, 0.2), f"VIRT-37: {json.dumps([c['Name'] for c in vms(stack, s)])}"
