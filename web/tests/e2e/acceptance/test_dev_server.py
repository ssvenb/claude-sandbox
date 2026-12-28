"""Acceptance: REQUIREMENTS.md › Web UI › Development server (WEB-118) and SECURITY.md › Web UI ›
Development server (SEC-76): `npm run dev` in web, as a developer runs it, next to a stand-in for the
web UI server on 127.0.0.1:8787 that records each request it gets (a WebSocket upgrade answered with
101). Asked over HTTP on port 5173. Skipped without npm or web/node_modules, or with either port taken."""
import http.client
import http.server
import os
import shutil
import signal
import socket
import subprocess
import threading
import time

import pytest
from support.harness import REPO

WEB = REPO / "web"
DEV, SERVER = 5173, 8787
EVIL = "http://evil.example"


def taken(port, host="127.0.0.1"):
    """Whether something listens on `port` at `host` (a name: at any of its addresses)."""
    for family, kind, proto, _, address in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM):
        with socket.socket(family, kind, proto) as s:
            if s.connect_ex(address) == 0:
                return True
    return False


@pytest.fixture(scope="module")
def stand_in():
    """The web UI server's stand-in on 127.0.0.1:8787: .seen, each request's (method, path, Origin)."""
    if taken(SERVER):
        pytest.skip(f"port {SERVER} is taken")
    seen = []

    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def answer(self):
            seen.append((self.command, self.path, self.headers.get("Origin")))
            if (self.headers.get("Upgrade") or "").lower() == "websocket":
                self.send_response(101)
                self.send_header("Upgrade", "websocket")
                self.send_header("Connection", "Upgrade")
                self.send_header("Sec-WebSocket-Accept", "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=")
                self.end_headers()
                self.wfile.flush()
                time.sleep(0.5)
                self.close_connection = True
                return
            body = b'{"from": "the web UI server"}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_GET = do_POST = answer

        def log_message(self, *a):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", SERVER), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    server.seen = seen
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture(scope="module")
def dev(stand_in):
    """`npm run dev` in web, up on port 5173: the name to ask it by (localhost)."""
    if not shutil.which("npm") or not (WEB / "node_modules").is_dir():
        pytest.skip("no npm or no web/node_modules: `npm ci` in web")
    if taken(DEV, "localhost"):
        pytest.skip(f"port {DEV} is taken")
    proc = subprocess.Popen(["npm", "run", "dev"], cwd=WEB, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, start_new_session=True,
                            env={**os.environ, "BROWSER": "none", "CI": "1"})
    try:
        for _ in range(600):
            if proc.poll() is not None:
                pytest.fail(f"npm run dev ended: {proc.stdout.read()}")
            if taken(DEV, "localhost"):
                break
            time.sleep(0.1)
        else:
            pytest.fail(f"npm run dev is not on port {DEV} after 60 s")
        yield "localhost"
    finally:
        os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(10)


def ask(host, path, origin=None, method="GET", upgrade=False):
    """(status, body) of a request to the development server, with that Origin (None: none)."""
    headers = {"Host": f"{host}:{DEV}"}
    if origin:
        headers["Origin"] = origin
    if upgrade:
        headers.update({"Upgrade": "websocket", "Connection": "Upgrade", "Sec-WebSocket-Version": "13",
                        "Sec-WebSocket-Key": "dGhlIHNhbXBsZSBub25jZQ=="})
    c = http.client.HTTPConnection("127.0.0.1" if host == "127.0.0.1" else host, DEV, timeout=15)
    try:
        c.request(method, path, body=b"{}" if method == "POST" else None, headers=headers)
        r = c.getresponse()
        return r.status, (b"" if r.status == 101 else r.read()).decode(errors="replace")
    except (ConnectionError, http.client.HTTPException, OSError) as e:
        return None, str(e)  # closed on us: refused
    finally:
        c.close()


def reached(stand_in, path):
    return [s for s in stand_in.seen if s[1] == path]


def test_WEB_118_the_pages_are_served_with_hot_reload_on_port_5173(dev):
    """WEB-118: `npm run dev` serves the pages on port 5173, with hot reload (Vite's client in the page)."""
    status, body = ask(dev, "/")
    assert status == 200, body
    assert "/@vite/client" in body, body[:500]


@pytest.mark.parametrize("path", ["/api/state", "/plugins/a-plugin/abc123/"])
@pytest.mark.parametrize("origin", [None, f"http://localhost:{DEV}"])
def test_WEB_118_api_and_plugins_requests_are_passed_on_to_the_web_ui_server(dev, stand_in, path, origin):
    """WEB-118: a request for /api or /plugins, with no Origin or the development server's own, is
    passed on to the web UI server at http://127.0.0.1:8787."""
    q = f"{path}{'&' if '?' in path else '?'}t={time.monotonic_ns()}"
    status, body = ask(dev, q, origin)
    assert status == 200 and "the web UI server" in body, (status, body)
    assert reached(stand_in, q)


def test_WEB_118_own_origin_by_address_is_passed_on(dev, stand_in):
    """WEB-118, SEC-76: the page opened as http://127.0.0.1:5173 sends that Origin: its own, passed on."""
    q = f"/api/state?t={time.monotonic_ns()}"
    status, body = ask("127.0.0.1", q, f"http://127.0.0.1:{DEV}", method="POST")
    if status is None and "refused" in body.lower():
        pytest.skip("the development server does not listen on 127.0.0.1 here (localhost is ::1)")
    assert status == 200 and reached(stand_in, q), (status, body)


def test_WEB_118_websockets_under_plugins_are_passed_on(dev, stand_in):
    """WEB-118: a WebSocket for /plugins, from the development server's own origin, is passed on."""
    q = f"/plugins/a-plugin/abc123/ws?t={time.monotonic_ns()}"
    status, body = ask(dev, q, f"http://localhost:{DEV}", upgrade=True)
    assert status == 101, (status, body)
    assert reached(stand_in, q)


@pytest.mark.parametrize("method", ["GET", "POST"])
@pytest.mark.parametrize("path", ["/api/state", "/plugins/a-plugin/abc123/"])
def test_SEC_76_a_request_from_another_origin_is_refused_and_not_passed_on(dev, stand_in, path, method):
    """SEC-76: a request for /api or /plugins whose Origin is not the development server's own is
    refused, and the web UI server never sees it."""
    q = f"{path}{'&' if '?' in path else '?'}t={time.monotonic_ns()}"
    status, body = ask(dev, q, EVIL, method=method)
    time.sleep(0.2)
    assert not reached(stand_in, q), f"passed on to the web UI server (answered {status})"
    assert status is None or status >= 400, (status, body)


def test_SEC_76_a_websocket_from_another_origin_is_refused_and_not_passed_on(dev, stand_in):
    """SEC-76: a WebSocket for /plugins whose Origin is another site's is refused, not passed on."""
    q = f"/plugins/a-plugin/abc123/ws?t={time.monotonic_ns()}"
    status, body = ask(dev, q, EVIL, upgrade=True)
    time.sleep(0.2)
    assert not reached(stand_in, q), f"passed on to the web UI server (answered {status})"
    assert status != 101, (status, body)


def test_SEC_76_another_port_on_localhost_is_another_origin(dev, stand_in):
    """SEC-76: http://localhost:8080 (another page on this machine) is not the development server's own."""
    q = f"/api/state?t={time.monotonic_ns()}"
    status, body = ask(dev, q, "http://localhost:8080", method="POST")
    time.sleep(0.2)
    assert not reached(stand_in, q), f"passed on to the web UI server (answered {status})"
