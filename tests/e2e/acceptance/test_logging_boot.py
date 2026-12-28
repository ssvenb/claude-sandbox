"""Acceptance tests: REQUIREMENTS.md › Logging › Shell scripts in the real image. The container helper
is in the image at $SANDBOX_LIB/common/container/output.sh (LOG-40), and a stage script that dies ends
the container's boot (LOG-44): no later stage script runs, the agent does not start, the main process
(the image's entrypoint, booted as the sandbox's run boots it, as root) exits with status 1.

The test's own plugins are put in /opt/plugins before the boot (`zz-dies`, whose stage script dies, then
`zz-after`, whose stage script says it ran); the agent's launch says it started instead of starting it.

CI's image job runs them: it has built SANDBOX_E2E_IMAGE for SANDBOX_E2E_AGENT.
"""
import os
import subprocess

import pytest
from support.standins import default_agent

BASE = os.environ.get("SANDBOX_E2E_IMAGE")
AGENT = os.environ.get("SANDBOX_E2E_AGENT") or default_agent()
pytestmark = pytest.mark.skipif(not BASE, reason="SANDBOX_E2E_IMAGE is not set (CI's image job sets it)")
LIB = "/usr/local/lib/sandbox"
SETUP = f"{LIB}/orchestration/container/agent-setup.sh"
ENTRYPOINT = f"{LIB}/orchestration/container/entrypoint.sh"


def docker(script: str, **env) -> subprocess.CompletedProcess:
    env = {"HOST_UID": "0", "RUN_ID": "abc123", "RUN_DATE": "20260102", "RESUME": "0", "AGENT": AGENT, **env}
    return subprocess.run(["docker", "run", "--rm", *(a for k, v in env.items() for a in ("-e", f"{k}={v}")),
                           "--entrypoint", "sh", BASE, "-c", script], capture_output=True, text=True, timeout=600)


def plugin(name: str, stage: str, body: str) -> str:
    return (f"mkdir -p /opt/plugins/{name} && echo '{{}}' >/opt/plugins/{name}/plugin.json\n"
            f"cat >/opt/plugins/{name}/{stage}.sh <<'X'\n{body}\nX\n"
            f"chmod -R a+rX /opt/plugins/{name}\n")


def test_LOG_40_the_container_helper_is_in_the_image_under_SANDBOX_LIB():
    """LOG-40: $SANDBOX_LIB/common/container/output.sh (SANDBOX_LIB /usr/local/lib/sandbox) is in the
    image; sourced, its warn writes `⚠️  COMPONENT: MESSAGE` and goes on, its die exits with 1."""
    done = docker(f'. "{LIB}/common/container/output.sh"\nwarn "probe: a warning"\necho WENT-ON\ndie "probe: the end"\necho NOT-HERE')
    assert done.returncode == 1, f"LOG-40: exit {done.returncode}\n{done.stderr}"
    assert "WENT-ON" in done.stdout and "NOT-HERE" not in done.stdout, done.stdout
    lines = done.stderr.splitlines()
    assert any(line.startswith("⚠️  probe: ") for line in lines), f"LOG-40: {done.stderr!r}"
    assert any(line.startswith("❌ probe: ") for line in lines), f"LOG-40: {done.stderr!r}"


def test_LOG_44_a_root_init_that_dies_ends_the_boot_before_any_later_stage_and_the_agent():
    """LOG-44: zz-dies' root-init.sh dies: the entrypoint exits with status 1, `❌ zz-dies: …` on its
    standard error; neither the rest of that script, nor zz-after's root-init.sh, nor the agent's stage
    (agent-setup.sh, which starts the agent) runs."""
    script = (plugin("zz-dies", "root-init", 'die "zz-dies: no token here"\necho SAME-SCRIPT-WENT-ON')
              + plugin("zz-after", "root-init", "echo LATER-STAGE-RAN")
              + f"cat >{SETUP} <<'X'\n#!/bin/sh\necho AGENT-STAGE-RAN\nX\nchmod 755 {SETUP}\n"
              + f"exec {ENTRYPOINT}\n")
    done = docker(script, ENABLED_PLUGINS="zz-dies zz-after")
    assert done.returncode == 1, f"LOG-44: the boot exited with {done.returncode}:\n{done.stdout}\n{done.stderr}"
    for seen in ("SAME-SCRIPT-WENT-ON", "LATER-STAGE-RAN", "AGENT-STAGE-RAN"):
        assert seen not in done.stdout, f"LOG-44: {seen} after die:\n{done.stdout}"
    assert any(line.startswith("❌ zz-dies: ") for line in done.stderr.splitlines()), f"LOG-44: {done.stderr!r}"


def test_LOG_44_an_agent_init_that_dies_ends_the_boot_and_the_agent_does_not_start():
    """LOG-44: zz-dies' agent-init.sh dies (in the agent stage, as node): the entrypoint exits with
    status 1, `❌ zz-dies: …` on its standard error; zz-after's agent-init.sh does not run and the
    agent's launch does not."""
    launch = f"/opt/agents/{AGENT}/launch.sh"
    script = (plugin("zz-dies", "agent-init", 'die "zz-dies: no token here"\necho SAME-SCRIPT-WENT-ON')
              + plugin("zz-after", "agent-init", "echo LATER-STAGE-RAN")
              + f"cat >{launch} <<'X'\necho AGENT-STARTED\nexit 0\nX\nchmod a+r {launch}\n"
              + f"exec {ENTRYPOINT}\n")
    done = docker(script, ENABLED_PLUGINS="zz-dies zz-after")
    assert done.returncode == 1, f"LOG-44: the boot exited with {done.returncode}:\n{done.stdout}\n{done.stderr}"
    for seen in ("SAME-SCRIPT-WENT-ON", "LATER-STAGE-RAN", "AGENT-STARTED"):
        assert seen not in done.stdout, f"LOG-44: {seen} after die:\n{done.stdout}"
    assert any(line.startswith("❌ zz-dies: ") for line in done.stderr.splitlines()), f"LOG-44: {done.stderr!r}"
