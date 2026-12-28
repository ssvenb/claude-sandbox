"""The web UI in containers of its own, as `./install.sh` without a flag of its brings it up: on the host's loopback (step 5.9 of stage 5; REQUIREMENTS.md › Services › The services' containers: STK-07, STK-10, STK-11, STK-13, STK-30, STK-34; › Web UI: WEB-02, WEB-330, WEB-335, WEB-340 to
WEB-343; › The runs' networks: NET-03, NET-06, NET-10, NET-11; › Installation and running: INST-26, INST-54, INST-109; SECURITY.md: SEC-84, SEC-87, SEC-107, SEC-110, SEC-112, SEC-124, SEC-127, SEC-131). On a host of the test's own with a real Docker (web_stack.py), one for the file, with one session
that has a demo (web_stack.ECHO) and VS Code (vscode_code.py). `--bind`: test_stack_web_bind.py; the sign-in: test_stack_web_sign_in.py; the web driver on many networks: test_stack_web_networks.py; VS Code itself: test_stack_vscode.py. What install.sh hands over: test_web_options.py.

It shows what step 5.9 rests on (ARCHITECTURE.md, To be shown first in stage 5): the web driver is reached over one of its networks alone; and everything goes through the web server as it came."""
import contextlib
import json
import re
import shlex
import threading

import pytest

from acceptance import stack_host
from real.acceptance.stack import web_stack
from acceptance.stack_stub import DRIVERS_IMAGE
from acceptance.stack_host import NAME, STATE, Up, confined, images
from real.acceptance.stack.stack_runs import container, names
from real.acceptance.stack.web_stack import DEMO, DEMOS, DRIVER, MARK, PORT, SERVER, SIGN_IN, WEB, addresses, answered, asked, beside, bounded, demo_name, has, listening, mounts, network, opens, places, published, types, update_command, web_run

ENVIRONMENT, TOKEN = f"{stack_host.INSIDE}/.config/claude-sandbox/environment", f"{STATE}/driver.token"
FILES = {"/assets/app-1a2b3c.js": "javascript", "/assets/app-1a2b3c.css": "text/css", "/assets/font-1a2b3c.woff2": "font", "/assets/picture-1a2b3c.svg": "image/svg+xml"}


@pytest.fixture(scope="module")
def host():
    stack_host.needed()
    h = web_stack.WebHost()
    try:
        web_stack.with_a_run(h)
        h.prepared = h.install_host()
        assert h.prepared.status == 0, h.prepared.said
        h.installed = h.install_web()
        yield h
    finally:
        h.close()


@pytest.fixture
def stack(host):
    yield Up(host)


@pytest.fixture
def run(host):
    """The file's session, up, its demo and its VS Code known to the web UI."""
    assert Up(host).installed.status == 0
    s = web_run(host)
    last = answered(host, "/", demo_name(s))
    assert last.status == 200 and json.loads(last.body)["demo"] == f"{s.run}-{DEMO}", f"WEB-330: the demo is not reached: {last}\n{said(host)}"
    last = answered(host, s.page, within=180)
    assert last.status == 200, f"WEB-108: VS Code is not reached: {last}\n{said(host)}"
    return s


def said(host) -> str:
    return host.run(f"docker logs --tail 30 {WEB}; docker logs --tail 30 {SERVER}; journalctl --no-pager -n 30 -o cat -t claude-sandbox-sandbox").said[-4000:]


def of_the_web_server(host, *more):
    """A container in the web server's own place on its networks: what is asked from there comes to the web driver as the web server's requests do."""
    return beside(host, "--network", f"container:{SERVER}", *more)


# --- what there is ------------------------------------------------------------------------------------------------------------------------------------------------

def test_STK_30_INST_109_the_web_ui_is_two_containers_and_the_orchestrator_one(stack):
    """STK-30, STK-34, INST-109, WEB-337: without a flag there run `web` and `orchestrator` from the drivers' image and `web-server` from an image of its own, and no `sign-in`; `stack.status` says that each is ready."""
    containers = stack.ask("stack.status")["result"]["containers"]
    assert {n: (c["running"], c["ready"]) for n, c in containers.items()} == dict.fromkeys(containers, (True, True)) and {"web", "web-server", "orchestrator"} <= set(containers), f"STK-30: {containers}"
    assert SIGN_IN not in names(stack) and "sign-in" not in containers, "STK-30: a sign-in that nobody asked for"
    own = stack.docker("image", "inspect", "--format", "{{.Id}}", "claude-sandbox-web-server").strip()
    drivers, found = images(stack)[DRIVERS_IMAGE], {n: container(stack, n)["Image"] for n in (WEB, DRIVER, SERVER)}
    assert found == {WEB: drivers, DRIVER: drivers, SERVER: own} and own != drivers, f"STK-30, STK-34, STK-38: {found}"


