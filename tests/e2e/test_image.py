"""Boot the real image: everything that needs root, a PID namespace or the image's own layout (tests/support/image.py). What a plugin does in it: test_plugins.py."""
import json
import subprocess

import pytest
from support.image import AGENT, BASE, ITS, MANAGED, ROLE_BRIEFING, boot, cases, run_args

pytestmark = pytest.mark.skipif(not BASE, reason="SANDBOX_E2E_IMAGE is not set")


def test_bare_boot_drops_to_the_agent_user(image):
    b = boot(image, probe=f'cat {MANAGED}; echo; stat -c "%U %a" {MANAGED}', ROLE_BRIEFING=ROLE_BRIEFING, **{ITS.EFFORT: "high" for _ in [0] if ITS.EFFORT})
    assert (b.uid, b.cwd, b.env["HOME"]) == (1000, "/workspace", "/home/node")
    # With every plugin off, the briefing is the role's alone.
    assert b.argv == ITS.started(b.briefing)
    assert b.briefing.strip() == ITS.told(ROLE_BRIEFING) and "ROLE_BRIEFING" not in b.env
    settings, mode = b.out.strip().rsplit("\n", 1)
    assert (json.loads(settings), mode) == ({}, "root 444")


def test_a_chat_boots_into_the_agents_bridge_and_its_sdk(image):
    """AGENT_UI=chat (run.sh --chat): the boot ends in the agent's chat bridge, which finds its
    SDK where install.sh put it and has it start the agent's CLI. The stand-in CLI is no agent, so
    the bridge says on the wire that it did not start, where the page will show it."""
    done = subprocess.run(["docker", "run", "--rm", "-i", *run_args("", "", {"AGENT_UI": "chat"}), image],
                          input="", capture_output=True, text=True, timeout=600)
    # Not splitlines(): to Python the record separator that leads each event ends a line too.
    events = [json.loads(line[1:]) for line in done.stdout.split("\n") if line.startswith("\x1e")]
    assert events[:1] == [{"type": "hello", "agent": AGENT, "confirms": True}], done.stdout + done.stderr
    assert [e["level"] for e in events if e["type"] == "notice"][:1] == ["error"], events
    assert not any(e["type"] == "ready" for e in events)


def test_the_agent_cli_and_every_plugins_tools_are_installed(image):
    tools = [tool for its in cases().values() for tool in getattr(its, "TOOLS", ())]
    probe = (f"for t in {' '.join(tools)}; do command -v $t >/dev/null || echo missing $t; done\n"
             f"{AGENT} --version >/dev/null || echo broken {AGENT}")
    assert boot(image, probe=probe).out == ""


def test_the_agent_has_no_node_until_the_project_names_one(image):
    """The sandbox's own Node runs the agent's CLI, off the agent's PATH: its shell has none."""
    probe = ('for t in node npm npx corepack; do command -v $t >/dev/null && echo has $t; done\n'
             '"$SANDBOX_NODE" --version')
    out = boot(image, probe=probe).out.splitlines()
    assert len(out) == 1 and out[0].startswith("v24."), out


def test_the_agent_does_not_edit_its_guardrails_by_accident(image):
    probe = f"""touch /opt/plugins/x 2>/dev/null && echo plugins writable
touch /opt/agents/x 2>/dev/null && echo agents writable
rm -f {MANAGED} 2>/dev/null; [ -f {MANAGED} ] || echo policy removed"""
    assert boot(image, probe=probe).out == ""


def test_entrypoint_hands_the_workspace_to_the_agent(image):
    b = boot(image, "", "stat -c %U /workspace/sub /workspace/sub/f",
             before="mkdir /workspace/sub && touch /workspace/sub/f")
    assert b.out.splitlines() == ["node", "node"]
