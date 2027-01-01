"""The plugin in the real image, booted (tests/support/image.py): tests/e2e/test_plugins.py runs these with the image's own."""
from support.image import boot

TOOLS = ["docker", "qemu-img", "ssh", "kvm"]  # on the agent's PATH, or there


def test_kvm_runs_and_there_is_no_qemu(image):
    """`kvm` without arguments: its usage, on the image's python3; what starts a VM is in the image of the VM's container alone (VIRT-07)."""
    assert boot(image, probe="kvm >/dev/null 2>&1; [ $? = 2 ] || echo broken kvm\nls /usr/bin/qemu-system-* 2>/dev/null; true").out == ""


def test_docker_reaches_the_agent_and_no_group_of_a_device_does(image):
    # No Sysbox here, so the sandbox's own dockerd cannot start: reported, not fatal.
    b = boot(image, "virtualization", "id -nG", VIRTUALIZATION_DOCKER="1", VIRTUALIZATION_KVM="1", KVM_DEVICE_GID=100)
    assert 100 not in b.groups and "docker" in b.out.split()
    assert "Docker daemon did not start" in b.log
