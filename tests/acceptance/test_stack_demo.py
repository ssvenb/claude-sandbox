"""How a session's demo is reached with everything real, on the services' stack (stack_host.py, stack_runs.py: a real Docker under a real systemd, the session started as every driver starts it), for step 1 of part 4.4 of stage 4: REQUIREMENTS.md › Web UI › Demo
servers behind sign-in: WEB-23, WEB-25, WEB-249, WEB-330, WEB-331; › Plugins › dev-server: DEV-50, DEV-59; SECURITY.md: SEC-112. The dev-server plugin's hook starts the demo's container, whose program is a small server in place of the project's; the web UI
server is this checkout's, as NAME, one on loopback and one off it without a login. Each case of the requirements: drivers/web/tests/acceptance/test_demos.py; the links: web/tests/e2e/acceptance/test_demo_links.py."""
import base64
import json
import shlex

import pytest

from acceptance import stack_host, stack_runs
from acceptance.stack_host import HOME, NAME, Up
from acceptance.stack_runs import Runs, container, inside, lay_out

ROLE, PORT = "coder", 5173
LOOPBACK, OPEN = 8790, 8791  # the two web UI servers' ports, on the test's own host
# At the place of dev-server's own program in the image: the demo's server, on every address of its container (DEV-63).
SERVES = r'''#!/usr/local/bin/python3
import base64, hashlib, json, os, signal, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
class Demo(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def do_GET(self):
        if self.headers.get("Upgrade", "").lower() == "websocket":
            accept = base64.b64encode(hashlib.sha1((self.headers["Sec-WebSocket-Key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
            self.send_response(101)
            for name, value in (("Upgrade", "websocket"), ("Connection", "Upgrade"), ("Sec-WebSocket-Accept", accept)):
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(b"\x81\x08the demo")
            self.wfile.flush()
            self.rfile.read(1)
            self.close_connection = True
            return
        body = json.dumps({"demo": os.environ.get("SANDBOX_DEMO_NAME"), "host": self.headers["Host"], "path": self.path}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *_):
        pass
signal.signal(signal.SIGTERM, lambda *_: os._exit(0))
ThreadingHTTPServer(("0.0.0.0", %d), Demo).serve_forever()
''' % PORT
ASK = r'''
import http.client, json, socket, sys
address, port, host, path, ws = json.loads(sys.argv[1])
c = http.client.HTTPConnection(address, port, timeout=60)
sent = {"Host": host, "Origin": "http://" + host}
if ws:
    sent |= {"Connection": "Upgrade", "Upgrade": "websocket", "Sec-WebSocket-Version": "13", "Sec-WebSocket-Key": "dGhlIHNhbXBsZSBub25jZQ=="}
try:
    c.request("GET", path, headers=sent)
    r = c.getresponse()
    if r.status == 101:
        said = b""
        while len(said) < 10 and (more := r.fp.read1(100)):
            said += more
        print(json.dumps([101, said[2:].decode()]))
    else:
        print(json.dumps([r.status, r.read().decode(errors="replace")]))
except OSError as e:
    print(json.dumps([0, repr(e)]))
'''


@pytest.fixture(scope="module")
def host():
    stack_host.needed()
    h = stack_host.Host()
    try:
        prepared = h.install_host()
        assert prepared.status == 0, prepared.said
        lay_out(h)
        program = "/opt/plugins/dev-server/bin/demo-server"
        h.sh(f"cat >{shlex.quote(h.checkout)}/Dockerfile", user=NAME, input=stack_runs.RECIPE.replace("ENTRYPOINT", f"RUN mkdir -p {program.rpartition('/')[0]} && echo {base64.b64encode(SERVES.encode()).decode()} | base64 -d >{program} && chmod 755 {program}\nENTRYPOINT"))
        h.committed("a demo's server in the image")
        h.sh(f"cat >{HOME}/.config/claude-sandbox/roles.json", user=NAME, input=json.dumps({ROLE: {"demo": True}}))
        stack_runs.project(h, stack_runs.PROJECT, {"dev-server": {"enabled": True, "command": "serve", "port": PORT}})
        h.installed = h.install()
        h.runs, h.one, h.servers = Runs(h), None, {}
        yield h
    finally:
        h.close()


@pytest.fixture
def demo(host):
    """`demo()`: the file's session with a demo, up, and the web UI's two servers, `.address` this host's own off loopback; its first use brings them up."""
    up = Up(host)

    def go():
        assert up.installed.status == 0
        if host.one is None:
            host.address = host.sh("hostname -I").split()[0]
            host.one = host.runs.start(role=ROLE)
            host.one.up()
            for name, port, args in (("loopback", LOOPBACK, ""), ("open", OPEN, f"--bind {host.address} --insecure-no-login")):
                host.sh(f"systemd-run --user --quiet --unit=web-{name} {shlex.quote(host.checkout + '/.venv/bin/python')} {shlex.quote(host.checkout + '/drivers/web/main.py')} --port {port} {args}", user=NAME)
            for at, port in (("127.0.0.1", LOOPBACK), (host.address, OPEN)):
                assert host.until(lambda: asked(host, at, port, f"{at}:{port}", "/api/projects")[0] == 200, 120), f"no web UI server at {at}:{port}: {said(host)}"  # noqa: B023
        s = host.one
        assert host.until(lambda: f"sandbox-demo-{s.run}" in stack_runs.names(host) and container(host, f"sandbox-demo-{s.run}")["State"]["Running"], 120), f"DEV-54: no demo's container runs: {stack_runs.names(host)}\n{s.said()[-2500:]}"
        return s
    return go


