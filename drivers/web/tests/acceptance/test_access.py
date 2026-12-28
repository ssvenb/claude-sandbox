"""Acceptance tests of REQUIREMENTS.md's Web UI › Installation and launch, and SECURITY.md's
Web UI › Network exposure: where the web UI server listens, which Host and Origin it answers (SEC-75), the
pages unbuilt (a session's demo: test_demos.py). Each through the server's own interface: the
server started as a process (main.py), asked over HTTP with the Host and Origin a browser would send. A run's editor behind it is among the real plugins' tests: tests/real/acceptance/pages/."""
import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from support.harness import REPO, checkout, load

from acceptance import demos
from acceptance.entered import served
from acceptance.services import (BLOCKS, POLL, PORTS, SANDBOX, Block, drop_block, free,
                                 host_environment, needs_services, new_block, service_daemon)

vscode_run = load("drivers/web/tests/acceptance/vscode_run.py")
DOCKER, Running, listed = vscode_run.DOCKER, vscode_run.Running, vscode_run.listed

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")


# --- the server, started as its unit starts it -----------------------------------------------------

POLLING: dict = {}  # each HOME's polling daemon (POLL-01), which a test may start again from a checkout of its own


def polling_from(home: Path, root: Path) -> None:
    """HOME's polling daemon, and the user's job executor beside it, started again from the checkout `root`, as their units
    would run them there:
    its jobs run that checkout's plugins (SEC-28); none where the checkout has no unit for it."""
    old = POLLING.pop(home, None)
    if old is not None:
        old.stop()
    POLLING[home] = service_daemon(home, POLL, {**os.environ, "HOME": str(home)}, root=root)


@pytest.fixture
def home():
    """A HOME with a short path (the services' sockets are under it): one project, "proj", entered (acceptance/entered.py), and the host services' environment file. The services the server
    started are stopped at the end."""
    needs_services()
    block = new_block()
    path = Path(tempfile.mkdtemp(prefix="sbt-", dir="/tmp"))
    settings = path / ".config/claude-sandbox"
    (settings / "projects").mkdir(parents=True)
    (settings / "settings.json").write_text(json.dumps({"groups": ["work"]}))
    (settings / "projects/proj.json").write_text(json.dumps({"group": "work"}))
    # The sandbox service goes by the Docker of its own environment, whatever a run's says (RTM-02): the stand-in a test puts in HOME's bin/ and whose engine
    # it links as HOME's engine.sock; until then none, and never this machine's.
    its = {"PATH": f"{path}/bin:{os.environ['PATH']}", "HOME": str(path), "CLAUDE_SANDBOX_BROKER": "", "DOCKER_HOST": f"unix://{path}/engine.sock"}
    host_environment(path, its)
    # The sandbox service's daemon (the session daemon) of this HOME, as its unit has it answer
    # (INST-142: no process of the sandbox starts one).
    sandbox = service_daemon(path, SANDBOX, {**os.environ, **its})
    # And its polling service's, where the checkout has its unit (POLL-01: no client starts one).
    POLLING[path] = service_daemon(path, POLL, {**os.environ, "HOME": str(path)})
    credentials = served(path, {**os.environ, **its}, REPO)
    yield path
    for d in (sandbox, POLLING.pop(path, None), credentials):
        if d is not None:
            d.stop()
    drop_block(block)
    shutil.rmtree(path, ignore_errors=True)


class Started:
    """A server process: `.port` where it said it listens, or `.said` what it said where it stopped."""

    def __init__(self, proc, line):
        self.proc, self.line = proc, line
        self.port = int(line.split()[1].rsplit(":", 1)[1]) if line.startswith("Sandboxes: http://") else None
        self.said = line


@pytest.fixture
def server(home):
    """`server(*args, env={}, main=...)`: the web UI server started in `home` with these arguments
    (none of --port added), and `main` the main.py to run (another checkout's)."""
    started = []

    def start(*args, env=None, main=REPO / "drivers/web/main.py"):
        base = {k: v for k, v in os.environ.items()
                if k not in ("INVOCATION_ID",) and not k.startswith(("SANDBOX_", "XDG_"))}
        base.update({"HOME": str(home), "CLAUDE_SANDBOX_BROKER": "", **(env or {})})
        proc = subprocess.Popen([sys.executable, str(main), *map(str, args)], stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, stdin=subprocess.DEVNULL, env=base)
        started.append(proc)
        line = proc.stdout.readline()
        if not line:
            proc.wait(30)
            return Started(proc, proc.stderr.read())
        return Started(proc, line)
    yield start
    for proc in started:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()


