"""The plugin in the real image, booted (tests/support/image.py): tests/e2e/test_plugins.py runs these with the image's own."""
import json

from support.image import AGENT, boot

TOOLS = ["terraform", "ruff", "chromium"]  # on the agent's PATH, or there


def test_project_setups_node_is_the_agents_and_leaves_the_cli_on_its_own(image):
    """project-setup's install.sh with "node": "22", run as root before the boot instead of at build."""
    probe = (f"command -v node; command -v npm\nnode --version\nnpm --version >/dev/null 2>&1 && echo npm runs\n"
             f"{AGENT} --version >/dev/null 2>&1 && echo cli runs\n\"$SANDBOX_NODE\" --version")
    b = boot(image, probe=probe,
             before="BUILD_TOOLS= BUILD_NODE=22 sh /opt/plugins/project-setup/install.sh >/dev/null")
    out = b.out.splitlines()
    assert out[:2] == ["/opt/node/bin/node", "/opt/node/bin/npm"], b.out + b.log
    assert out[2].startswith("v22.") and out[-1].startswith("v24."), b.out
    assert out[3:5] == ["npm runs", "cli runs"], b.out


def test_project_setup_runs_as_the_agent(image):
    probe = "cat /workspace/setup-user /workspace/setup-cwd"
    setup = ["id -un > setup-user", "false", "pwd > setup-cwd"]
    b = boot(image, "project-setup", probe, PROJECT_SETUP=json.dumps(setup))
    assert b.out.splitlines() == ["node", "/workspace"]
    assert "setup command failed: false" in b.log
    assert ("ran in /workspace during boot, but not all of them succeeded. Failed, so what they install or "
            "build may be missing: `false` (exit status 1).") in b.briefing
    assert "do not repeat them unless something is missing: `id -un > setup-user`; `pwd > setup-cwd`." in b.briefing
