"""plugins/upstream-proxy running: host/proxy.py in front of a fake upstream, and bin/forward.py
bridging connections to its sockets."""
import http.client
import json
import os
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from support.harness import REPO, load

PROXY = REPO / "plugins/upstream-proxy/host/proxy.py"


# --- the running proxy ---------------------------------------------------------------------

class Upstream(ThreadingHTTPServer):
    """Records each request; answers by path."""
    daemon_threads = True

    def __init__(self):
        self.seen = []
        self.token_requests = 0
        super().__init__(("127.0.0.1", 0), self.Handler)

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server_address[1]}"

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def _any(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            up = self.server
            if self.path == "/token":
                up.token_requests += 1
                return self._send(200, {"access_token": f"oauth-{up.token_requests}", "expires_in": 3600})
            up.seen.append({"method": self.command, "path": self.path, "headers": dict(self.headers),
                            "body": body})
            if self.path.startswith("/missing"):
                return self._send(404, {"error": "nope"})
            if self.path.startswith("/binary"):
                return self._send(200, up.url.encode(), "application/octet-stream")
            self._send(200, {"self": f"{up.url}/echo"}, extra={"Location": f"{up.url}/next"})

        def _send(self, code, body, ctype="application/json", extra=None):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def __getattr__(self, name):
            if name.startswith("do_"):
                return self._any
            raise AttributeError(name)


@pytest.fixture
def upstream():
    up = Upstream()
    threading.Thread(target=up.serve_forever, daemon=True).start()
    yield up
    up.shutdown()


class UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, path):
        super().__init__("localhost", timeout=10)
        self.unix_path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(10)
        self.sock.connect(str(self.unix_path))


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


AUTH = {"api": {"type": "api-key", "key": "k"}}


class Proxy:
    def __init__(self, dirpath, routes, auth=None, env=None):
        self.dir = dirpath
        (dirpath / "routes.json").write_text(json.dumps(routes))
        self.auth = dirpath / "auth.json"
        self.auth.write_text(json.dumps(AUTH if auth is None else auth))
        self.auth.chmod(0o600)
        args = [sys.executable, PROXY, "--auth-file", self.auth, dirpath / "routes.json", dirpath]
        self.proc = subprocess.Popen(args, env={"PATH": os.environ["PATH"], **(env or {})},
                                     stderr=subprocess.PIPE, text=True)
        names = [r["name"] for r in routes]
        deadline = time.time() + 10
        while not all((dirpath / f"{n}.sock").exists() for n in names):
            if self.proc.poll() is not None:
                raise AssertionError(f"proxy exited: {self.proc.stderr.read()}")
            assert time.time() < deadline, "proxy sockets never appeared"
            time.sleep(0.05)

    def request(self, method, path, name="api", body=None, headers=None):
        conn = UnixHTTPConnection(self.dir / f"{name}.sock")
        conn.request(method, path, body=body, headers=headers or {})
        resp = conn.getresponse()
        data = resp.read()
        conn.close()
        return resp, data

    def stop(self):
        self.proc.kill()
        self.proc.wait()
        return self.proc.stderr.read()


@pytest.fixture
def start(short_tmp):
    started = []

    def make(routes, **kw):
        p = Proxy(short_tmp, routes, **kw)
        started.append(p)
        return p
    yield make
    for p in started:
        p.stop()


def api_route(upstream, **cfg):
    return {"name": "api", "upstream": upstream.url, "port": 18080,
            "auth": {"credential": "api"}, **cfg}


def test_credentials_are_injected_and_the_clients_are_dropped(start, upstream):
    p = start([api_route(upstream)], auth={"api": {"type": "api-key", "key": "from-auth-json"}})
    resp, _ = p.request("GET", "/echo?q=1", headers={"Authorization": "Bearer placeholder",
                                                      "X-Api-Key": "placeholder", "X-Trace": "kept"})
    assert resp.status == 200
    [seen] = upstream.seen
    assert seen["path"] == "/echo?q=1"
    assert seen["headers"]["Authorization"] == "Bearer from-auth-json"
    assert "X-Api-Key" not in seen["headers"]
    assert seen["headers"]["X-Trace"] == "kept"
    assert seen["headers"]["Host"] == upstream.url.removeprefix("http://")


def test_a_route_without_a_credential_still_drops_the_clients_placeholder(start, upstream):
    p = start([api_route(upstream, auth={})])
    p.request("POST", "/chat/completions", body=b"{}", headers={"Authorization": "Bearer sk-via-proxy"})
    [seen] = upstream.seen
    assert "Authorization" not in seen["headers"]


def test_urls_are_rewritten_both_ways(start, upstream):
    p = start([api_route(upstream)])
    body = json.dumps({"callback": "http://127.0.0.1:18080/hook"})
    resp, data = p.request("POST", "/echo", body=body, headers={
        "Content-Type": "application/json", "Referer": "http://127.0.0.1:18080/page"})
    seen = upstream.seen[0]
    assert json.loads(seen["body"]) == {"callback": f"{upstream.url}/hook"}
    assert seen["headers"]["Referer"] == f"{upstream.url}/page"
    assert json.loads(data) == {"self": "http://127.0.0.1:18080/echo"}
    assert resp.getheader("Location") == "http://127.0.0.1:18080/next"
    assert int(resp.getheader("Content-Length")) == len(data)


def test_binary_bodies_pass_byte_for_byte(start, upstream):
    p = start([api_route(upstream)])
    payload = b"http://127.0.0.1:18080"
    _, data = p.request("PUT", "/binary", body=payload, headers={"Content-Type": "application/octet-stream"})
    assert upstream.seen[0]["body"] == payload
    assert data == upstream.url.encode()