def free_port() -> int:
    """A port of the test's own block (services.py) that is no service's: one the kernel picked, let go again, it may give another process meanwhile."""
    port = BLOCKS[-1].first + len(PORTS)
    assert port < BLOCKS[-1].first + Block.SIZE and free(port), f"the check itself: {port} is taken"
    return port


def ask(port, path="/api/projects", host=None, origin=None, method="GET", body=None, address="127.0.0.1", **headers):
    """One request as a browser sends it, the Host (default 127.0.0.1:<port>) and Origin set as
    given: (status, body text, headers)."""
    c = http.client.HTTPConnection(address, port, timeout=40)
    sent = {"Host": host if host is not None else f"127.0.0.1:{port}", **headers}
    if origin is not None:
        sent["Origin"] = origin
    if body is not None:
        sent["Content-Type"] = "application/json"
        body = json.dumps(body)
    try:
        c.request(method, path, body, sent)
        r = c.getresponse()
        return r.status, r.read().decode(errors="replace"), r.headers
    finally:
        c.close()


def ipv4_addresses() -> list[str]:
    """This machine's IPv4 addresses off loopback."""
    try:
        out = subprocess.run(["hostname", "-I"], capture_output=True, text=True, timeout=5).stdout
    except OSError:
        return []
    return [a for a in out.split() if ":" not in a and not a.startswith("127.")]


def still_there(before: list[str]) -> list[str]:
    """Those of `before`, taken before the server started, that the machine still has: a Docker network of another test's comes and goes, its address with it."""
    now = ipv4_addresses()
    return [a for a in before if a in now]


# --- Installation and launch: where it listens -----------------------------------------------------

def test_WEB_02_without_port_the_server_listens_on_8787(server):
    """WEB-02: no --port: the server listens on port 8787, serving the web UI on http://127.0.0.1:8787."""
    with socket.socket() as s:
        try:
            s.bind(("127.0.0.1", 8787))
        except OSError:
            pytest.skip("port 8787 is taken on this machine")
    started = server()
    assert started.port == 8787, started.said
    assert started.line.startswith("Sandboxes: http://127.0.0.1:8787"), started.line
    status, _, _ = ask(8787)
    assert status == 200


def test_WEB_03_port_N_is_the_port_it_listens_on(server):
    """WEB-03: --port N: the server listens on port N."""
    port = free_port()
    started = server("--port", port)
    assert started.port == port, started.said
    assert ask(port)[0] == 200


@pytest.mark.parametrize("bind", ["127.0.0.1", "localhost"])
def test_WEB_255_bind_a_loopback_host_listens_there(server, bind):
    """WEB-255: --bind HOST (one WEB-13 lets through, loopback): the server listens on HOST."""
    started = server("--port", 0, "--bind", bind)
    assert started.port, started.said
    assert ask(started.port)[0] == 200
    for address in ipv4_addresses():  # loopback alone
        with pytest.raises(OSError):
            socket.create_connection((address, started.port), timeout=2).close()


def test_WEB_255_WEB_14_bind_0_0_0_0_listens_on_every_IPv4_interface(server):
    """WEB-255, WEB-14: --bind 0.0.0.0 --insecure-no-login: the server listens on every IPv4
    interface, so it answers on each of the machine's addresses (its Host that address, WEB-242)."""
    addresses = ipv4_addresses()
    if not addresses:
        pytest.skip("this machine has no IPv4 address off loopback")
    started = server("--port", 0, "--bind", "0.0.0.0", "--insecure-no-login")
    assert started.port, started.said
    assert ask(started.port)[0] == 200
    for address in addresses:
        try:
            status, said, _ = ask(started.port, host=f"{address}:{started.port}", address=address)
        except OSError as e:
            assert not still_there([address]), (address, e)
            continue
        assert status == 200, (address, said)


@pytest.mark.parametrize("bind", ["192.0.2.1", "no-such-name.invalid"])
def test_WEB_13_bind_off_loopback_without_insecure_no_login_is_refused(server, bind):
    """WEB-13: --bind an address off loopback, or a name that resolves to no address, without
    --insecure-no-login: the server refuses to start, naming `./install.sh --sign-in` and --insecure-no-login,
    with exit status 2."""
    started = server("--port", 0, "--bind", bind)
    assert started.port is None, started.line
    assert started.proc.returncode == 2, started.said
    assert "./install.sh --sign-in" in started.said and "--insecure-no-login" in started.said, started.said


# --- Network exposure: the Host and Origin it answers (SEC-75) -------------------------------------

