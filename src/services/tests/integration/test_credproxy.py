"""The core credential proxy running: a client's request through forward.py's port, to proxy.py's
socket, to a fake upstream. What each does to a request is in ../unit/test_credproxy.py."""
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

PROXY = REPO / "src/services/credproxy/host/proxy.py"
forward = load("src/services/credproxy/container/forward.py")


# --- the running proxy ---------------------------------------------------------------------

class Upstream(ThreadingHTTPServer):
    """Records each request; answers each with a body and a Location that name itself, or, for a
    path in .redirects, with a 302 to the URL it maps to."""
    daemon_threads = True

    def __init__(self):
        self.seen, self.redirects = [], {}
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
            up.seen.append({"method": self.command, "path": self.path, "headers": dict(self.headers),
                            "body": body})
            if self.path in up.redirects:
                self.send_response(302)
                self.send_header("Location", up.redirects[self.path])
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            data = json.dumps({"self": f"{up.url}/echo"}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Location", f"{up.url}/next")
            self.end_headers()
            self.wfile.write(data)

        def __getattr__(self, name):
            if name.startswith("do_"):
                return self._any
            raise AttributeError(name)


def serving():
    up = Upstream()
    threading.Thread(target=up.serve_forever, daemon=True).start()
    return up


@pytest.fixture
def upstream():
    up = serving()
    yield up
    up.shutdown()


@pytest.fixture
def elsewhere():
    """Another host the same credential is good for, e.g. prod next to a dev upstream."""
    up = serving()
    yield up
    up.shutdown()


AUTH = {"api": {"type": "api-key", "key": "k"}}


class Proxy:
    def __init__(self, dirpath, routes, auth=None):
        self.dir = dirpath
        (dirpath / "routes.json").write_text(json.dumps(routes))
        self.auth = dirpath / "auth.json"
        self.auth.write_text(json.dumps(AUTH if auth is None else auth))
        self.auth.chmod(0o600)
        args = [sys.executable, PROXY, "--auth-file", self.auth, dirpath / "routes.json", dirpath]
        self.proc = subprocess.Popen(args, env={"PATH": os.environ["PATH"]},
                                     stderr=subprocess.PIPE, text=True)
        names = [r["name"] for r in routes]
        deadline = time.time() + 10
        while not all((dirpath / f"sandbox/{n}.sock").exists() for n in names):
            if self.proc.poll() is not None:
                raise AssertionError(f"proxy exited: {self.proc.stderr.read()}")
            assert time.time() < deadline, "proxy sockets never appeared"
            time.sleep(0.05)
        # forward.py's bridge to the api route, as the container's credential-proxy.sh starts it
        lsock = socket.socket()
        lsock.bind(("127.0.0.1", 0))
        lsock.listen()
        self.port = lsock.getsockname()[1]
        threading.Thread(target=forward.serve, args=({lsock: (self.port, str(dirpath / "sandbox/api.sock"))},),
                         daemon=True).start()

    def request(self, method, path, body=None, headers=None):
        """To forward.py's port, as the agent's HTTP client in the container sends it."""
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.request(method, path, body=body, headers=headers or {})
        resp = conn.getresponse()
        data = resp.read()
        conn.close()
        return resp, data

    def stop(self):
        self.proc.kill()
        self.proc.wait()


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


def test_a_redirect_to_another_host_is_handed_back_not_followed_with_the_credential(start, upstream, elsewhere):
    other_host = elsewhere.url.replace("127.0.0.1", "localhost") + "/secret"  # 127.0.0.1 is the upstream's
    upstream.redirects["/login"] = other_host
    p = start([api_route(upstream)])
    resp, _ = p.request("GET", "/login")
    assert resp.status == 302 and resp.getheader("Location") == other_host
    assert [s["path"] for s in upstream.seen] == ["/login"] and elsewhere.seen == []


def test_a_redirect_on_the_upstreams_own_host_is_handed_back_too(start, upstream):
    upstream.redirects["/old"] = f"{upstream.url}/new"
    p = start([api_route(upstream)])
    resp, _ = p.request("GET", "/old")
    assert (resp.status, resp.getheader("Location")) == (302, "http://127.0.0.1:18080/new")
    assert [s["path"] for s in upstream.seen] == ["/old"]