def test_request_body_rewrite_ignores_header_case(start, upstream):
    """Node's fetch sends lowercase header names; the rewritten body must still arrive whole."""
    p = start([api_route(upstream, localUrl="http://api.local")])
    body = '{"cb": "http://api.local/hook"}'
    p.request("POST", "/echo", body=body,
              headers={"content-type": "application/json", "content-length": str(len(body))})
    assert json.loads(upstream.seen[0]["body"]) == {"cb": f"{upstream.url}/hook"}


def test_allowlists_refuse_without_reaching_the_upstream(start, upstream):
    p = start([api_route(upstream, allowMethods=["GET"], allowPaths=["/echo"])])
    assert p.request("GET", "/echo")[0].status == 200
    for method, path in (("DELETE", "/echo"), ("GET", "/admin")):
        resp, data = p.request(method, path)
        assert resp.status == 403
        assert "not permitted" in json.loads(data)["error"]
    assert len(upstream.seen) == 1


def test_any_method_is_relayed_without_an_allowlist(start, upstream):
    p = start([api_route(upstream)])
    assert p.request("PURGE", "/echo")[0].status == 200
    assert upstream.seen[0]["method"] == "PURGE"


def test_oversized_bodies_are_refused(start, upstream):
    p = start([api_route(upstream, maxBodyBytes=10)])
    assert p.request("POST", "/echo", body=b"x" * 11)[0].status == 413
    assert p.request("POST", "/echo", body=b"x" * 10)[0].status == 200


def test_upstream_errors_pass_through(start, upstream):
    p = start([api_route(upstream)])
    resp, data = p.request("GET", "/missing")
    assert (resp.status, json.loads(data)) == (404, {"error": "nope"})


def test_unreachable_upstream_is_a_502(start):
    p = start([{"name": "api", "upstream": f"http://127.0.0.1:{free_port()}"}])
    resp, data = p.request("GET", "/")
    assert resp.status == 502 and "could not reach" in data.decode()


def test_a_credential_gone_since_the_start_is_a_502(start, upstream):
    p = start([api_route(upstream)])
    p.auth.write_text("{}")  # taken out of auth.json while the proxy runs
    resp, data = p.request("GET", "/echo")
    assert resp.status == 502 and "credentials" in data.decode()
    assert upstream.seen == []


def test_oauth2_route_mints_once_for_many_requests(start, upstream):
    p = start([api_route(upstream, auth={"credential": "idp"})],
              auth={"idp": {"type": "oauth2-client", "tokenUrl": f"{upstream.url}/token", "clientId": "i", "clientSecret": "s"}})
    p.request("GET", "/echo")
    p.request("GET", "/echo")
    assert [s["headers"]["Authorization"] for s in upstream.seen] == ["Bearer oauth-1"] * 2
    assert upstream.token_requests == 1


def test_each_route_gets_its_own_socket(start, upstream):
    p = start([api_route(upstream), {"name": "other", "upstream": upstream.url}])
    p.request("GET", "/echo", name="other")
    assert "Authorization" not in upstream.seen[0]["headers"]
    assert oct((p.dir / "other.sock").stat().st_mode & 0o777) == "0o666"


@pytest.mark.parametrize("routes, message", [
    ([{"name": "api", "upstream": "http://x", "allowMethods": []}], "allowMethods is empty"),
    ([{"name": "x" * 120, "upstream": "http://x"}], "socket path too long"),
    ([{"name": "api", "upstream": "http://x", "auth": {"credential": "nobody"}}],
     "route 'api': auth.credential 'nobody' needs the authentications file"),
])
def test_bad_routes_fail_the_start(short_tmp, routes, message):
    (short_tmp / "routes.json").write_text(json.dumps(routes))
    done = subprocess.run([sys.executable, PROXY, short_tmp / "routes.json", short_tmp],
                          capture_output=True, text=True, timeout=10)
    assert done.returncode != 0 and message in done.stderr


forward = load("plugins/upstream-proxy/bin/forward.py")


def unix_echo(path):
    srv = socket.socket(socket.AF_UNIX)
    srv.bind(str(path))
    srv.listen()

    def loop():
        while True:
            conn, _ = srv.accept()
            with conn:
                while data := conn.recv(1024):
                    conn.sendall(data)
    threading.Thread(target=loop, daemon=True).start()
    return srv


def recv_all(sock):
    chunks = []
    while data := sock.recv(4096):
        chunks.append(data)
    return b"".join(chunks)


def start_serve(sock_path):
    lsock = socket.socket()
    lsock.bind(("127.0.0.1", 0))
    lsock.listen()
    port = lsock.getsockname()[1]
    threading.Thread(target=forward.serve, args=({lsock: (port, str(sock_path))},), daemon=True).start()
    return port


def test_connections_are_bridged_to_the_socket(short_tmp):
    unix_echo(short_tmp / "r.sock")
    port = start_serve(short_tmp / "r.sock")
    with socket.create_connection(("127.0.0.1", port), timeout=5) as c:
        c.sendall(b"ping")
        c.shutdown(socket.SHUT_WR)
        assert recv_all(c) == b"ping"


def test_missing_host_socket_drops_the_connection(short_tmp):
    port = start_serve(short_tmp / "absent.sock")
    with socket.create_connection(("127.0.0.1", port), timeout=5) as c:
        assert recv_all(c) == b""


def test_a_taken_port_fails_the_start(monkeypatch, capsys, short_tmp):
    taken = socket.socket()
    taken.bind(("127.0.0.1", 0))
    taken.listen()
    port = taken.getsockname()[1]
    monkeypatch.setattr(sys, "argv", ["forward.py", "--log", str(short_tmp / "log"), f"{port}=/x.sock"])
    assert forward.main() == 1
    assert f"cannot listen on 127.0.0.1:{port}" in capsys.readouterr().err
    taken.close()
