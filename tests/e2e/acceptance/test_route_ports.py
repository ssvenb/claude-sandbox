"""Acceptance tests of a route's loopback port in the real image (REQUIREMENTS.md › Services › The credential proxy: CPX-08; › The sandbox service: SBX-36; › Plugins › upstream-proxy: UPX-03; SECURITY.md: SEC-97), booted as a run boots its agent's container and as the dev-server plugin boots its demo's: with the token at /run/claude-sandbox,
the credential proxy's address in CLAUDE_SANDBOX_SERVICES and the file /run/credential-proxy/<set>/routes, and with nothing else handed. In the credential proxy's place is a server of the test's own beside it in the container, under the service's name, that does the handshake (tests/acceptance/sealed.py) and answers each tunnel what it was asked for.
The real one over a real network: tests/real/acceptance/stack/test_stack_tunnels.py.

CI's image job runs them: it has built SANDBOX_E2E_IMAGE for SANDBOX_E2E_AGENT."""
import json
import os
import re
import secrets
import shutil
import time

import pytest

from acceptance import real_docker, sealed
from acceptance.services import PORTS, signed

BASE = os.environ.get("SANDBOX_E2E_IMAGE")
AGENT = os.environ.get("SANDBOX_E2E_AGENT", "claude")
pytestmark = pytest.mark.skipif(not BASE, reason="SANDBOX_E2E_IMAGE is not set (CI's image job sets it)")
RUN, PORT = "0a1b2c", 18080
ENTRYPOINT = "/usr/local/lib/sandbox/orchestration/container/entrypoint.sh"
PROXY = r"""
import json, socket, sys, threading
sys.path.insert(0, "/told")
import sealed
key = b"the key of the test's service"
def of(identity):
    import hashlib, hmac
    return sealed.key(identity + "." + hmac.new(key, identity.encode(), hashlib.sha256).hexdigest(), "credproxy")
def serve(conn):
    who = []
    with sealed.server(conn, lambda identity: who.append(identity) or of(identity)) as line:
        reader = line.makefile("rb")
        for said in reader:
            asked = json.loads(said)
            if asked["op"] == "tunnel":
                break
            ops = {n: {"args": {a: {"type": "string", "required": True} for a in args}, "stream": False, "tunnel": n == "tunnel", "callers": ["container", "sibling"]} for n, args in (("hello", ()), ("tunnel", ("name", "route")))}
            line.sendall(json.dumps({"ok": {"service": "credproxy", "v": 2, "ops": ops}}).encode() + b"\n")
        line.sendall(b'{"ok":null}\n')
        path = reader.readline().split()[1].decode()
        while reader.readline().strip():
            pass
        body = json.dumps({"who": who[-1], "path": path, **asked["args"]}).encode()
        line.sendall(b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
        line.end()
server = socket.create_server(("127.0.0.1", int(sys.argv[1])))
print("THE PROXY LISTENS", flush=True)
while True:
    threading.Thread(target=serve, args=(server.accept()[0],), daemon=True).start()
"""
GETS = f"echo GOT $(curl --silent --show-error --max-time 60 http://127.0.0.1:{PORT}/from-inside 2>&1)"
KINDS = {
    "the agent's container": ("container", f"printf '%s\\n' '{GETS}' 'exec sleep 600' >/opt/agents/{AGENT}/launch.sh; chmod a+r /opt/agents/{AGENT}/launch.sh; exec {ENTRYPOINT}"),
    "the demo's container": ("sibling", "mkdir -p /workspace/.git; exec /opt/plugins/dev-server/bin/demo-server"),
}


@pytest.mark.parametrize("kind", KINDS)
def test_CPX_08_SBX_36_UPX_03_the_image_booted_has_the_routes_port_and_a_tunnel_behind_it(tmp_path, kind):
    """CPX-08, SBX-36, UPX-03, SEC-97: the image, booted as root as either container is, with the uid of whoever runs the run: once its program runs, a request to the route's port on 127.0.0.1 comes to the credential proxy over a tunnel to that route of that set, made with the key of the container's own token, and its answer comes back."""
    who, boots = KINDS[kind]
    handed, routes, told = (tmp_path / n for n in ("handed", "routes", "told"))
    for folder in (handed, routes, told):
        folder.mkdir(mode=0o700)
    (handed / "token").write_text(signed(b"the key of the test's service", f"{who}@{RUN}"))
    (handed / "token").chmod(0o600)
    (routes / "routes").write_text(f"{PORT} api 1\n")
    shutil.copy(sealed.__file__, told / "sealed.py")
    (told / "proxy.py").write_text(PROXY)
    env = {"HOST_UID": str(os.getuid()), "RUN_ID": RUN, "RUN_DATE": "20260102", "RESUME": "0", "AGENT": AGENT, "ENABLED_PLUGINS": "", "DEMO_SERVER_COMMAND": f"{GETS}; exec sleep 600",
           "CLAUDE_SANDBOX_SERVICES": f"credproxy=credproxy:{PORTS['credproxy']}"}
    name = f"cs-test-route-ports-{secrets.token_hex(4)}"
    script = f"python3 /told/proxy.py {PORTS['credproxy']} & {boots}"
    real_docker.docker("run", "--detach", "--init", "--name", name, "--add-host", "credproxy:127.0.0.1", *(x for k, v in env.items() for x in ("--env", f"{k}={v}")), "--volume", f"{handed}:/run/claude-sandbox:ro",
                       "--volume", f"{routes}:/run/credential-proxy/upstream-proxy:ro", "--volume", f"{told}:/told:ro", "--entrypoint", "sh", BASE, "-c", script)
    try:
        end = time.monotonic() + 180
        while not (got := re.search(r"^GOT (.*)$", said := real_docker.docker("logs", name, check=False), re.M)) and time.monotonic() < end and real_docker.container(name)["State"]["Running"]:
            time.sleep(0.5)
        assert got, f"CPX-08: {kind}: its program did not get so far:\n{said[-3000:]}"
        assert got[1].startswith("{"), f"CPX-08: {kind}: nothing answers at the route's port: {got[1]}\n{said[-3000:]}"
        assert json.loads(got[1]) == {"who": f"{who}@{RUN}", "path": "/from-inside", "name": "upstream-proxy", "route": "api"}, f"CPX-08: {kind}: {got[1]}"
    finally:
        real_docker.docker("rm", "--force", "--volumes", name, check=False)
