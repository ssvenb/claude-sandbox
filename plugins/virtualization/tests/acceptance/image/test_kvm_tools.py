"""Acceptance tests of what the agent's image has and has not for the KVM broker (REQUIREMENTS.md › Plugins › virtualization: VIRT-07, VIRT-19), in the real image. CI's image job runs them: it has built SANDBOX_E2E_IMAGE, with what the plugin's `kvm` brings."""
import os

import pytest

from acceptance.real_docker import docker

BASE = os.environ.get("SANDBOX_E2E_IMAGE")
pytestmark = pytest.mark.skipif(not BASE, reason="SANDBOX_E2E_IMAGE is not set (CI's image job sets it)")
PROBE = """for tool in kvm qemu-img ssh; do command -v "$tool" >/dev/null || echo "missing $tool"; done
qemu-img --version >/dev/null || echo "qemu-img does not run"
case "$(readlink -f "$(command -v kvm)")" in */plugins/virtualization/*) ;; *) echo "kvm is another program: $(readlink -f "$(command -v kvm)")" ;; esac
kvm >/dev/null 2>/tmp/said; ! grep Traceback /tmp/said || echo "kvm does not run"
ls -d /usr/bin/qemu-system-* /usr/libexec/qemu-kvm /usr/share/OVMF 2>/dev/null
true"""


def test_VIRT_07_VIRT_19_the_agents_image_has_qemu_img_an_ssh_client_and_kvm_and_no_qemu():
    """VIRT-07, VIRT-19: the plugin's `kvm`, `qemu-img` and `ssh` are on the PATH of the agent's user and run; no program that starts a virtual machine is there, nor its firmware."""
    said = docker("run", "--rm", "--user", "node", "--entrypoint", "sh", BASE, "-c", PROBE).strip()
    assert not said, f"VIRT-07, VIRT-19: {said}"
