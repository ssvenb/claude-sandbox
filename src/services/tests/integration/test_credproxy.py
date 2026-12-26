"""The credential proxy running: a client's request at a route's port in a container (forward.py, started by credential-proxy.sh), over
a tunnel to the service's daemon, which adds what the user's executor reads of the user's authentications, to a fake
upstream. What each does to a request is in ../unit/test_credproxy.py."""
import http.client
import json
import os
import shutil
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from acceptance.credproxy import NAME, Forwarding, open_run, served
from acceptance.services import CREDPROXY, PORTS, Daemon, own_block, prepare, reachable, user_executor  # noqa: F401

RUN = "0a1b2c-1a2b3c4d"


# --- the running proxy ---------------------------------------------------------------------

class Upstream(ThreadingHTTPServer):
    """Records each request; answers each with a body and a Location that name itself, or, for a
    path in .redirects, with a 302 to the URL it maps to."""
    daemon_threads = True

    def __init__(self):
        self.seen, self.redirects = [], {}
        super().__init__((reachable(), 0), self.Handler)  # which the proxy may relay to (CPX-10)

    @property
    def url(self):
        return "http://%s:%s" % self.server_address[:2]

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


class Proxy:
    """The service, the run's route set served, and the forwarder of the run's agent's container."""

    def __init__(self, home, port, routes, auth):
        file = home / ".config/claude-sandbox/auth.json"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(auth))
        file.chmod(0o600)
        env = {"HOME": str(home), "PATH": os.environ["PATH"]}
        self.port, self.running = port, []
        self.running.append(Daemon(home, env, name=NAME, folder=CREDPROXY[0]).start())
        self.running.append(user_executor(home, env))
        open_run(home, RUN, env, entries=list(auth))
        served(home, f"plugin:up@{RUN}", "up", routes, env)
        self.forwarding = Forwarding(home, RUN, {"up": f"{port} api 1\n"}).ok()

    def request(self, method, path, body=None, headers=None):
        """To forward.py's port, as the agent's HTTP client in the container sends it."""
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        conn.request(method, path, body=body, headers=headers or {})
        resp = conn.getresponse()
        data = resp.read()
        conn.close()
        return resp, data

    def stop(self):
        self.forwarding.__exit__()
        for one in reversed(self.running):
            one.stop()


@pytest.fixture
def start(own_block):  # noqa: F811
    home = Path(tempfile.mkdtemp(prefix="cpi-", dir="/tmp"))
    prepare(home, {"PATH": os.environ["PATH"]})
    started = []

    def make(routes, auth=None):
        started.append(Proxy(home, own_block.first + len(PORTS), routes, auth or {"api": {"type": "api-key", "key": "k"}}))
        return started[-1]
    yield make
    for p in started:
        p.stop()
    shutil.rmtree(home, ignore_errors=True)


def api_route(upstream, **cfg):
    """What the container knows the upstream by is the route's port, whichever its forwarder listens on here."""
    return {"name": "api", "upstream": upstream.url, "port": 18080, "containers": "sandbox",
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
    other_host = elsewhere.url + "/secret"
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
