"""What the sign-in of an agent rests on (REQUIREMENTS.md › Services: AGS-16, SBX-57; ARCHITECTURE.md, To be shown first in stage 5), in the image CI has built for the claude agent (SANDBOX_E2E_IMAGE), with the real `claude` in it: in a container as a sign-in's is, `node`'s, without a capability and none to be had, without a
terminal and with an empty home, `claude auth login` prints its link and waits for the code on its input; and `claude auth status`, with the login file in the home and nothing else, tells signed in from signed out.

No account is signed in to: no code is given, and the login that is checked is made up. That a code of the page's makes a login which Claude Code takes needs a person with an account."""
import json
import os
import re
import subprocess
import threading
import time
import uuid

import pytest

from support.harness import REPO
from support.standins import default_agent

BASE = os.environ.get("SANDBOX_E2E_IMAGE")
AGENT = os.environ.get("SANDBOX_E2E_AGENT") or default_agent()
pytestmark = [pytest.mark.skipif(not BASE, reason="SANDBOX_E2E_IMAGE is not set (CI's image job sets it)"), pytest.mark.skipif(AGENT != "claude", reason="claude's sign-in, in its own image")]
MANIFEST = json.loads((REPO / "agents/claude/agent.json").read_text())
LOGIN = {"claudeAiOauth": {"accessToken": "sk-ant-oat01-made-up", "refreshToken": "sk-ant-ort01-made-up", "expiresAt": 4102444800000, "scopes": ["user:inference", "user:profile"], "subscriptionType": "max"}}


def docker(*args, **more):
    return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=300, **more)


@pytest.fixture
def container():
    """`.name` a container as a sign-in's is, whose own program holds it open."""
    name = f"claude-sandbox-test-{uuid.uuid4().hex[:12]}"
    done = docker("run", "--detach", "--name", name, "--init", "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--user", "node", "--workdir", "/home/node", "--entrypoint", "sleep", BASE, "3600")
    assert done.returncode == 0, done.stderr
    yield name
    docker("rm", "--force", name)


def test_AGS_16_SBX_57_claude_auth_login_prints_its_link_and_waits_for_the_code(container):
    """AGS-16, SBX-57: without a terminal the sign-in that the manifest names prints an https address of its own on a line, within the minute it has, and goes on waiting; it has left no login by then."""
    login = subprocess.Popen(["docker", "exec", "-i", "-e", "BROWSER=true", container, *MANIFEST["signIn"]], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    said = bytearray()
    reads = threading.Thread(target=lambda: [said.extend(part) for part in iter(lambda: login.stdout.read1(4096), b"")], daemon=True)
    reads.start()
    try:
        end = time.monotonic() + 60
        while not (link := re.search(rb"https://[^\s\x07\x1b]+(?=[\s\x07\x1b])", bytes(said))) and login.poll() is None and time.monotonic() < end:
            time.sleep(0.2)
        assert link, f"AGS-16: no link: {bytes(said)!r}"
        assert login.poll() is None, f"AGS-16: it does not wait for the code: {bytes(said)!r}"
        assert docker("exec", container, "test", "-e", "/home/node/.claude/.credentials.json").returncode != 0
    finally:
        docker("rm", "--force", container)
        login.wait(60)


def test_AGS_16_claude_auth_status_goes_by_the_login_file_alone(container):
    """AGS-16: the check that the manifest names ends with another status than 0 in an empty home, and with 0 once the login file, `{"claudeAiOauth": …}`, is there, and nothing else."""
    assert MANIFEST.get("login") == ".claude/.credentials.json" and MANIFEST.get("signInCode", "asked") == "asked", f"AGT-92: the login file's place below the container's home: {MANIFEST.get('login')}"
    place = f"/home/node/{MANIFEST['login']}"
    out = docker("exec", container, *MANIFEST["signedIn"])
    assert out.returncode != 0, f"AGS-16: signed in, in an empty home: {out.stdout}"
    put = docker("exec", "-i", container, "sh", "-c", f'rm -rf /home/node/.claude /home/node/.claude.json; umask 077; mkdir -p "$(dirname {place})"; cat >{place}', input=json.dumps(LOGIN))
    assert put.returncode == 0, put.stderr
    signed = docker("exec", container, *MANIFEST["signedIn"])
    assert signed.returncode == 0, f"AGS-16: the login file alone is not enough: {signed.stdout}{signed.stderr}"