def said(host) -> str:
    return host.run("journalctl --user --no-pager -n 40 -u web-loopback -u web-open", user=NAME).said[-3000:]


def asked(host, address: str, port: int, name: str, path: str = "/", ws: bool = False) -> list:
    """[status, what was said] of a request made on that host, with the Host `name`; status 0 where nobody listens."""
    return json.loads(host.python(ASK, json.dumps([address, port, name, path, ws])))


def served(host, address: str, port: int, name: str) -> dict:
    """What the demo answered through the web UI server, which knows of it once the project's view has it; 502, or no listener, until then."""
    last = []

    def there():
        last[:] = asked(host, address, port, name, "/page")
        return last[0] not in (0, 502)
    host.until(there, 90)
    assert last[0] == 200 and last[1].startswith('{"demo"'), f"the demo is not reached at {address}:{port} as {name}: {last[0]} {last[1][:400]}\n{said(host)}"
    return json.loads(last[1])


def ports_of(host, name: str) -> set[int]:
    """The ports a web UI server listens on."""
    pid = host.sh(f"systemctl --user show --property MainPID --value web-{name}", user=NAME).strip()
    lines = [line.split() for line in host.sh("ss --tcp --listening --numeric --processes --no-header").splitlines() if f"pid={pid}," in line]
    return {int(words[3].rpartition(":")[2]) for words in lines}


def test_WEB_23_DEV_50_DEV_59_neither_the_agents_container_nor_the_demos_publishes_a_port(host, demo):
    """WEB-23, DEV-50, DEV-59: of a session with a demo, Docker publishes no port of the agent's container and none of the demo's, whose environment says whose demo it is (WEB-25)."""
    s = demo()
    for name in (s.agent, f"sandbox-demo-{s.run}"):
        c = container(host, name)
        assert not c["HostConfig"]["PortBindings"] and not c["HostConfig"]["PublishAllPorts"] and not any(c["NetworkSettings"]["Ports"].values()), f"WEB-23, DEV-50: {name} publishes {c['NetworkSettings']['Ports']}"
    given = inside(host, f"sandbox-demo-{s.run}", "import json, os\nprint(json.dumps(dict(os.environ)))")
    assert given.get("SANDBOX_DEMO_NAME") == f"{s.run}-{PORT}", f"WEB-25: {sorted(given)}"


def test_WEB_330_the_demo_is_reached_through_the_web_ui_server_on_loopback(host, demo):
    """WEB-330, DEV-59: the demo in its container answers a request, and a WebSocket, made to the web UI server on 127.0.0.1 with the Host <RUN_ID>-<port>.localhost:<its port>, which it gets as it came (WEB-24); another port's is none (WEB-249, SEC-112)."""
    s = demo()
    name = f"{s.run}-{PORT}.localhost:{LOOPBACK}"
    got = served(host, "127.0.0.1", LOOPBACK, name)
    assert (got["host"], got["path"]) == (name, "/page")
    assert asked(host, "127.0.0.1", LOOPBACK, name, ws=True) == [101, "the demo"]
    assert asked(host, "127.0.0.1", LOOPBACK, f"{s.run}-1.localhost")[0] == 502
    assert ports_of(host, "loopback") == {LOOPBACK}


def test_WEB_331_off_loopback_the_demo_has_a_port_of_its_own(host, demo):
    """WEB-331: the web UI server that listens on the host's address without a login listens on one port more there, at which the demo in its container answers a request and a WebSocket."""
    demo()
    assert host.until(lambda: ports_of(host, "open") - {OPEN}, 90), f"WEB-331: no port for the live demo\n{said(host)}"
    [port] = ports_of(host, "open") - {OPEN}
    name = f"{host.address}:{port}"
    assert served(host, host.address, port, name)["host"] == name
    assert asked(host, host.address, port, name, ws=True) == [101, "the demo"]


def test_WEB_249_WEB_331_SEC_112_a_session_that_has_ended_has_no_demo_any_more(host, demo):
    """WEB-249, SEC-112, WEB-331, DEV-61: a session with a demo is stopped: its demo's name is answered 502, never with the web UI's own, and the port it had off loopback is closed. (Last: the file's session ends here.)"""
    s = demo()
    name = f"{s.run}-{PORT}.localhost:{LOOPBACK}"
    served(host, "127.0.0.1", LOOPBACK, name)
    assert host.until(lambda: ports_of(host, "open") - {OPEN}, 90), "WEB-331: no port for the live demo"
    s.stop()
    s.over()
    host.one = None
    assert host.until(lambda: asked(host, "127.0.0.1", LOOPBACK, name)[0] == 502, 90), f"WEB-249: {asked(host, '127.0.0.1', LOOPBACK, name)}"
    assert asked(host, "127.0.0.1", LOOPBACK, name, "/api/state")[0] == 502, "SEC-112"
    assert host.until(lambda: ports_of(host, "open") == {OPEN}, 90), f"WEB-331: still open: {ports_of(host, 'open')}"
    assert host.until(lambda: f"sandbox-demo-{s.run}" not in stack_runs.names(host), 60), "DEV-61: the demo's container is there still"