def test_STK_10_WEB_336_NET_10_the_web_server_alone_is_published_on_loopback_at_8787(stack):
    """STK-10, WEB-02, WEB-144, WEB-336, NET-10: Docker publishes the web server at 127.0.0.1:8787 and nothing else of the web UI's, no demo's port among them; no other address of the host's answers there."""
    assert {n: published(stack, n) for n in (SERVER, WEB, DRIVER)} == {SERVER: {PORT: {"127.0.0.1"}}, WEB: {}, DRIVER: {}}, f"STK-10: {published(stack, SERVER)} {published(stack, WEB)}"
    own = [a for a in stack.sh("hostname -I").split() if ":" not in a]
    assert own and opens(stack, [("127.0.0.1", PORT)]) == [("127.0.0.1", PORT)], "the check itself"
    assert opens(stack, [(a, p) for a in own for p in (PORT, *DEMOS)] + [("127.0.0.1", p) for p in DEMOS]) == [], "WEB-144: the web UI is off loopback"


def test_WEB_23_DEV_50_WEB_25_neither_the_agents_container_nor_the_demos_publishes_a_port(stack, run):
    """WEB-23, DEV-50, DEV-59, WEB-25: of a session with a demo and VS Code, Docker publishes no port of the agent's container, the demo's or VS Code's; the demo's environment says whose demo it is; another port's name of the same run is no demo's (WEB-249): 502."""
    for name in (run.agent, run.demo, run.vscode):
        c = container(stack, name)
        assert published(stack, name) == {} and not c["HostConfig"]["PublishAllPorts"] and not any(c["NetworkSettings"]["Ports"].values()), f"WEB-23, DEV-50: {name} publishes {c['NetworkSettings']['Ports']}"
    assert f"SANDBOX_DEMO_NAME={run.run}-{DEMO}" in container(stack, run.demo)["Config"]["Env"], "WEB-25"
    assert asked(stack, "/", f"{run.run}-1.localhost:{PORT}").status == 502, "WEB-249"


def test_NET_10_NET_11_each_is_on_the_networks_that_are_its_own(stack, run):
    """NET-10, NET-11, NET-03, RTM-08: the web server is on two networks: one whose other member is `web` alone, which leads nowhere and on which the host has no address, and one where it is by itself, at which it is published. `web` is on that first one, on the services', and on one of the demo's and one of VS Code's, each of which
    has besides the credential proxy at most, and on no other of the run's."""
    ours, theirs = addresses(stack, SERVER), addresses(stack, WEB)
    [shared] = set(ours) & set(theirs)
    [front] = set(ours) - {shared}
    members = lambda n: {m["Name"] for m in network(stack, n)["Containers"].values()}  # noqa: E731
    assert members(shared) == {SERVER, WEB} and members(front) == {SERVER}, f"NET-11: {shared}: {members(shared)}, {front}: {members(front)}"
    isolated(stack, shared)
    services = set(addresses(stack, "claude-sandbox-poll-1")) & set(theirs)
    assert len(services) == 1 and not services & set(ours), f"NET-10, NET-11: of the services' networks {services} is the web driver's, {services & set(ours)} the web server's"
    its = {name: set(addresses(stack, name)) & set(theirs) for name in (run.demo, run.vscode, run.agent, run.own, run.executor)}
    assert [len(its[n]) for n in (run.demo, run.vscode, run.agent, run.own, run.executor)] == [1, 1, 0, 0, 0], f"NET-03, NET-10: {its}"
    assert set(theirs) == {shared, *services, *its[run.demo], *its[run.vscode]}, f"NET-10: the web driver is on {sorted(theirs)}"
    for name in (run.demo, run.vscode):
        [n] = its[name]
        assert members(n) - {"claude-sandbox-credproxy-1"} == {name, WEB}, f"NET-03: {members(n)}"
        isolated(stack, n)


def isolated(host, name: str) -> None:
    n = network(host, name)
    blocks = [c["Subnet"] for c in n["IPAM"]["Config"]]
    own = host.sh("ip -json address")
    assert n["Internal"] and not [a for a in host.python(HAS, json.dumps(blocks), own).split()], f"RTM-08: the host is on {name}, {blocks}, or it leads outside: Internal {n['Internal']}"


HAS = """import ipaddress, json, sys
blocks = [ipaddress.ip_network(b) for b in json.loads(sys.argv[1])]
print(*(a["local"] for i in json.loads(sys.argv[2]) for a in i["addr_info"] if any(ipaddress.ip_address(a["local"]) in b for b in blocks)))"""


def test_SEC_110_SEC_107_SEC_124_each_has_nothing_to_gain_and_what_is_its_own(stack):
    """SEC-110, SEC-107, SEC-124, STK-14, SEC-129: `web` and `orchestrator` have the driver's token and the environment file, read-only, and write to /tmp alone; the web server has nothing mounted and none of the two in its environment; all three are NAME's with no capability; no token is in a definition."""
    token = stack_host.token(stack, "driver").rpartition(".")[2]
    for name in (WEB, DRIVER):
        confined(stack, name, [])
        assert mounts(stack, name) == {TOKEN: False, ENVIRONMENT: False}, f"SEC-124: {name} has mounted {mounts(stack, name)}"
    bounded(stack, SERVER)
    assert mounts(stack, SERVER) == {}, f"SEC-124: the web server has mounted {mounts(stack, SERVER)}"
    for name in (WEB, DRIVER, SERVER):
        c = json.dumps(container(stack, name))
        assert token not in c and "SANDBOX_HOST_NAME" not in c, f"SEC-124, INST-95: a secret is in the definition of {name}"


