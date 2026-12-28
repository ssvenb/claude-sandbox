"""Acceptance tests of REQUIREMENTS.md's Plugins › permissions (PERM-01..04, PERM-12): what the
plugin's host stage makes of the project's settings, and what its container stages then grant: the
sudoers rule its root stage (root-init.sh) writes, and the agent stage's (agent-init.sh) installs into
the agent's home. Each container stage is sourced as the boot sources it, with the image's paths it
writes (/etc/sudoers.d/permissions, /etc/pip.conf) moved into the test's directory, and the tools'
commands stand-ins on PATH."""
import os

import pytest
from support.harness import REPO
from support.standins import AN_AGENT, ANOTHER_AGENT

TOOLS = {"apt": ["apt", "apt-get", "dpkg"], "npm": ["npm"], "pip": ["pip", "pip3"], "chown": ["chown", "chmod"],
         "mount": ["mount", "umount"], "network": ["ip", "iptables", "ip6tables"], "tcpdump": ["tcpdump"],
         "strace": ["strace"]}
ALL_COMMANDS = sorted({c for cmds in TOOLS.values() for c in cmds} | {"visudo"})


def passed(sb, settings, **env) -> dict:
    """The plugin's host stage for a project whose permissions section is `settings`: the values it
    hands the sandbox (its env: entries)."""
    sb.config({"plugins": {"permissions": settings}})
    return sb.plugin("permissions", **env).ok().env


@pytest.fixture
def root_stage(sb):
    """`root_stage(env)`: root-init.sh sourced with `env` (what the host stage handed), every tool's
    commands on PATH: the sudoers rule it wrote ("" for none)."""
    tools = sb.tmp / "image-bin"
    tools.mkdir()
    for name in ALL_COMMANDS:
        (tools / name).write_text("#!/bin/sh\nexit 0\n")
        (tools / name).chmod(0o755)
    etc = sb.tmp / "etc"
    (etc / "sudoers.d").mkdir(parents=True)

    def run(env):
        script = (REPO / "plugins/permissions/root-init.sh").read_text()
        script = script.replace("/etc/sudoers.d/permissions", str(etc / "sudoers.d/permissions")).replace("/etc/pip.conf", str(etc / "pip.conf"))
        copy = sb.tmp / "root-init.sh"
        copy.write_text(script)
        (etc / "sudoers.d/permissions").unlink(missing_ok=True)
        sb.sh(f". {copy}", PATH=f"{tools}:{os.environ['PATH']}", PLUGIN_DIR=REPO / "plugins/permissions", **env).ok()
        rule = etc / "sudoers.d/permissions"
        return rule.read_text().strip() if rule.exists() else ""
    run.tools = tools
    return run


def granted(rule: str, tools) -> set:
    """The commands a rule `node ALL=(root) NOPASSWD: <a, b, …>` grants, by name; {"ALL"} for all."""
    assert rule.startswith("node ALL=(root) NOPASSWD: "), rule
    listed = [c.strip() for c in rule.split("NOPASSWD:", 1)[1].split(",")]
    return {c if c == "ALL" else os.path.relpath(c, tools) for c in listed}


# --- PERM-01 ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("settings", [{"sudo": False}, {"homeInstalls": False}, {"tools": []}, {"sudo": False, "homeInstalls": False, "tools": []}])
def test_PERM_01_grants_nothing_its_settings_do_not_switch_on(sb, root_stage, relocated, settings):
    """PERM-01: .sudo and .homeInstalls false, .tools none: no sudoers rule, no install into the home."""
    env = passed(sb, settings)
    assert root_stage(env) == ""
    home = sb.tmp / "agent-home"
    home.mkdir(exist_ok=True)
    said = relocated("permissions", {}, HOME=home, after='echo "NPM=${NPM_CONFIG_PREFIX:-}"', **env).ok()
    assert "NPM=\n" in said.out, said.out


@pytest.mark.parametrize("agent", [AN_AGENT, ANOTHER_AGENT])
def test_PERM_01_available_for_any_agent(sb, root_stage, agent):
    """PERM-01: whichever agent runs, the plugin's host stage hands over what its settings grant."""
    env = passed(sb, {"sudo": True}, AGENT=agent)
    assert granted(root_stage(env), root_stage.tools) == {"ALL"}


# --- PERM-02, PERM-03 ------------------------------------------------------------------------------

@pytest.mark.parametrize("tools", [[], ["apt"]])
def test_PERM_02_sudo_true_grants_every_command_whatever_tools_lists(sb, root_stage, tools):
    """PERM-02: .sudo true: passwordless sudo for every command (ALL), .tools or not."""
    assert granted(root_stage(passed(sb, {"sudo": True, "tools": tools})), root_stage.tools) == {"ALL"}


@pytest.mark.parametrize("tool", list(TOOLS))
def test_PERM_03_each_tool_grants_its_commands_only(sb, root_stage, tool):
    """PERM-03: .tools lists one tool, .sudo not true: passwordless sudo for that tool's commands, no other."""
    assert granted(root_stage(passed(sb, {"tools": [tool]})), root_stage.tools) == set(TOOLS[tool])


def test_PERM_03_several_tools_grant_their_commands_together_and_sudo_false_changes_nothing(sb, root_stage):
    """PERM-03: apt and network, .sudo false: apt, apt-get, dpkg, ip, iptables, ip6tables, and nothing else."""
    rule = root_stage(passed(sb, {"tools": ["apt", "network"], "sudo": False}))
    assert granted(rule, root_stage.tools) == {"apt", "apt-get", "dpkg", "ip", "iptables", "ip6tables"}


# --- PERM-12 ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("tools", ["apt", ["apt", "emacs"], ["sudo"], [1], {"apt": True}])
def test_PERM_12_tools_that_are_not_a_list_of_known_tools_abort_the_run_naming_the_tools_allowed(sb, tools):
    """PERM-12: .tools not a list of apt, npm, pip, chown, mount, network, tcpdump and strace: the run is
    aborted, its message naming those."""
    sb.config({"plugins": {"permissions": {"tools": tools}}})
    done = sb.plugin("permissions")
    assert done.code != 0, done.out + done.err
    assert all(t in done.err for t in TOOLS), done.err


# --- PERM-04 ---------------------------------------------------------------------------------------

def test_PERM_04_home_installs_point_npm_and_pip_at_the_agents_home(sb, relocated):
    """PERM-04: .homeInstalls true: `npm install -g` installs under the agent's home (its prefix there,
    its bin on PATH), and `pip install` into the home's ~/.local (its bin on PATH, an install allowed
    without root)."""
    env = passed(sb, {"homeInstalls": True})
    home = sb.tmp / "agent-home"
    home.mkdir()
    said = relocated("permissions", {}, HOME=home, after='echo "NPM=$NPM_CONFIG_PREFIX"; echo "PATH=$PATH"', **env).ok()
    values = dict(line.split("=", 1) for line in said.out.splitlines() if "=" in line)
    assert values["NPM"].startswith(f"{home}/"), values
    path = values["PATH"].split(":")
    assert f"{values['NPM']}/bin" in path and f"{home}/.local/bin" in path, path
