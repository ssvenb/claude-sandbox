"""A route's loopback port in the real image: a container of it booted with its token at /run/claude-sandbox, the credential proxy's address in CLAUDE_SANDBOX_SERVICES and a set's `routes` file, and with
nothing else handed; in the credential proxy's place a server of the test's own beside it in the container (sealed.py). The tests: tests/e2e/acceptance/test_route_ports.py, and a plugin's of a container of its own."""
import json
import os
import re
import secrets
import shutil
import time

from support.standins import default_agent

from acceptance import real_docker, sealed
from acceptance.services import PORTS, signed

BASE = os.environ.get("SANDBOX_E2E_IMAGE")
AGENT = os.environ.get("SANDBOX_E2E_AGENT") or default_agent()
SET = "a-set"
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


def reaches(tmp_path, who: str, boots: str) -> None:
    """A container of the caller `who` that starts with the shell's `boots`, whose program asks the route's port as it runs (GETS): the request comes to the credential proxy with its token."""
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
                       "--volume", f"{routes}:/run/credential-proxy/{SET}:ro", "--volume", f"{told}:/told:ro", "--entrypoint", "sh", BASE, "-c", script)
    try:
        end = time.monotonic() + 180
        while not (got := re.search(r"^GOT (.*)$", said := real_docker.docker("logs", name, check=False), re.M)) and time.monotonic() < end and real_docker.container(name)["State"]["Running"]:
            time.sleep(0.5)
        assert got, f"CPX-08: {who}: its program did not get so far:\n{said[-3000:]}"
        assert got[1].startswith("{"), f"CPX-08: {who}: nothing answers at the route's port: {got[1]}\n{said[-3000:]}"
        assert json.loads(got[1]) == {"who": f"{who}@{RUN}", "path": "/from-inside", "name": SET, "route": "api"}, f"CPX-08: {who}: {got[1]}"
    finally:
        real_docker.docker("rm", "--force", "--volumes", name, check=False)