def test_STK_34_the_web_servers_image_holds_the_pages_and_names_its_commit(stack):
    """STK-34, WEB-07: no Node, npm or node_modules is in the image, no source of the pages, nothing of NAME's and no key; the pages are, and the commit it was built from; the host image has no pages (STK-05)."""
    listed = stack.sh("docker create --name cs-test-look claude-sandbox-web-server >/dev/null && docker export cs-test-look | tar -t; docker rm cs-test-look >/dev/null").splitlines()
    wrong = [f for f in listed if re.search(r"(^|/)(node|npm|npx|node_modules|package\.json|small-build\.mjs)/?$|\.tsx?$|^home/nina|(^|/)\.git/", f)]
    assert not wrong and [f for f in listed if f.endswith("app-1a2b3c.js")], f"STK-34: {wrong[:10]}"
    holds = stack.sh(f"docker create --name cs-test-look claude-sandbox-web-server >/dev/null && {{ docker export cs-test-look | tar -xO | grep -ac {stack.commit}; docker image inspect claude-sandbox-web-server | grep -c {stack.commit}; true; }}; docker rm cs-test-look >/dev/null").split()
    assert any(int(n) for n in holds), "STK-34: the image does not name the commit it was built from"


# --- the pages (WEB-340) ----------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("method", ["GET", "HEAD"])
@pytest.mark.parametrize("path", ["/", "/chat", "/panel", "/page", "/chat?project=p&run=abcdef"])
def test_WEB_340_a_page_is_handed_out_whatever_the_host(stack, path, method):
    """WEB-340, SEC-75: the page, as HTML, the same under the web UI's name and under a strange one; HEAD gives its head alone."""
    for name in (None, f"localhost:{PORT}", "evil.example", "0a1b2c.localhost"):
        got = asked(stack, path, name, method=method)
        assert got.status == 200 and got.get("Content-Type").startswith("text/html") and (MARK in got.body) is (method == "GET"), f"WEB-340: {method} {path} as {name}: {got}"


def test_WEB_340_a_file_the_pages_load_is_handed_out_with_its_type(stack):
    """WEB-340: a script, a style, a font and a picture of the build, each with its type; one that there is not is the web driver's to answer: 404, and no page."""
    for path, kind in FILES.items():
        got = asked(stack, path, "evil.example")
        assert got.status == 200 and kind in got.get("Content-Type"), f"WEB-340: {path}: {got.status} {got.headers}"
    for path in ("/assets/none.js", "/nothing"):
        got = asked(stack, path)
        assert got.status == 404 and MARK not in got.body, f"WEB-340: {path}: {got}"
    for path in ("/assets/../../etc/passwd", "/assets/..%2f..%2fetc%2fpasswd", "/../etc/nginx/nginx.conf"):  # refused by whichever of the two
        got = asked(stack, path)
        assert got.status in (400, 403, 404), f"WEB-340: {path}: {got}"


def test_SEC_84_a_plugins_page_has_its_policy_and_no_other_page_has(stack):
    """SEC-84, SEC-85: `/page` comes with a Content-Security-Policy that lets the browser load scripts from the web UI's own address alone."""
    policy = asked(stack, "/page").get("Content-Security-Policy") or ""
    rules = {words[0]: words[1:] for words in map(str.split, policy.split(";")) if words}
    assert rules.get("default-src") == ["'self'"] and set(rules.get("script-src", ["'self'"])) <= {"'self'", "'unsafe-inline'"} and not [w for w in rules.get("img-src", []) + rules.get("connect-src", []) if "//" in w], f"SEC-84: {policy!r}"


def test_WEB_340_SEC_75_everything_else_is_the_web_drivers(stack):
    """WEB-340, SEC-75, WEB-343: the API is the web driver's, under its own name; under a strange name, or with a strange Origin, it answers 403; so does a request for a page's path by another method, which is no page's."""
    assert asked(stack, "/api/state").status == 200 and json.loads(asked(stack, "/api/projects").body) is not None
    for how in ({"name": "evil.example"}, {"headers": [("Origin", "http://evil.example")]}):
        got = asked(stack, "/api/state", **how)
        assert got.status == 403, f"SEC-75: {how}: {got}"
        got = asked(stack, "/", method="POST", body="x", **how)
        assert got.status == 403 and MARK not in got.body, f"WEB-340: a POST to / with {how}: {got}"
    assert asked(stack, "/api/state", ws=True, name="evil.example").status == 403, "SEC-75: a WebSocket"


def test_WEB_340_SEC_112_a_request_under_a_demos_name_gets_no_page(stack):
    """WEB-340, SEC-112, WEB-249: under `<RUN_ID>-<port>.localhost`, of a run that there is not, every path, a page's and an asset's among them, is answered 502, and none with the web UI's own page or API."""
    for path in ("/", "/chat", "/page", "/api/state", *FILES):
        got = asked(stack, path, f"0a1b2c-5173.localhost:{PORT}")
        assert got.status == 502 and MARK not in got.body, f"SEC-112: {path}: {got}"


