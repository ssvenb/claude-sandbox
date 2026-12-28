"""What the copilot agent's sign-in rests on (REQUIREMENTS.md: AGT-93; AGS-16, SBX-57; ARCHITECTURE.md, To be shown first in stage 6), in the image CI has built for the copilot agent (SANDBOX_E2E_IMAGE), with the real `copilot` in it: in a
container as a sign-in's is, `node`'s, without a capability and none to be had, without a terminal and with an empty home, the sign-in that the manifest names prints GitHub's address and a code to type in there, and waits.

No account is signed in to: nobody types the code in. That the sign-in then ends with status 0 and leaves in `config.json` a token that the credential proxy can send needs a person with an account."""
import json
import os
import re
import subprocess
import threading
import time
import uuid

import pytest

from support.harness import REPO

BASE = os.environ.get("SANDBOX_E2E_IMAGE")
pytestmark = [pytest.mark.skipif(not BASE, reason="SANDBOX_E2E_IMAGE is not set (CI's image job sets it)"),
              pytest.mark.skipif(os.environ.get("SANDBOX_E2E_AGENT") != "copilot", reason="copilot's sign-in, in its own image")]
MANIFEST = json.loads((REPO / "agents/copilot/agent.json").read_text())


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


def test_AGT_93_AGS_16_copilot_login_prints_githubs_address_and_a_code_and_waits(container):
    """AGT-93, AGS-16: without a terminal the sign-in that the manifest names prints an address of GitHub's and a code within the minute it has, asks nothing, and goes on waiting; it has left no token by then."""
    assert MANIFEST.get("signIn") and MANIFEST.get("login"), f"AGT-93: the manifest declares no sign-in with its login file: {MANIFEST.get('signIn')}, {MANIFEST.get('login')}"
    login = subprocess.Popen(["docker", "exec", "-i", "-e", "BROWSER=true", container, *MANIFEST["signIn"]], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    said = bytearray()
    threading.Thread(target=lambda: [said.extend(part) for part in iter(lambda: login.stdout.read1(4096), b"")], daemon=True).start()
    try:
        def shown():
            return re.search(rb"https://github\.com/login/device", bytes(said)) and re.search(rb"\b[A-Z0-9]{4}-[A-Z0-9]{4}\b", bytes(said))
        end = time.monotonic() + 60
        while not shown() and login.poll() is None and time.monotonic() < end:
            time.sleep(0.2)
        assert shown(), f"AGT-93: no address with a code: {bytes(said)!r}"
        time.sleep(3)
        assert login.poll() is None, f"AGT-93: it does not wait for the code to be typed in: {bytes(said)!r}"
        there = docker("exec", container, "sh", "-c", f"cat /home/node/{MANIFEST['login']} 2>/dev/null").stdout
        assert "gho_" not in there and "ghu_" not in there, "the check itself: signed in though nobody typed the code in"
    finally:
        docker("rm", "--force", container)
        login.wait(60)