@pytest.fixture
def loopback(server):
    started = server("--port", 0, "--allow-host", "a.test", "--allow-host", "b.test", "--allow-host", ".example.com")
    assert started.port, started.said
    return started.port


def test_WEB_242_its_own_loopback_names_are_accepted_with_or_without_a_port(loopback):
    """WEB-242: a Host, without its port, 127.0.0.1 or localhost is accepted ([::1]: the next test)."""
    for host in ("127.0.0.1", f"127.0.0.1:{loopback}", "localhost", f"localhost:{loopback}", "localhost:1"):
        status, said, _ = ask(loopback, host=host)
        assert status == 200, (host, said)


def test_WEB_242_its_own_ipv6_loopback_name_is_accepted_with_or_without_a_port(loopback):
    """WEB-242: a Host, without its port, [::1] (as a browser puts http://[::1]:<port>/ in it) is
    accepted."""
    for host in ("[::1]", f"[::1]:{loopback}"):
        status, said, _ = ask(loopback, host=host)
        assert status == 200, (host, status, said[:300])


def test_WEB_242_bind_ipv6_loopback_is_loopback_the_machines_host_name_not_accepted(server):
    """WEB-242 (WEB-255): --bind ::1 is loopback: the server listens on ::1 (without
    --insecure-no-login, WEB-13) and accepts [::1], 127.0.0.1 and localhost as the Host, not the
    machine's host name."""
    try:
        socket.create_server(("::1", 0), family=socket.AF_INET6).close()
    except OSError:
        pytest.skip("this machine has no IPv6 loopback")
    started = server("--port", 0, "--bind", "::1")
    assert started.port, f"--bind ::1 did not start the server listening on ::1 (WEB-255): {started.said[-500:]}"
    for host in ("[::1]", f"[::1]:{started.port}", "127.0.0.1", "localhost"):
        status, said, _ = ask(started.port, host=host, address="::1")
        assert status == 200, (host, status, said[:300])
    name = socket.gethostname()
    if name not in ("localhost", "127.0.0.1"):
        for host in (name, f"{name}.local"):
            assert ask(started.port, host=host, address="::1")[0] == 403, host


def test_WEB_242_SEC_75_on_loopback_the_machines_host_name_is_not_accepted(loopback):
    """WEB-242, SEC-75: --bind loopback (the default): the machine's host name is none of the names
    accepted, so a request with it as its Host is answered 403."""
    name = socket.gethostname()
    if name in ("localhost", "127.0.0.1"):
        pytest.skip("this machine's host name is localhost")
    for host in (name, f"{name}.local", f"{name}:{loopback}"):
        assert ask(loopback, host=host)[0] == 403, host


def test_WEB_242_off_loopback_the_hosts_names_and_any_ipv4_address_are_accepted(server, home):
    """WEB-242: --bind 0.0.0.0: the host's name, as the environment file has it (INST-88: in the server's container the machine says another), <host name>.local and any IPv4 address
    written as its four numbers, whether or not the server finds it on an interface of its own, are accepted, besides 127.0.0.1 and localhost; a name that only looks like one is not."""
    file = home / ".config/claude-sandbox/environment"
    file.write_text("SANDBOX_HOST_NAME=the-users-host\n")
    addresses = ipv4_addresses()
    started = server("--port", 0, "--bind", "0.0.0.0", "--insecure-no-login")
    assert started.port, started.said
    name = "the-users-host"
    for host in ("127.0.0.1", "localhost", name, f"{name}.local", f"{name}:{started.port}", *still_there(addresses), "192.0.2.7", "192.0.2.7:8787", "10.255.0.1"):
        status, said, _ = ask(started.port, host=host)
        assert status == 200, f"WEB-242: {host}: {said}"
    for host in ("evil.example", "192.0.2.7.evil.example", "192.0.2", "192.0.2.256", "1.192.0.2.7", "192.0.2.7x"):
        assert ask(started.port, host=host)[0] == 403, f"SEC-75: {host}"


def test_WEB_242_WEB_336_a_bind_address_that_is_the_hosts_alone_is_accepted_as_a_name(server):
    """WEB-242, WEB-336, WEB-05: --bind HOST, --port and --allow-host as install.sh was given them: HOST, with whatever port, is a name of the server's; another address of the host's is none."""
    if (address := demos.own_address()) is None:
        pytest.skip("this machine has no IPv4 address off loopback")
    started = server("--port", 0, "--bind", address, "--insecure-no-login", "--allow-host", "a.test")
    assert started.port, started.said
    for host in (address, f"{address}:1", "a.test", "localhost"):
        assert ask(started.port, host=host, address=address)[0] == 200, f"WEB-242: {host}"
    assert ask(started.port, host="192.0.2.7", address=address)[0] == 403