def test_WEB_343_STK_05_the_web_driver_in_the_stack_has_no_page(stack):
    """WEB-343, STK-05: asked past the web server, as it asks, the web driver answers no page: what it has is the API."""
    [port] = listening(stack, WEB)
    with of_the_web_server(stack) as at:
        assert asked(stack, "/api/state", f"127.0.0.1:{PORT}", "web", port, inside=at).status == 200, "the check itself: the web driver is not reached from the web server's place"
        for path in ("/", "/chat", "/assets/app-1a2b3c.js"):
            got = asked(stack, path, f"127.0.0.1:{PORT}", "web", port, inside=at)
            assert got.status in (404, 503) and MARK not in got.body, f"WEB-343: {path}: {got}"


@contextlib.contextmanager
def in_the_web_drivers_place(host):
    """web_stack.ECHO where the web server looks for the web driver, by its names and at its port, and the web driver gone: what the web server alone makes of a request. The web driver is back after it."""
    assert host.until(lambda: listening(host, WEB), 60), "the check itself: the web driver does not listen"  # it may have been brought up a moment ago
    [port], its = listening(host, WEB), json.loads(host.docker("inspect", WEB))[0]["NetworkSettings"]["Networks"]
    [shared] = set(its) & set(addresses(host, SERVER))
    names_ = {"web", *(its[shared].get("Aliases") or ())}
    host.docker("rm", "--force", WEB)
    try:
        with beside(host, "--network", shared, *(w for n in names_ for w in ("--network-alias", n))) as at:
            host.sh(f"docker exec -i {at} sh -c 'cat >/tmp/echo.py'", input=web_stack.ECHO.replace("PORT)", f"{port})"))
            host.docker("exec", "--detach", at, "python3", "-I", "/tmp/echo.py")
            assert host.until(lambda: asked(host, "/api/x").status == 200, 60), f"WEB-342: what is in the web driver's place is not asked: {asked(host, '/api/x')}"
            yield
    finally:
        host.ask("stack.up")
        host.until(lambda: asked(host, "/api/state").status == 200, 60)


# --- what goes through it (WEB-341) ---------------------------------------------------------------------------------------------------------------------------------

SENT = [("Origin", "http://x.example"), ("Cookie", "a=1; b=\"2 3\""), ("Accept-Encoding", "br;q=0.1"), ("X_under_score", "kept"), ("X-Forwarded-For", "192.0.2.7"), ("Referer", "http://x.example/x?y")]
OF_A_CONNECTION = {"connection", "content-length", "transfer-encoding", "keep-alive", "te", "upgrade"}
PATH = "/a%2Fb//c/%7Euser/?x=%20&y=a+b&z=%C3%A9"


def as_sent(got: dict, method: str, path: str, sent: list, name: str) -> None:
    came = {k.lower(): v for k, v in got["headers"]}
    assert (got["method"], got["path"]) == (method, path), f"WEB-341: {method} {path} came as {got['method']} {got['path']}"
    assert {k: came.get(k.lower()) for k, _ in sent} == dict(sent) and came["host"] == name, f"WEB-341: {came}"
    added = set(came) - {k.lower() for k, _ in sent} - {"host"} - OF_A_CONNECTION
    assert not added, f"WEB-341: headers that nobody sent: {added}"


def test_WEB_341_the_web_server_hands_a_request_and_its_answer_on_as_they_are(stack):
    """WEB-341, by a stand-in in the web driver's place: the method, the path as written (its escapes, its doubled slashes, its query) and each header, Host, Origin and Cookie among them, one with an underscore too, come unchanged, and none is added but a connection's; of the answer two cookies stay two, a policy stays, and headers that a web server would
    take as orders to itself (X-Accel-Redirect) are handed on and followed by nobody."""
    with in_the_web_drivers_place(stack):
        for method in ("GET", "PUT", "DELETE", "PROPFIND", "OPTIONS"):
            for name in ("x.example:81", "0a1b2c-5173.localhost"):
                as_sent(json.loads(asked(stack, PATH, name, method=method, headers=SENT, body="{}" if method == "PUT" else None).body), method, PATH, SENT, name)
        got = asked(stack, "/headers")
        assert got.status == 200 and json.loads(got.body)["path"] == "/headers", f"WEB-341: {got}"
        assert [v for k, v in got.headers if k.lower() == "set-cookie"] == ["a=1", "b=2"] and got.get("Content-Security-Policy") == "default-src 'none'", f"WEB-341: {got.headers}"
        assert (got.get("X-Accel-Redirect"), got.get("X-Accel-Expires"), got.get("X_Odd")) == ("/chat", "60", "kept"), f"WEB-341: {got.headers}"


def test_WEB_341_the_type_of_an_answer_comes_as_it_was_given(stack):
    """WEB-341, by the same stand-in: the Content-Type of an answer comes byte for byte, of one that names no charset too, whose page may say its own; and one that has none gets none."""
    with in_the_web_drivers_place(stack):
        assert not (other := types(lambda path: asked(stack, path, "x.example"))), f"WEB-341: {other}"
        got = asked(stack, "/typed", "x.example")
        assert got.status == 200 and got.get("Content-Type") is None, f"WEB-341: {got.headers}"


