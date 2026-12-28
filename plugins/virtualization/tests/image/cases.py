"""The plugin in the real image, booted (tests/support/image.py): tests/e2e/test_plugins.py runs these with the image's own."""
from support.image import boot

TOOLS = ["docker", "qemu-img", "cloud-localds"]  # on the agent's PATH, or there


def test_qemu_is_there(image):
    assert boot(image, probe="ls /usr/bin/qemu-system-* >/dev/null || echo missing qemu-system").out == ""


def test_docker_and_device_groups_reach_the_agent(image):
    # No Sysbox here, so the sandbox's own dockerd cannot start: reported, not fatal.
    b = boot(image, "virtualization", "id -nG", VIRTUALIZATION_DOCKER="1", VIRTUALIZATION_KVM="1", KVM_DEVICE_GID=100)
    assert 100 in b.groups
    assert {"docker", "users"} <= set(b.out.split())
    assert "Docker daemon did not start" in b.log
