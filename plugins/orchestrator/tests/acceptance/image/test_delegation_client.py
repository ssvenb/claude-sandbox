"""Acceptance test of what the real image has to have for an orchestrator's tools (REQUIREMENTS.md: ORC-02, ORC-56, SBX-36; SECURITY.md: SEC-97): the plugin's MCP server and the client it asks with, whole, as they lie in the image: with the
token at /run/claude-sandbox and the service's address in CLAUDE_SANDBOX_SERVICES, and with nothing else handed, a tool reaches the delegation service. In the service's place a server of the test's own beside it in the container, under the service's name, that does the handshake
(tests/acceptance/sealed.py). The real one over a real network: tests/real/acceptance/stack/test_stack_agents.py.

CI's image job runs it: it has built SANDBOX_E2E_IMAGE."""
import json
import os
import shutil

import pytest

from acceptance import real_docker, sealed
from acceptance.services import PORTS, signed

BASE = os.environ.get("SANDBOX_E2E_IMAGE")
pytestmark = pytest.mark.skipif(not BASE, reason="SANDBOX_E2E_IMAGE is not set (CI's image job sets it)")
RUN = "0a1b2c"
BESIDE = r"""
import json, socket, subprocess, sys, threading
sys.path.insert(0, "/told")
import sealed
token = open("/run/claude-sandbox/token").read().strip()
identity, heard = sealed.identity_of(token), []
def serve(conn):
    with sealed.server(conn, lambda named: sealed.key(token, "delegation") if named == identity else None) as line:
        for request in line.makefile("rb"):
            request = json.loads(request)
            heard.append(request["op"])
            said = {"service": "delegation", "v": 2, "ops": {"group": {"args": {}, "stream": False, "callers": ["container"]}}} if request["op"] == "hello" else {"group": "of-the-test"}
            line.sendall(json.dumps({"ok": said}).encode() + b"\n")
def accept(server):
    while True:
        threading.Thread(target=serve, args=(server.accept()[0],), daemon=True).start()
threading.Thread(target=accept, args=(socket.create_server(("127.0.0.1", int(sys.argv[1]))),), daemon=True).start()
call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "group", "arguments": {}}}
done = subprocess.run(["python3", "/opt/plugins/orchestrator/bin/orchestrator-mcp"], input=json.dumps(call) + "\n", capture_output=True, text=True)
print(json.dumps({"out": done.stdout, "err": done.stderr[-3000:], "heard": heard}))
"""


def test_ORC_56_SBX_36_the_images_own_client_asks_the_delegation_service_with_the_containers_token(tmp_path):
    """ORC-56, ORC-02, SBX-36, SEC-97: in the image, as the user whose the token's file is: the orchestrator's MCP server, asked for `group`, does the handshake with the token's key at the address CLAUDE_SANDBOX_SERVICES names, says hello and asks, and hands on the answer."""
    handed, told = tmp_path / "handed", tmp_path / "told"
    for folder in (handed, told):
        folder.mkdir(mode=0o700)
    (handed / "token").write_text(signed(b"the key of the test's service", f"container@{RUN}"))
    (handed / "token").chmod(0o600)
    shutil.copy(sealed.__file__, told / "sealed.py")
    (told / "beside.py").write_text(BESIDE)
    port = str(PORTS["delegation"])
    said = json.loads(real_docker.docker("run", "--rm", "--add-host", "delegation:127.0.0.1", "--user", f"{os.getuid()}:{os.getgid()}", "--env", f"CLAUDE_SANDBOX_SERVICES=credproxy=credproxy:{PORTS['credproxy']},delegation=delegation:{port}",
                                         "--volume", f"{handed}:/run/claude-sandbox:ro", "--volume", f"{told}:/told:ro", "--entrypoint", "python3", BASE, "/told/beside.py", port))
    assert said["out"].strip(), f"ORC-02: the MCP server said nothing: {said['err']}"
    result = json.loads(said["out"].splitlines()[0])["result"]
    assert not result.get("isError") and json.loads(result["content"][0]["text"]) == {"group": "of-the-test"} and "group" in said["heard"], f"ORC-56: {said}"