def test_WEB_341_WEB_24_the_type_of_a_demos_answer_comes_as_the_demo_gave_it(stack, run):
    """WEB-341, WEB-24: the same of a demo, through the web server and the web driver."""
    assert not (other := types(lambda path: asked(stack, path, demo_name(run)))), f"WEB-341: {other}"


def test_WEB_341_the_web_server_holds_no_part_of_a_request_or_an_answer_back(stack):
    """WEB-341, by the same stand-in: of a request whose body comes in parts, it has each part, and the client its answer to that part, before the client sends the next."""
    with in_the_web_drivers_place(stack):
        heard = json.loads(stack.python(IN_PARTS, PORT))
    assert heard == ["one", "two", "three"], f"WEB-341: {heard}"


def test_WEB_24_WEB_330_WEB_341_a_request_comes_to_the_demo_as_it_was_sent(stack, run):
    """WEB-24, WEB-330, WEB-341: through both, the web server and the web driver, to the demo by its name on localhost: the method, the path and the headers as they were sent."""
    name = demo_name(run)
    sent = [("Origin", f"http://{name}"), *SENT[1:], ("User-Agent", "a browser"), ("Accept", "*/*")]
    as_sent(json.loads(asked(stack, "/a%2Fb/c?x=%20&y=a+b", name, headers=sent).body), "GET", "/a%2Fb/c?x=%20&y=a+b", sent, name)


# Chunks sent one by one, each only once the answer to the one before was received: whoever holds a part back never gets to the end.
IN_PARTS = r"""
import json, socket, sys
s = socket.create_connection(("127.0.0.1", int(sys.argv[1])), 60)
s.sendall(b"POST /echo HTTP/1.1\r\nHost: x.example\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n")
f, heard = s.makefile("rb"), []
def chunk():
    n = int(f.readline(), 16); data = f.read(n); f.readline(); return data.decode()
try:
    for i, word in enumerate((b"one", b"two", b"three")):
        s.sendall(b"%x\r\n%s\r\n" % (len(word), word))
        while not i and f.readline() not in (b"\r\n", b""):
            pass
        heard.append(chunk())
    s.sendall(b"0\r\n\r\n")
except (OSError, ValueError) as e:
    heard.append(repr(e))
print(json.dumps(heard))
"""
# More than any buffer on the way, up and down, whole.
MUCH = r"""
import hashlib, http.client, json, os, sys
port, name, size = json.loads(sys.argv[1])
sha, block = hashlib.sha256(), os.urandom(1 << 20)
c = http.client.HTTPConnection("127.0.0.1", port, timeout=300)
c.putrequest("POST", "/sum", skip_host=True, skip_accept_encoding=True); c.putheader("Host", name); c.putheader("Content-Length", str(size)); c.endheaders()
for _ in range(size >> 20):
    c.send(block); sha.update(block)
got = json.loads(c.getresponse().read())
c = http.client.HTTPConnection("127.0.0.1", port, timeout=300)
c.request("GET", "/big/%d" % size, headers={"Host": name})
r, n = c.getresponse(), 0
while part := r.read(1 << 20):
    n += len(part)
print(json.dumps([(got["size"], got["sha256"]) == (size, sha.hexdigest()), n]))
"""


def test_WEB_341_an_upload_and_a_download_of_any_size_come_whole(stack, run):
    """WEB-341: 200 MB to the demo and 200 MB from it, which is more than the web server's container could keep in between: whole."""
    size = 200 << 20
    assert json.loads(stack.python(MUCH, json.dumps([PORT, demo_name(run), size]), timeout=600)) == [True, size], "WEB-341"


# On one WebSocket: its first word, then messages of these lengths, each echoed before the next is sent; `quiet`: that many seconds in which nothing is sent, then one more.
SOCKET = r"""
import json, socket, sys, time
from websockets.sync.client import connect
url, origin, headers, sizes, quiet, at = json.loads(sys.argv[1])
with connect(url, sock=socket.create_connection(tuple(at), 60), origin=origin, additional_headers=headers, open_timeout=60, max_size=None, ping_interval=None, compression=None) as ws:
    first, ok = ws.recv(timeout=60), []
    for n in sizes:
        ws.send(b"y" * n); ok.append(ws.recv(timeout=60) == b"y" * n)
    time.sleep(quiet)
    ws.send("again")
    print(json.dumps([first, ok, ws.recv(timeout=60)]))
"""


def socket_said(host, name: str, sizes=(), quiet: int = 0, path: str = "/ws", headers: dict | None = None, address: str = "127.0.0.1", port: int = PORT) -> list:
    place = shlex.quote(host.checkout)
    given = json.dumps([f"ws://{name}{path}", f"http://{name}", headers or {}, list(sizes), quiet, [address, port]])
    return json.loads(host.sh(f"{place}/.venv/bin/python - {shlex.quote(given)}", user=NAME, input=SOCKET, timeout=600))


def test_WEB_341_WEB_330_a_demos_websocket_carries_each_message_as_it_comes(stack, run):
    """WEB-341, WEB-330: a WebSocket to the demo by its name: its first word, then messages of 1 byte to 5 MB, each back before the next is sent."""
    assert socket_said(stack, demo_name(run), (1, 1000, 100_000, 5 << 20)) == ["ready", [True] * 4, "again"], "WEB-341"


