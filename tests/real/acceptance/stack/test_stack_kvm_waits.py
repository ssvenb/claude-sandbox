"""What takes a VM of the virtualization plugin's its minutes, on the services' stack (kvm_host.py): REQUIREMENTS.md › Plugins › virtualization: VIRT-22, VIRT-29, VIRT-40, VIRT-42, VIRT-43. Both need a /dev/kvm that answers to root on the test's host, as test_stack_kvm_vm.py does, whose fixtures these are, and are skipped without one; in CI side by side, each
on a host of its own."""
import re

from real.acceptance.stack.kvm_host import agent, background, kvm, state, url, vm, vms, volume
from real.acceptance.stack.test_stack_kvm_vm import host, is_up, ok, stack, started  # noqa: F401  the fixtures


def test_VIRT_42_VIRT_43_VIRT_29_a_vm_ends_once_nobody_uses_it_and_a_detached_process_or_a_connection_keeps_it(stack):  # noqa: F811
    """VIRT-42, VIRT-43, VIRT-29, VIRT-20: with `idleMinutes` 1 a VM with an open `ssh kvm` connection is there after 150 s, and so it is for 150 s more with a detached process of the agent's and no connection. Once that process has ended, the VM is ended within 4 minutes, `kvm status` says why, and `kvm up` starts a new one."""
    s = started(stack)
    is_up(stack, s)
    c = vm(stack, s)
    held = agent(stack, s, "ssh kvm sleep 150", timeout=200)
    assert held.status == 0 and vm(stack, s, 1)["Id"] == c["Id"], f"VIRT-42: a VM with a connection was ended: {held.said}"
    ok(stack, s, "nohup sleep 150 >/dev/null 2>&1 </dev/null & exit 0")
    assert not stack.until(lambda: not vms(stack, s), 140, 5), "VIRT-43: a VM with a detached process was ended"
    assert stack.until(lambda: not vms(stack, s), 240, 2), f"VIRT-42: nobody uses the VM, and it goes on: {kvm(stack, s, 'status').said}"
    said = kvm(stack, s, "status").said
    assert state(said) == "none" and re.search("idle|unused|nobody", said, re.I), f"VIRT-29: {said}"
    is_up(stack, s)


def test_VIRT_22_VIRT_40_an_image_that_takes_no_login_is_ended_after_its_time_with_its_serial_console(stack):  # noqa: F811
    """VIRT-22, VIRT-40: an image with nothing to boot on it: `kvm up` exits 1 after 300 s, not before, says that the VM took no login, and shows what its serial console had; no VM is there, nor its image, and `kvm status` says why the last one ended."""
    s = started(stack)
    before = float(stack.sh("date +%s.%N"))
    up = background(stack, s, f"up --image {url(stack, 'image', 'blank.qcow2')}")
    assert up.ends(360) == 1, f"VIRT-22: {up.said()}"
    took = float(stack.sh("date +%s.%N")) - before
    assert 295 < took and re.search("login", up.said(), re.I) and re.search("serial|console", up.said(), re.I), f"VIRT-22: after {took:.0f} s: {up.said()}"
    assert not vms(stack, s) and not volume(stack, s, 1 << 16), f"VIRT-22, VIRT-40: {volume(stack, s, 1 << 16)}"
    said = kvm(stack, s, "status").said
    assert state(said) == "none" and re.search("login", said, re.I), f"VIRT-29: {said}"
