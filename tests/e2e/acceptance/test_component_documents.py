"""Acceptance test: REQUIREMENTS.md › Components, CMP-13: what lies with a component and is no part of what runs is not in the image an agent runs in.
CI's image job runs it: it has built SANDBOX_E2E_IMAGE."""
import os
import subprocess

import pytest

BASE = os.environ.get("SANDBOX_E2E_IMAGE")
pytestmark = pytest.mark.skipif(not BASE, reason="SANDBOX_E2E_IMAGE is not set (CI's image job sets it)")


def test_cmp_13_no_component_s_requirements_tests_or_readme_are_in_the_image():
    """CMP-13: neither a `spec/` nor a `tests/` folder nor a README.md of a plugin's, an agent's or of the sandbox's own code; the manifests, which lie beside them, are there."""
    where = "/opt/plugins /opt/agents /usr/local/lib/sandbox"
    script = (f"find {where} -maxdepth 4 \\( -name node_modules -prune \\) -o \\( -type d \\( -name spec -o -name tests \\) -o -name README.md \\) -print; "
              "ls /opt/plugins/*/plugin.json /opt/agents/*/agent.json")
    done = subprocess.run(["docker", "run", "--rm", "--entrypoint", "sh", BASE, "-c", script], capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stdout + done.stderr
    lines = done.stdout.splitlines()
    assert any(line.endswith("/plugin.json") for line in lines) and any(line.endswith("/agent.json") for line in lines), done.stdout
    assert not [line for line in lines if not line.endswith(".json")], done.stdout