def test_WEB_341_WEB_300_an_answer_that_begins_late_and_connections_on_which_nothing_comes(stack, run):
    """WEB-341, WEB-300: an answer that begins after 195 s comes; a WebSocket and an event stream on which nothing came for 195 s go on. (An hour of that, which WEB-341 asks for, no test waits.)"""
    found, name = {}, demo_name(run)

    def late():
        found["late"] = asked(stack, "/slow/195", name, within=300).status

    def events():
        found["events"] = asked(stack, "/events/2/195", name, within=300).body.count("data: ")

    def websocket():
        found["websocket"] = socket_said(stack, name, quiet=195)[-1]
    each = [threading.Thread(target=f) for f in (late, events, websocket)]
    [t.start() for t in each], [t.join() for t in each]
    assert found == {"late": 200, "events": 2, "websocket": "again"}, f"WEB-341: {found}"


def test_WEB_341_the_events_of_a_session_come_through(stack, run):
    """WEB-341: the session's own event stream, by which its page lives: its first events are there while the stream goes on, before anything ends it."""
    first = stack.python("""import http.client, sys
c = http.client.HTTPConnection("127.0.0.1", int(sys.argv[1]), timeout=60)
c.request("GET", sys.argv[2]); r = c.getresponse()
print(r.status, r.getheader("Content-Type"), r.fp.readline() and r.fp.readline()[:20])""", PORT, f"/api/sessions/{run.id}/events")
    assert first.startswith("200 text/event-stream"), f"WEB-341: {first}"


# --- where the web driver can be reached from (SEC-127) ---------------------------------------------------------------------------------------------------------------------

def test_SEC_127_the_web_driver_takes_connections_over_the_web_servers_network_alone(stack, run):
    """SEC-127, NET-10: at every address of the web driver's container, at the port it listens at: the web server's place gets a connection. None gets a process of the host, NAME's, root's or another user's; another container of the stack, on the services' network; the demo's and VS Code's containers; nor a container beside the demo that has
    `net_admin`, and a route of its own through the web driver's address there to the one it has on the web server's network."""
    ports = listening(stack, WEB)
    its = addresses(stack, WEB)
    [shared] = set(its) & set(addresses(stack, SERVER))
    [beside_demo] = set(its) & set(addresses(stack, run.demo))
    at_all = places(stack, WEB)
    with of_the_web_server(stack) as at:
        assert opens(stack, [(its[shared], p) for p in ports], inside=at) == [(its[shared], p) for p in ports], "the check itself: the web server does not reach it"
    for user in (NAME, "root", "otto"):
        assert opens(stack, at_all, user=user) == [], f"SEC-127: a process of the host's, {user}'s, reaches the web driver"
    for name in ("claude-sandbox-agent-1", "claude-sandbox-user-executor-1", DRIVER, run.demo, run.vscode):
        found = opens(stack, at_all, inside=name)
        assert found == [], f"SEC-127: {name} reaches the web driver at {found}"
    with beside(stack, "--network", beside_demo, "--cap-add", "NET_ADMIN", "--user", "0", image=container(stack, run.agent)["Image"]) as at:
        stack.docker("exec", at, "ip", "route", "add", f"{its[shared]}/32", "via", its[beside_demo])
        found = opens(stack, at_all, inside=at)
        assert found == [], f"SEC-127: with a route of its own a container on the demo's network reaches the web driver at {found}"


def test_SEC_127_NET_11_the_web_server_is_reached_at_its_published_port_and_by_no_container_of_a_run(stack, run):
    """NET-11: the demo's, VS Code's and the agent's containers, and the services', reach the web server at none of its addresses."""
    at_all = places(stack, SERVER)
    shared = set(addresses(stack, SERVER)) & set(addresses(stack, WEB))
    apart = [(a, p) for a, p in at_all if a in {addresses(stack, SERVER)[n] for n in shared}]
    assert opens(stack, apart) == [], "RTM-08: the host reaches the network of the two"
    for name in (run.demo, run.vscode, run.agent, "claude-sandbox-agent-1"):
        found = opens(stack, at_all, inside=name)
        assert found == [], f"NET-11: {name} reaches the web server at {found}"


def test_SEC_131_WEB_111_vs_codes_container_reaches_nothing_of_the_host(stack, run):
    """SEC-131, WEB-111: a program of the host's listens on all its addresses: VS Code's container reaches it at none of them, by no name of the host's, and has no way out; its only neighbour is the web driver's container, which it cannot open a connection to."""
    stack.sh("systemd-run --quiet --unit cs-open python3 -I -m http.server --bind 0.0.0.0 -d /srv 9573")
    try:
        own = [a for a in stack.sh("hostname -I").split() if ":" not in a]
        assert stack.until(lambda: len(opens(stack, [(a, 9573) for a in own])) == len(own), 30), "the check itself"
        found = opens(stack, [*((a, 9573) for a in own), ("host.docker.internal", 9573), ("box", 9573), ("1.1.1.1", 53)], inside=run.vscode)
        assert found == [], f"SEC-131: {found}"
    finally:
        stack.run("systemctl stop cs-open")


# --- the web driver gone, and made anew (WEB-342) -------------------------------------------------------------------------------------------------------------------------------

