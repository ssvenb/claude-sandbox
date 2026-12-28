"""agents/copilot/agent.json: the sign-in's command (AGT-93), run with this machine's Node and a stand-in for `copilot`. With the real one: tests/acceptance/image/test_sign_in_image.py."""
import json
import os
import shutil
import subprocess

import pytest

from support.harness import REPO

NODE, *REST = json.loads((REPO / "agents/copilot/agent.json").read_text())["signIn"]


def test_CI_43_it_begins_with_a_program_that_only_an_agents_image_has():
    """Regression: with `sh`, the check of the sandbox's images for what may not be passed on took that for the agent's program, and the image was never pushed."""
    assert NODE == "/opt/sandbox-node/bin/node" and f" {NODE.rpartition('/')[0]}" in f" {(REPO / 'Dockerfile').read_text()}"


@pytest.mark.parametrize("status", [0, 3])
def test_AGT_93_it_has_the_login_stored_in_plain_text_and_asks_for_the_flow_that_shows_a_code(tmp_path, status):
    """Regression: with a browser named, Copilot CLI chose the flow that ends at an address of the container's own loopback; as in CI, which it documents as remote, it shows a code."""
    if (node := shutil.which("node")) is None:
        pytest.skip("no Node here")
    program = tmp_path / "bin/copilot"
    program.parent.mkdir()
    program.write_text(f'#!/bin/sh\necho "$* CI=$CI $(cat ~/.copilot/config.json) $(stat -c %a ~/.copilot/config.json)"\nread -r code\necho "heard $code"\nexit {status}\n')
    program.chmod(0o755)
    done = subprocess.run([node, *REST], env={"HOME": str(tmp_path), "PATH": f"{program.parent}:{os.environ['PATH']}", "BROWSER": "true"}, input="x\n", capture_output=True, text=True, timeout=30)
    assert (done.returncode, done.stdout, done.stderr) == (status, 'login CI=true {"storeTokenPlaintext": true} 600\nheard x\n', "")
