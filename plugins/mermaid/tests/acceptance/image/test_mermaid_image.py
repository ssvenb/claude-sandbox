"""Acceptance tests: REQUIREMENTS.md › Plugins › mermaid, the container's part: the agent's command
`show-mermaid` (MMD-02, MMD-03) and its briefing (MMD-07), in the real image booted with the mermaid
plugin enabled, the agent a stand-in that reports its launch (its briefing among it) and runs a probe
as the agent's user (tests/e2e/Dockerfile's test layer, as test_image.py builds it).

CI's image job runs them: it has built SANDBOX_E2E_IMAGE for SANDBOX_E2E_AGENT (every plugin installed).
An agent without a terminal interface, which the stand-in agent's boot is, is skipped."""
import subprocess

import pytest
from support.harness import REPO
from support.image import AGENT, BASE, boot

pytestmark = pytest.mark.skipif(not BASE, reason="SANDBOX_E2E_IMAGE is not set (CI's image job sets it)")


@pytest.fixture(scope="module")
def image():
    tag = f"sandbox-e2e-mermaid:{AGENT}"
    done = subprocess.run(["docker", "build", "-q", "-t", tag, "--build-arg", f"IMAGE={BASE}",
                           "-f", "tests/e2e/Dockerfile", "."], cwd=REPO, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return tag


PROBE = """printf 'graph LR\\n  Alpha --> Beta\\n' >/tmp/flow.mmd
show-mermaid --title "Request flow" /tmp/flow.mmd; echo "EXIT-FILE $?"
printf 'graph TD\\n  Gamma --> Delta\\n' | show-mermaid; echo "EXIT-STDIN $?"
"""


def test_MMD_02_MMD_03_the_agent_has_show_mermaid_reading_a_file_or_standard_input(image):
    """MMD-02: mermaid enabled, the agent's user has the command show-mermaid on its PATH, which reads
    a diagram from FILE, or from standard input with none; MMD-03: each printed, exit 0."""
    booted = boot(image, "mermaid", PROBE)
    out, log = booted.out, booted.log
    assert "EXIT-FILE 0" in out and "EXIT-STDIN 0" in out, f"{out}\n{log[-2000:]}"
    assert "Alpha --> Beta" in out and "Request flow" in out and "Gamma --> Delta" in out, out


def test_MMD_07_the_agent_is_briefed_on_show_mermaid(image):
    """MMD-07: mermaid enabled, the briefing tells the agent that show-mermaid shows a Mermaid diagram to
    the user in the web UI's chat, and how to call it (its --title and FILE); not without the plugin."""
    booted = boot(image, "mermaid", "true")
    briefing, log = booted.briefing, booted.log
    assert "show-mermaid" in briefing, f"the briefing does not name show-mermaid:\n{briefing}\n{log[-2000:]}"
    assert "mermaid" in briefing.lower().replace("show-mermaid", "") and "chat" in briefing.lower(), briefing
    assert "--title" in briefing, f"the briefing does not say how to call it (--title):\n{briefing}"
    plain = boot(image, "", "true").briefing
    assert "show-mermaid" not in plain, plain