def test_WEB_342_NET_06_without_the_web_driver_the_pages_are_there_and_one_at_another_address_is_found(stack, run):
    """WEB-342, NET-06, WEB-330: the web driver's container is gone: a page is handed out, and the API, a demo's name and a WebSocket are answered 502, each within 10 s. It is made anew while another container has its old address: the API is there again, and so are the run's demo and its VS Code, whose networks it is on again."""
    was = addresses(stack, WEB)
    [shared] = set(was) & set(addresses(stack, SERVER))
    stack.docker("rm", "--force", WEB)
    try:
        assert MARK in asked(stack, "/").body and asked(stack, "/assets/app-1a2b3c.js").status == 200, "WEB-342: the pages are gone with the web driver"
        for how in ({"path": "/api/state"}, {"path": "/", "name": demo_name(run)}, {"path": f"{run.page}ws", "ws": True}):
            tries = [asked(stack, **how) for _ in range(3)]
            assert {t.status for t in tries} == {502} and min(t.began for t in tries) < 10, f"WEB-342: {how}: {tries}"
        with beside(stack, "--network", shared, "--ip", was[shared]):  # so that the new one cannot have it
            assert "result" in stack.ask("stack.up")
            assert addresses(stack, WEB)[shared] != was[shared], "the check itself: the web driver has its old address"
            assert stack.until(lambda: listening(stack, WEB), 60), f"the check itself: the web driver does not listen again: {said(stack)}"
            assert stack.until(lambda: asked(stack, "/api/state").status == 200, 20), f"WEB-342: not found at its new address: {asked(stack, '/api/state')}"
            for path, name in (("/", demo_name(run)), (run.page, None)):
                last = answered(stack, path, name)
                assert last.status == 200, f"NET-06: {path} {name}: {last}\n{said(stack)}"
    finally:
        stack.ask("stack.up")


def test_STK_06_NET_07_a_container_that_was_down_as_a_runs_network_went_comes_up_again(stack):
    """STK-06, STK-03, NET-07: the web driver and the credential proxy are on a network as they are on a run's, are ended, as by the machine's going down, and the network goes, as a run's does that is over: Docker itself starts neither any more. `stack.up` brings both up, and `./install.sh` with it."""
    down = (WEB, "claude-sandbox-credproxy-1")
    stack.docker("network", "create", "cs-test-of-a-run")
    for name in down:
        stack.docker("network", "connect", "cs-test-of-a-run", name)
    stack.docker("stop", *down)
    stack.docker("network", "rm", "cs-test-of-a-run")
    try:
        said = stack.ask("stack.up")
        assert "result" in said, f"STK-06: it does not come up: {said}"
        assert {"web", "credproxy"} <= set(stack.ids()) and stack.until(lambda: asked(stack, "/api/state").status == 200, 60), f"STK-06: {sorted(stack.ids())}"
    finally:
        for name in ("web", "credproxy"):
            if name not in stack.ids():
                stack.ask("stack.restart", container=name)
        stack.ask("stack.up")


# --- diagnostics ----------------------------------------------------------------------------------------------------------------------------------------------------------

def test_STK_11_SEC_87_the_lines_of_each_are_in_the_journal_and_hold_no_address_that_was_asked_for(stack):
    """STK-11, SEC-87: the web driver's lines are in the journal under `claude-sandbox-web`; whatever the web server is asked, answered or not, the query of a request is in no line of either."""
    for path in ("/api/state?secret=of-the-query", "/nothing?secret=of-the-query", "/chat?secret=of-the-query", "/%zz?secret=of-the-query"):
        asked(stack, path)
    asked(stack, "/?secret=of-the-query", f"0a1b2c-5173.localhost:{PORT}")
    assert stack.until(lambda: stack.sh("journalctl --no-pager -o cat -t claude-sandbox-web").strip(), 30), "STK-11: the web driver has no line in the journal"
    lines = stack.sh("journalctl --no-pager -o cat -t claude-sandbox-web -t claude-sandbox-web-server -t claude-sandbox-orchestrator")
    assert "of-the-query" not in lines, f"SEC-87: {[ln for ln in lines.splitlines() if 'of-the-query' in ln][:3]}"


def test_STK_01_no_unit_and_no_process_of_the_web_ui_is_on_the_host_itself(stack):
    """STK-30, INST-158: NAME has no unit of the web UI's or the orchestrator driver's, and no process of theirs runs outside a container."""
    units = stack.sh("systemctl --user list-unit-files --no-legend 'claude-sandbox*'; systemctl --user list-units --all --plain --no-legend 'claude-sandbox*'; true", user=NAME)
    assert not units.strip(), f"INST-158: {units}"
    inner = {pid for c in names(stack) for pid in stack.run(f"docker top {shlex.quote(c)} -eo pid").said.split()[1:]}
    there = [ln for ln in stack.sh("ps -eo pid,args --no-headers").splitlines() if re.search(r"drivers/(web|orchestrator)/|\bnginx\b|oauth2-proxy", ln) and ln.split()[0] not in inner and "ps -eo" not in ln]
    assert not there, f"STK-30: on the host itself: {there}"


