"""Acceptance tests of REQUIREMENTS.md › Logging › Shell scripts as the plugin and agent interfaces'
container libraries do it: each loads the container helper (src/common/container/output.sh) before a
line of its own (LOG-41), so that a stage has `warn` and `die`; and a stage script that dies ends the
boot there (LOG-44), as far as the stage library shows it: no later line of that stage script, no
later plugin's or the agent's stage, nothing of the boot after. The stages are sourced as the boot
sources them (support.harness's `sb.sh`: the plugin and agent interfaces from a copy of src/, the
test's plugins and agent in place of /opt/plugins and /opt/agents, under `set -e`). The whole image's
boot (the agent not started, the main process's status) is tests/e2e/acceptance/test_logging_boot.py's."""
import json
import re
from pathlib import Path

import pytest
from support.harness import REPO

LIBRARIES = [REPO / "src/interfaces/plugin/container/plugins.sh", REPO / "src/interfaces/agent/container/agents.sh"]
LOADS = re.compile(r'^\.\s+"?(?:\$SANDBOX_LIB|\$\{SANDBOX_LIB\}|\$\{SANDBOX_LIB:-/usr/local/lib/sandbox\})/common/container/output\.sh"?\s*$')
DEFAULT = re.compile(r'^SANDBOX_LIB="?\$\{SANDBOX_LIB:-/usr/local/lib/sandbox\}"?\s*$')


def statements(path: Path) -> list[str]:
    """The file's lines that run: neither blank nor a comment."""
    return [line.strip() for line in path.read_text().splitlines() if line.strip() and not line.strip().startswith("#")]


# --- LOG-41 ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("library", LIBRARIES, ids=lambda p: p.name)
def test_LOG_41_the_interfaces_container_library_loads_the_helper_before_a_line_of_its_own(library):
    """LOG-41: plugins.sh and agents.sh each load $SANDBOX_LIB/common/container/output.sh first: the
    one line before it may only give SANDBOX_LIB its default (/usr/local/lib/sandbox)."""
    lines = statements(library)
    first = lines[1] if lines and DEFAULT.match(lines[0]) else (lines[0] if lines else "")
    assert LOADS.match(first), f"LOG-41: {library.relative_to(REPO)} runs `{first}` before it loads the container helper"


def test_LOG_41_a_stage_sourced_with_the_interfaces_has_warn_and_die(sb):
    """LOG-41: what is sourced with the plugin and agent interfaces has `warn` and `die`, functions
    the helper gives, warn going on and writing `⚠️  COMPONENT: MESSAGE` to standard error."""
    run = sb.sh('type warn\ntype die\nwarn "probe: a warning"\necho WENT-ON')
    assert run.code == 0, f"LOG-41: warn or die missing (exit {run.code}):\n{run.err}"
    assert "function" in run.out.split("WENT-ON")[0], f"LOG-41: warn and die are no functions:\n{run.out}"
    assert run.out.rstrip().endswith("WENT-ON"), run.out
    assert [line for line in run.err.splitlines() if line.startswith("⚠️  probe: ")], f"LOG-41: {run.err!r}"


# --- LOG-44 ------------------------------------------------------------------------------------------

def plugins(root: Path, stage: str) -> Path:
    """Two plugins, `dies` then `after`: dies' stage script dies, then would say it went on; after's says it ran."""
    for name, body in (("dies", 'die "dies: the run has no token"\necho SAME-SCRIPT-WENT-ON\n'),
                       ("after", "echo LATER-STAGE-RAN\n")):
        (root / name).mkdir(parents=True, exist_ok=True)
        (root / name / "plugin.json").write_text(json.dumps({"priority": 50}))
        (root / name / f"{stage}.sh").write_text(body)
    return root


@pytest.mark.parametrize("stage", ["root-init", "agent-init"])
def test_LOG_44_a_plugins_stage_script_that_dies_ends_the_boot_there(sb, stage):
    """LOG-44: a plugin's root-init.sh (agent-init.sh) calls die: the boot ends there with status 1,
    the refusal `❌ COMPONENT: MESSAGE` on standard error; neither the rest of that script nor the
    next plugin's stage script runs, nor anything of the boot after it."""
    root = plugins(sb.tmp / "stage-plugins", stage)
    run = sb.sh(f'plugin_run_stage {stage}\necho BOOT-WENT-ON', PLUGIN_ROOT=root, ENABLED_PLUGINS="dies after")
    assert run.code == 1, f"LOG-44: the boot exited with {run.code}:\n{run.out}\n{run.err}"
    for seen in ("SAME-SCRIPT-WENT-ON", "LATER-STAGE-RAN", "BOOT-WENT-ON"):
        assert seen not in run.out, f"LOG-44: {seen} after die:\n{run.out}"
    died = [line for line in run.err.splitlines() if "❌" in line]
    assert died and died[0].startswith("❌ dies: ") and "no token" in died[0], f"LOG-44, LOG-39: {run.err!r}"


def test_LOG_44_the_agents_stage_script_that_dies_ends_the_boot_before_the_plugins_stages(sb):
    """LOG-44: the agent's agent-init.sh calls die: the boot ends there with status 1; no plugin's
    agent-init.sh runs after it, and the agent is not launched."""
    agents = sb.tmp / "stage-agents"
    (agents / "mine").mkdir(parents=True)
    (agents / "mine/agent.json").write_text(json.dumps({"name": "mine"}))
    (agents / "mine/agent-init.sh").write_text('die "mine: no login"\necho SAME-SCRIPT-WENT-ON\n')
    (agents / "mine/launch.sh").write_text("echo AGENT-STARTED\n")
    root = plugins(sb.tmp / "stage-plugins", "agent-init")
    (root / "dies/agent-init.sh").write_text("echo DIES-PLUGIN-RAN\n")
    run = sb.sh("agent_run_stage agent-init\nplugin_run_stage agent-init\nagent_run_stage launch\necho BOOT-WENT-ON",
                PLUGIN_ROOT=root, AGENT_ROOT=agents, AGENT="mine", ENABLED_PLUGINS="dies after")
    assert run.code == 1, f"LOG-44: the boot exited with {run.code}:\n{run.out}\n{run.err}"
    for seen in ("SAME-SCRIPT-WENT-ON", "DIES-PLUGIN-RAN", "LATER-STAGE-RAN", "AGENT-STARTED", "BOOT-WENT-ON"):
        assert seen not in run.out, f"LOG-44: {seen} after die:\n{run.out}"
    died = [line for line in run.err.splitlines() if "❌" in line]
    assert died and died[0].startswith("❌ mine: ") and "no login" in died[0], f"LOG-44, LOG-39: {run.err!r}"