def test_WEB_242_bind_a_name_accepts_that_name(server):
    """WEB-242: --bind NAME off loopback (with --insecure-no-login): NAME is accepted as a Host too."""
    name = socket.gethostname()
    try:
        address = socket.gethostbyname(name)
    except OSError:
        pytest.skip("this machine's host name resolves to no address")
    if address.startswith("127."):
        pytest.skip("this machine's host name is loopback")
    started = server("--port", 0, "--bind", name, "--insecure-no-login")
    assert started.port, started.said
    status, said, _ = ask(started.port, host=f"{name}:{started.port}", address=address)
    assert status == 200, said


def test_WEB_05_each_allow_host_name_is_accepted_with_or_without_a_port(loopback):
    """WEB-05: --allow-host given twice: a Host, without its port, of either name is accepted; another
    name is not (SEC-75)."""
    for host in ("a.test", "a.test:443", "b.test", f"b.test:{loopback}"):
        status, said, _ = ask(loopback, host=host)
        assert status == 200, (host, said)
    for host in ("c.test", "a.test.evil.example", "xa.test"):
        assert ask(loopback, host=host)[0] == 403, host


def test_WEB_122_allow_host_dot_domain_accepts_any_name_under_it(loopback):
    """WEB-122: --allow-host .example.com: any Host that, without its port, ends in .example.com is
    accepted, but one of a demo's form, which is answered as a demo's (WEB-249) and never with the web UI's
    own; one that merely contains it, or ends in it without the dot, is not."""
    for host in ("a.example.com", "x.y.example.com:8443", "box.example.com"):
        status, said, _ = ask(loopback, host=host)
        assert status == 200, (host, said)
    for host in ("example.com.evil.example", "evilexample.com", "example.com.", "evil.example"):
        assert ask(loopback, host=host)[0] == 403, host
    status, said, _ = ask(loopback, host="0a1b2c-3000.box.example.com:8443")
    assert status == 502, f"WEB-122, WEB-249: a demo's name under it is answered {status}: {said[:300]}"
    # Under .example.com itself, which is no name the server accepts: 502 or SEC-75's 403, not said which.
    status, said, _ = ask(loopback, host="0a1b2c-3000.example.com")
    assert status in (403, 502), f"WEB-122: a demo's name is answered {status}: {said[:300]}"


@pytest.mark.parametrize("host", ["evil.example", "evil.example:8787", "127.0.0.1.evil.example", ""])
def test_SEC_75_a_foreign_host_is_answered_403_and_acted_on_not(loopback, host):
    """SEC-75: a request whose Host is no name the server accepts (DNS rebinding) is answered 403 and
    not acted on: the session it asks for is not started."""
    status, _, _ = ask(loopback, "/api/sessions", host=host, method="POST", body={"project": "proj", "kind": "run"})
    assert status == 403
    for path in ("/", "/chat", "/api/state", "/plugins/a-plugin/0a1b2c/"):
        assert ask(loopback, path, host=host)[0] == 403, path
    status, said, _ = ask(loopback, "/api/state")
    assert status == 200 and json.loads(said)["sessions"] == [], said


@pytest.mark.parametrize("origin", ["http://evil.example", "https://evil.example", "http://localhost:{port}",
                                    "http://127.0.0.1:1", "null", "http://127.0.0.1:{port}.evil.example"])
def test_SEC_75_an_origin_other_than_its_hosts_is_answered_403_and_acted_on_not(loopback, origin):
    """SEC-75: a request whose Origin is other than http://<its Host> or https://<its Host> (another
    site's page) is answered 403 and not acted on."""
    origin = origin.format(port=loopback)
    status, _, _ = ask(loopback, "/api/sessions", origin=origin, method="POST", body={"project": "proj", "kind": "run"})
    assert status == 403
    assert ask(loopback, "/api/projects", origin=origin)[0] == 403
    status, said, _ = ask(loopback, "/api/state")
    assert status == 200 and json.loads(said)["sessions"] == [], said


def test_SEC_75_an_origin_of_its_own_host_is_answered(loopback):
    """SEC-75: an Origin http://<its Host> or https://<its Host> (behind a TLS proxy) is let through."""
    for host in (f"127.0.0.1:{loopback}", "a.test", "box.example.com"):
        for scheme in ("http", "https"):
            status, said, _ = ask(loopback, host=host, origin=f"{scheme}://{host}")
            assert status == 200, (host, scheme, said)


