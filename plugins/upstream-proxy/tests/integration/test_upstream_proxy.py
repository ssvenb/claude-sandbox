"""plugins/upstream-proxy running: a client's request through bin/forward.py's port, to host/proxy.py's
socket, to a fake upstream. What each does to a request is in ../unit/test_upstream_proxy.py."""
import http.client
import json
import os
import signal
import shutil
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from support.harness import REPO, load

PROXY = REPO / "plugins/upstream-proxy/host/proxy.py"
ENVOY_PROXY = REPO / "plugins/upstream-proxy/host/envoy_proxy.py"  # the prototype
ENVOY = shutil.which(os.environ.get("ENVOY_BIN") or "envoy")
forward = load("plugins/upstream-proxy/bin/forward.py")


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
            up.seen.append({"method": self.command, "path": self.path, "headers": self.headers,  # any case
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
    def __init__(self, dirpath, routes, auth=None, engine="python"):
        self.dir = dirpath
        (dirpath / "routes.json").write_text(json.dumps(routes))
        self.auth = dirpath / "auth.json"
        self.auth.write_text(json.dumps(AUTH if auth is None else auth))
        self.auth.chmod(0o600)
        script = ENVOY_PROXY if engine == "envoy" else PROXY
        args = [sys.executable, script, "--auth-file", self.auth, dirpath / "routes.json", dirpath]
        env = {"PATH": os.environ["PATH"], "ENVOY_BIN": ENVOY or "", "UPSTREAM_PROXY_REFRESH": "0.2"}
        self.proc = subprocess.Popen(args, env=env,
                                     stderr=subprocess.PIPE, text=True)
        names = [r["name"] for r in routes]
        deadline = time.time() + 10
        while not all((dirpath / f"{n}.sock").exists() for n in names):
            if self.proc.poll() is not None:
                raise AssertionError(f"proxy exited: {self.proc.stderr.read()}")
            assert time.time() < deadline, "proxy sockets never appeared"
            time.sleep(0.05)
        # forward.py's bridge to the api route, as the container's agent-init.sh starts it
        lsock = socket.socket()
        lsock.bind(("127.0.0.1", 0))
        lsock.listen()
        self.port = lsock.getsockname()[1]
        threading.Thread(target=forward.serve, args=({lsock: (self.port, str(dirpath / "api.sock"))},),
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
        self.proc.terminate()
        try:
            self.proc.wait(10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()


@pytest.fixture(params=["python", "envoy"])
def engine(request):
    """Each test runs against proxy.py and against the Envoy prototype."""
    if request.param == "envoy" and not ENVOY:
        pytest.skip("envoy is not installed (set ENVOY_BIN)")
    return request.param


@pytest.fixture
def start(short_tmp, engine):
    started = []

    def make(routes, **kw):
        p = Proxy(short_tmp, routes, engine=engine, **kw)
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


def test_what_the_allowlists_refuse_never_reaches_the_upstream(start, upstream):
    p = start([api_route(upstream, allowMethods=["GET"], allowPaths=["/v1/", "/models"])])
    for path in ("/v1/x", "/models", "/models/a"):
        assert p.request("GET", path)[0].status == 200
    for method, path in (("DELETE", "/v1/x"), ("GET", "/admin"), ("GET", "/modelsX"),
                         ("GET", "/v1/../admin"), ("GET", "/v1/%2e%2e/admin"), ("GET", "/v1%2F..%2Fadmin")):
        resp, _ = p.request(method, path)
        assert resp.status in (400, 403), (method, path, resp.status)
    assert [s["path"] for s in upstream.seen] == ["/v1/x", "/models", "/models/a"]


def test_a_body_over_the_cap_is_refused(start, upstream):
    p = start([api_route(upstream, maxBodyBytes=10)])
    assert p.request("POST", "/echo", body=b"x" * 11)[0].status == 413
    assert p.request("POST", "/echo", body=b"x" * 10)[0].status == 200
    assert len(upstream.seen) == 1


def test_binary_bodies_pass_byte_for_byte(start, upstream):
    p = start([api_route(upstream)])
    p.request("PUT", "/blob", body=b"http://127.0.0.1:18080", headers={"Content-Type": "application/octet-stream"})
    assert upstream.seen[0]["body"] == b"http://127.0.0.1:18080"


def test_an_unreachable_upstream_is_a_5xx(start):
    p = start([{"name": "api", "upstream": "http://127.0.0.1:9", "port": 18080}])
    assert p.request("GET", "/x")[0].status in (502, 503)


def test_a_changed_key_is_used_without_a_restart(start, upstream):
    p = start([api_route(upstream)], auth={"api": {"type": "api-key", "key": "old"}})
    p.request("GET", "/echo")
    p.auth.write_text(json.dumps({"api": {"type": "api-key", "key": "new"}}))
    deadline = time.time() + 5
    while True:
        p.request("GET", "/echo")
        if upstream.seen[-1]["headers"]["Authorization"] == "Bearer new":
            break
        assert time.time() < deadline, "the new key never reached the upstream"
        time.sleep(0.1)
    assert upstream.seen[0]["headers"]["Authorization"] == "Bearer old"


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGKILL])
def test_envoy_never_outlives_its_supervisor(short_tmp, upstream, sig):
    if not ENVOY:
        pytest.skip("envoy is not installed (set ENVOY_BIN)")
    p = Proxy(short_tmp, [api_route(upstream)], engine="envoy")
    [child] = open(f"/proc/{p.proc.pid}/task/{p.proc.pid}/children").read().split()
    os.kill(p.proc.pid, sig)
    p.proc.wait(10)
    deadline = time.time() + 10
    while os.path.exists(f"/proc/{child}") and open(f"/proc/{child}/stat").read().split()[2] != "Z":
        assert time.time() < deadline, "envoy outlived its supervisor"
        time.sleep(0.05)