def test_WEB_335_the_web_ui_says_its_commit_and_the_commands_that_update_it(stack):
    """WEB-335: the commit the image was built from, and `git pull` and `./install.sh`, without a flag, as none was given."""
    said_ = asked(stack, "/api/server").body
    assert stack.commit[:7] in said_ and "git pull" in said_ and "./install.sh" in said_ and not [f for f in ("--bind", "--sign-in", "--skip") if f in said_], f"WEB-335: {said_}"


# --- a change of the pages, and a driver that is skipped ------------------------------------------------------------------------------------------------------------------------

def test_STK_07_STK_13_STK_06_a_change_of_the_pages_makes_the_web_server_anew_and_nothing_else(stack):
    """STK-34, STK-06, STK-07, STK-13: the pages changed: with the next install.sh the web server's image is another, its container alone is made anew and hands out the new page, and the image of before is gone; one more run changes nothing."""
    before, image = stack.ids(), container(stack, SERVER)["Image"]
    file = shlex.quote(f"{stack.checkout}/web/small-build.mjs")
    stack.sh(f"sed -i 's/{MARK}/{MARK}, changed/' {file}", user=NAME)
    stack.committed("another page")
    assert f"{MARK}, changed" not in asked(stack, "/").body, "STK-07: an edit takes effect without ./install.sh"
    done = stack.install_web()
    assert done.status == 0, done.said[-3000:]
    now = stack.ids()
    assert {n for n in now if now[n] != before.get(n)} == {"web-server"} and set(now) == set(before), f"STK-06: made anew: {[n for n in now if now[n] != before.get(n)]}"
    assert f"{MARK}, changed" in asked(stack, "/").body, "STK-34: the page of before"
    assert image not in stack.docker("image", "ls", "--all", "--no-trunc", "--quiet"), "STK-13: the web server's image of before is there still"
    assert stack.install_web().status == 0 and stack.ids() == now, "STK-06: made anew though nothing changed"


def test_STK_34_STK_05_a_build_that_fails_stops_install_sh_and_the_stack_goes_on(stack):
    """STK-34, STK-05: the pages cannot be built: exit status 1, with what the build said; the containers and the page are those of before."""
    before, file = stack.ids(), shlex.quote(f"{stack.checkout}/web/small-build.mjs")
    stack.sh(f"cp {file} /tmp/kept-build && echo 'throw new Error(\"no pages today\")' >>{file}", user=NAME)
    try:
        done = stack.install_web()
        assert done.status == 1 and "no pages today" in done.said, f"STK-34: exit status {done.status}: {done.said[-2000:]}"
        assert stack.ids() == before and asked(stack, "/").status == 200, "STK-34: the stack is another"
    finally:
        stack.sh(f"cp /tmp/kept-build {file}", user=NAME)


def test_WEB_335_INST_161_who_pastes_the_update_command_gets_no_driver_back_that_was_skipped(stack):
    """WEB-335, INST-161, INST-26, STK-28: `--skip orchestrator`: the command that updates it has it, and `./install.sh` run with what stands there leaves the orchestrator driver out still. A run without it says that it holds no longer, and the driver is back."""
    try:
        done = stack.install_web("--skip", "orchestrator")
        assert done.status == 0 and DRIVER not in names(stack), f"INST-26: {names(stack)}: {done.said[-2000:]}"
        words = update_command(asked(stack, "/api/server"))
        assert has(words, "--skip", "orchestrator"), f"WEB-335: {words}"
        done = stack.install_web(*words)
        assert done.status == 0 and DRIVER not in names(stack), f"WEB-335: {words}: {names(stack)}: {done.said[-2000:]}"
    finally:
        done = stack.install_web()
    assert done.status == 0 and DRIVER in names(stack), f"INST-54: {names(stack)}: {done.said[-2000:]}"
    lines = [ln for ln in done.said.splitlines() if re.search(r"(^|\W)--skip\W+orchestrator\b", ln)]
    assert len(lines) == 1 and re.search(r"\bagain\b", lines[0]), f"INST-161: {lines}: {done.said[-2000:]}"


def test_INST_26_INST_54_with_skip_web_the_stack_has_no_container_of_the_web_driver(stack):
    """INST-26, INST-54, STK-28: `--skip web`: neither `web` nor `web-server` is there, the port is closed, the others go on; `stack.up` and root's unit, started as at a boot, bring none of them up; the next run without it does. (Last: the file's session is over the web UI no more.)"""
    before = stack.ids()
    try:
        done = stack.install()
        assert done.status == 0, done.said[-3000:]
        for how in (lambda: None, lambda: stack.ask("stack.up"), lambda: stack.sh("systemctl restart claude-sandbox-stack.service")):
            how()
            assert stack.ids() == {n: i for n, i in before.items() if n not in ("web", "web-server")} and stack.web == [], f"INST-54: {sorted(stack.ids())}, {stack.web}"
        assert opens(stack, [("127.0.0.1", PORT)]) == [], "INST-26: something answers at the web UI's port"
        assert not {"web", "web-server", "sign-in"} & set(stack.ask("stack.status")["result"]["containers"])
    finally:
        done = stack.install_web()
    assert done.status == 0 and asked(stack, "/").status == 200, done.said[-2000:]