def test_SEC_75_a_websocket_from_another_origin_or_host_is_refused(loopback):
    """SEC-75: a WebSocket whose Origin or Host the server does not accept is not opened (closed with
    1008 before it is accepted: the browser sees the handshake refused, 403)."""
    for origin, host in (("http://evil.example", None), (None, "evil.example")):
        status, said, _ = ask(loopback, "/plugins/a-plugin/0a1b2c/", host=host, origin=origin, **UPGRADE)
        assert status == 403, (origin, host, status, said)


UPGRADE = {"Connection": "Upgrade", "Upgrade": "websocket", "Sec-WebSocket-Version": "13",
           "Sec-WebSocket-Key": "dGhlIHNhbXBsZSBub25jZQ=="}


# --- Installation and launch: the pages not built --------------------------------------------------

def test_WEB_09_unbuilt_pages_are_answered_503_naming_how_to_build_them(server, tmp_path):
    """WEB-09: a checkout whose web pages are not built (no web/dist): a request for a page (/,
    /chat, /panel, /page) that SEC-75 lets through is answered 503 with a text naming
    `npm ci && npm run build` in web; one SEC-75 refuses stays 403."""
    made = checkout(tmp_path / "checkout").with_the_pages_driver()
    assert not (made.root / "web/dist").exists()
    started = server("--port", 0, main=made.root / "drivers/web/main.py")
    assert started.port, started.said
    for path in ("/", "/chat", "/panel", "/page"):
        status, said, _ = ask(started.port, path)
        assert status == 503, (path, status, said)
        assert "npm ci && npm run build" in said and "web" in said, said
    assert ask(started.port, "/", host="evil.example")[0] == 403


def test_WEB_11_panel_and_page_are_answered_with_the_pages_as_chat_is(server, tmp_path):
    """WEB-11: the web UI picks its page by the address: /panel (a session's panel in a tab of its own)
    and /page (a plugin's page for a session) are answered as / and /chat are, with the built pages'
    index.html, the page picked by the browser from the rest of the address."""
    made = checkout(tmp_path / "checkout").with_the_pages_driver()
    (made.root / "web/dist").mkdir(parents=True)
    (made.root / "web/dist/index.html").write_text("<!doctype html><title>the pages</title><div id=root></div>")
    started = server("--port", 0, main=made.root / "drivers/web/main.py")
    assert started.port, started.said
    for path in ("/", "/chat", "/panel", "/page"):
        status, said, _ = ask(started.port, path)
        assert (status, said) == (200, "<!doctype html><title>the pages</title><div id=root></div>"), (path, status, said[:300])


# What the build of the pages makes for them to load (WEB-340): by its suffix, its type.
FILES = {"assets/index-a1b2.js": "javascript", "assets/index-a1b2.css": "css", "assets/letters-a1b2.woff2": "font", "favicon.svg": "svg"}


def test_WEB_343_SEC_75_a_server_of_a_checkout_hands_out_the_pages_beside_it(server, tmp_path):
    """WEB-343, WEB-340: started from a checkout, the server answers a GET and a HEAD for a page (/, /chat, /panel, /page), a query behind it or not, and for each file of web/dist that the pages load, itself; to a request that SEC-75 lets through alone:
    another Host, or another site's Origin, is answered 403 and gets nothing of them. A POST to a page is answered with no page."""
    made = checkout(tmp_path / "checkout").with_the_pages_driver()
    built = made.root / "web/dist"
    (built / "assets").mkdir(parents=True)
    page = "<!doctype html><title>the pages</title>"
    (built / "index.html").write_text(page)
    for file in FILES:
        (built / file).write_text(f"this is {file}")
    started = server("--port", 0, main=made.root / "drivers/web/main.py")
    assert started.port, started.said
    wanted = {**{path: (page, "text/html") for path in ("/", "/chat", "/panel", "/page", "/chat?x=1")}, **{f"/{file}": (f"this is {file}", kind) for file, kind in FILES.items()}}
    for path, (text, kind) in wanted.items():
        for method in ("GET", "HEAD"):
            status, said, headers = ask(started.port, path, method=method)
            assert (status, said) == (200, text if method == "GET" else "") and kind in headers["Content-Type"], f"WEB-343: {method} {path}: {status} {headers['Content-Type']} {said[:200]}"
        for refused in ({"host": "evil.example"}, {"origin": "https://evil.example"}):
            status, said, _ = ask(started.port, path, **refused)
            assert status == 403 and text not in said, f"SEC-75: {path} with {refused}: {status} {said[:200]}"
    status, said, _ = ask(started.port, "/", method="POST", body={})
    assert status in (404, 405) and page not in said, f"WEB-340: a POST is answered with a page: {status}"
