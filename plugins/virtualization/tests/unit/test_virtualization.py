"""plugins/virtualization: Docker under Sysbox and the host's KVM, what the build and the boot get."""
import os

import pytest
from support.harness import stage


def test_virtualization_off_builds_in_neither(sb):
    run = sb.plugin("virtualization").ok()
    assert run.builds == {"VIRTUALIZATION_DOCKER": "0", "VIRTUALIZATION_KVM": "0"} and run.spec == []


def test_virtualization_tells_the_agent_about_kvm_only_with_it_on(sb):
    assert "KVM is available" not in stage(sb, "virtualization").prompt
    assert "KVM is available" in stage(sb, "virtualization", VIRTUALIZATION_KVM="1").prompt


def test_virtualization_is_the_projects_setting(sb):
    """Docker and KVM are what the project needs: its file says, not a role."""
    sb.docker(runtimes="sysbox-runc")
    path = sb.config({"plugins": {"virtualization": {"enabled": True, "docker": True}}})
    assert __import__("json").loads(path.read_text())["plugins"]["virtualization"] == {"enabled": True, "docker": True}
    assert sb.staged("ENABLED_PLUGINS=virtualization\nplugins_host_stage").ok().env == {"VIRTUALIZATION_DOCKER": "1"}


def test_virtualization_docker_runs_the_sandbox_under_sysbox_without_the_host_socket(sb):
    sb.docker(runtimes="io.containerd.runc.v2 runc sysbox-runc")
    run = sb.plugin("virtualization", VIRTUALIZATION_DOCKER="1").ok()
    assert run.spec == ["env:VIRTUALIZATION_DOCKER=1", "feature:sysbox"]  # never the host's socket
    assert run.builds == {"VIRTUALIZATION_DOCKER": "1", "VIRTUALIZATION_KVM": "0"} and run.env == {"VIRTUALIZATION_DOCKER": "1"}


@pytest.mark.parametrize("fails", [False, True])
def test_virtualization_docker_needs_sysbox(sb, fails):
    sb.docker(runtimes="io.containerd.runc.v2 runc", info_fails=fails)
    sb.plugin("virtualization", VIRTUALIZATION_DOCKER="1").dies("needs the Sysbox runtime")


def test_virtualization_docker_off_asks_nothing_of_the_host(sb):
    sb.stub("docker", "exit 1")  # no Sysbox, and it does not matter
    assert "feature:sysbox" not in sb.plugin("virtualization", VIRTUALIZATION_DOCKER="0").ok().spec


@pytest.mark.skipif(not os.path.exists("/dev/kvm"), reason="no /dev/kvm on this host")
def test_virtualization_kvm_passes_the_device(sb):
    run = sb.plugin("virtualization", VIRTUALIZATION_KVM="1").ok()
    assert "feature:kvm" in run.spec and run.builds == {"VIRTUALIZATION_DOCKER": "0", "VIRTUALIZATION_KVM": "1"}
    assert run.env["KVM_DEVICE_GID"] == str(os.stat("/dev/kvm").st_gid)


@pytest.mark.skipif(os.path.exists("/dev/kvm"), reason="this host has /dev/kvm")
def test_virtualization_kvm_needs_the_device(sb):
    sb.plugin("virtualization", VIRTUALIZATION_KVM="1").dies("/dev/kvm not found")


def test_virtualization_kvm_off_passes_no_device(sb):
    run = sb.plugin("virtualization").ok()
    assert "feature:kvm" not in run.spec and "KVM_DEVICE_GID" not in run.env
