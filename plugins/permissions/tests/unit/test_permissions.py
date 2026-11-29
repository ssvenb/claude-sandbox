"""plugins/permissions: the tools the build installs, the switches the boot gets, Docker and KVM."""
import os
import shutil

import pytest
from support.harness import REPO, stage


def test_permissions_tell_the_agent_about_kvm_only_with_it_on(sb):
    assert "KVM is available" not in stage(sb, "permissions").prompt
    assert "KVM is available" in stage(sb, "permissions", PERMISSIONS_KVM="1").prompt


def test_permissions_off_changes_nothing(sb):
    run = sb.sh(f'. {REPO}/plugins/permissions/agent-init.sh\necho "${{NPM_CONFIG_PREFIX-unset}}"').ok()
    assert run.out == "unset\n" and run.prompt == ""


def test_permissions_home_installs_and_full_sudo(sb):
    run = sb.sh(f'. {REPO}/plugins/permissions/agent-init.sh\n'
                'echo "$NPM_CONFIG_PREFIX $PIP_BREAK_SYSTEM_PACKAGES"; echo "$PATH"',
                PERMISSIONS_HOME_INSTALLS="1", PERMISSIONS_SUDO="1").ok()
    prefix, path = run.out.splitlines()
    assert prefix == f"{sb.home}/.npm-global 1"
    assert path.startswith(f"{sb.home}/.npm-global/bin:{sb.home}/.local/bin:")
    assert (sb.home / ".npm-global/bin").is_dir() and (sb.home / ".local/bin").is_dir()
    assert "passwordless `sudo` for any command" in run.prompt and "npm install -g" in run.prompt


def test_permissions_home_installs_leave_npm_out_of_the_briefing_without_a_node(sb):
    """Without project-setup's node the image has no npm on the agent's PATH: no promise of one."""
    tools = sb.tmp / "tools"
    tools.mkdir()
    for tool in ("sh", "mkdir", "sudo", "sed"):
        (tools / tool).symlink_to(shutil.which(tool) or "/bin/true")
    run = sb.sh(f'. {REPO}/plugins/permissions/agent-init.sh', PATH=f"{sb.bin}:{tools}",
                PERMISSIONS_HOME_INSTALLS="1").ok()
    assert "npm" not in run.prompt and "`pip install <pkg>` installs into your home directory" in run.prompt


# --- permissions ---------------------------------------------------------------------------

OFF = {"PERMISSIONS_DOCKER": "0", "PERMISSIONS_KVM": "0"}  # neither Docker nor QEMU built in


def test_permissions_hand_the_build_and_the_boot_the_tools(sb):
    run = sb.plugin("permissions").ok()
    assert run.builds == OFF and run.env == {}
    sb.config({"plugins": {"permissions": {"tools": ["strace", "apt", "apt"]}}})
    run = sb.plugin("permissions").ok()
    assert run.builds == {"PERMISSIONS_TOOLS": "apt strace", **OFF} and run.env == {"PERMISSIONS_TOOLS": "apt strace"}


def test_permissions_hand_the_boot_its_switches(sb):
    run = sb.plugin("permissions", PERMISSIONS_SUDO="1", PERMISSIONS_HOME_INSTALLS="1").ok()
    assert run.env == {"PERMISSIONS_SUDO": "1", "PERMISSIONS_HOME_INSTALLS": "1"}


@pytest.mark.parametrize("value", [["rm"], "apt", ["apt; id"]])
def test_permissions_reject_unknown_tools(sb, value):
    sb.config({"plugins": {"permissions": {"tools": value}}})
    sb.plugin("permissions").dies("must list only")


def test_permissions_docker_runs_the_sandbox_under_sysbox_without_the_host_socket(sb):
    sb.stub("docker", "echo 'io.containerd.runc.v2 runc sysbox-runc '")
    run = sb.plugin("permissions", PERMISSIONS_DOCKER="1").ok()
    assert run.args == ["-e", "PERMISSIONS_DOCKER=1", "--runtime=sysbox-runc"]  # never the host's socket
    assert run.builds == {"PERMISSIONS_DOCKER": "1", "PERMISSIONS_KVM": "0"} and run.env == {"PERMISSIONS_DOCKER": "1"}


@pytest.mark.parametrize("docker", ["echo 'io.containerd.runc.v2 runc '", "exit 1"])
def test_permissions_docker_needs_sysbox(sb, docker):
    sb.stub("docker", docker)
    sb.plugin("permissions", PERMISSIONS_DOCKER="1").dies("needs the Sysbox runtime")


def test_permissions_docker_off_asks_nothing_of_the_host(sb):
    sb.stub("docker", "exit 1")  # no Sysbox, and it does not matter
    assert "--runtime=sysbox-runc" not in sb.plugin("permissions", PERMISSIONS_DOCKER="0").ok().args


@pytest.mark.skipif(not os.path.exists("/dev/kvm"), reason="no /dev/kvm on this host")
def test_permissions_kvm_passes_the_device(sb):
    run = sb.plugin("permissions", PERMISSIONS_KVM="1").ok()
    assert run.args[2:4] == ["--device", "/dev/kvm"] and run.builds == {"PERMISSIONS_DOCKER": "0", "PERMISSIONS_KVM": "1"}
    assert run.env["KVM_DEVICE_GID"] == str(os.stat("/dev/kvm").st_gid)


@pytest.mark.skipif(os.path.exists("/dev/kvm"), reason="this host has /dev/kvm")
def test_permissions_kvm_needs_the_device(sb):
    sb.plugin("permissions", PERMISSIONS_KVM="1").dies("/dev/kvm not found")


def test_permissions_kvm_off_passes_no_device(sb):
    run = sb.plugin("permissions").ok()
    assert "/dev/kvm" not in run.args and "KVM_DEVICE_GID" not in run.env
