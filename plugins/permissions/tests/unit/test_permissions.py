"""plugins/permissions: the tools the build installs, the switches the boot gets."""
import os
import shutil

import pytest
from support.harness import REPO, stage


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

def test_permissions_hand_the_build_and_the_boot_the_tools(sb):
    run = sb.plugin("permissions").ok()
    assert run.builds == {} and run.env == {}
    sb.config({"plugins": {"permissions": {"tools": ["strace", "apt", "apt"]}}})
    run = sb.plugin("permissions").ok()
    assert run.builds == {"PERMISSIONS_TOOLS": "apt strace"} and run.env == {"PERMISSIONS_TOOLS": "apt strace"}


def test_permissions_hand_the_boot_its_switches(sb):
    run = sb.plugin("permissions", PERMISSIONS_SUDO="1", PERMISSIONS_HOME_INSTALLS="1").ok()
    assert run.env == {"PERMISSIONS_SUDO": "1", "PERMISSIONS_HOME_INSTALLS": "1"}


@pytest.mark.parametrize("value", [["rm"], "apt", ["apt; id"]])
def test_permissions_reject_unknown_tools(sb, value):
    sb.config({"plugins": {"permissions": {"tools": value}}})
    sb.plugin("permissions").dies("must list only")
