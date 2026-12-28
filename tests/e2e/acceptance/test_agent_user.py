"""Acceptance tests: REQUIREMENTS.md › Settings › Mounts and ownership, the image's part of SET-36 and
SET-74 (the run's, the HOST_UID it hands the container, is tests/acceptance/test_agent_settings.py's):
the real image's entrypoint, booted as the sandbox's run boots it (as root, HOST_UID the uid of whoever
ran the run), its agent stage replaced by a report of who the agent's user is by then.

CI's image job runs them: it has built SANDBOX_E2E_IMAGE for SANDBOX_E2E_AGENT.
"""
import os
import subprocess

import pytest
from support.standins import default_agent

BASE = os.environ.get("SANDBOX_E2E_IMAGE")
pytestmark = pytest.mark.skipif(not BASE, reason="SANDBOX_E2E_IMAGE is not set (CI's image job sets it)")
SETUP = "/usr/local/lib/sandbox/orchestration/container/agent-setup.sh"
ENTRYPOINT = "/usr/local/lib/sandbox/orchestration/container/entrypoint.sh"


def boot(host_uid: str) -> dict:
    """The image booted with HOST_UID `host_uid`: {"image": node's uid in the image, "uid": the agent
    stage's uid, "node": node's uid then, "workspace": the owner of a file in /workspace, "home": the
    owner of /home/node}."""
    script = f"""set -e
mkdir -p /workspace/sub && touch /workspace/sub/f
echo "IMAGE $(id -u node)"
cat >{SETUP} <<'X'
#!/bin/sh
echo "REPORT $(id -u) $(id -u node) $(stat -c %u /workspace/sub/f) $(stat -c %u /home/node)"
X
chmod 755 {SETUP}
exec {ENTRYPOINT}
"""
    env = {"HOST_UID": host_uid, "ENABLED_PLUGINS": "", "RUN_ID": "abc123", "RUN_DATE": "20260102", "RESUME": "0",
           "AGENT": os.environ.get("SANDBOX_E2E_AGENT") or default_agent()}
    done = subprocess.run(["docker", "run", "--rm", *(a for k, v in env.items() for a in ("-e", f"{k}={v}")),
                           "--entrypoint", "sh", BASE, "-c", script], capture_output=True, text=True, timeout=600)
    lines = {line.split()[0]: line.split()[1:] for line in done.stdout.splitlines() if line.startswith(("IMAGE ", "REPORT "))}
    assert "REPORT" in lines, f"the agent stage never ran (exit {done.returncode}):\n{done.stdout}\n{done.stderr}"
    uid, node, workspace, home = map(int, lines["REPORT"])
    return {"image": int(lines["IMAGE"][0]), "uid": uid, "node": node, "workspace": workspace, "home": home}


def test_set36_the_agents_user_takes_the_uid_of_whoever_ran_the_run():
    """SET-36: HOST_UID 4242 (not root, not the image's uid): node is 4242, the agent runs as it, and
    what is in /workspace and node's home are its own."""
    seen = boot("4242")
    assert seen["image"] != 4242
    assert (seen["uid"], seen["node"], seen["workspace"], seen["home"]) == (4242, 4242, 4242, 4242), seen


def test_set74_root_running_the_run_leaves_the_agents_user_at_the_images_uid():
    """SET-74: HOST_UID 0 (root ran the run): node keeps the image's uid, and the agent runs as it."""
    seen = boot("0")
    assert (seen["uid"], seen["node"], seen["workspace"]) == (seen["image"],) * 3, seen
    assert seen["image"] != 0
