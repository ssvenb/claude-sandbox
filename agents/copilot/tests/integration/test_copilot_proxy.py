"""The copilot agent's routes running: the core proxy (src/services/credproxy/host/proxy.py) started with
what host/routes.py plans, host/credentials.py loaded into it, a fake GitHub and Copilot API behind
it. The container's side is a plain HTTP client on each route's socket, as Copilot CLI's requests
come (COPILOT_DEBUG_GITHUB_API_URL, COPILOT_API_URL)."""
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

routes = load("agents/copilot/host/routes.py")


class Upstream(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        self.seen = []
        super().__init__(("127.0.0.1", 0), self.Handler)

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server_address[1]}"

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def _any(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self.server.seen.append((self.command, self.path, self.headers.get("Authorization")))
            body = b'{"ok": true}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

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


def request(sock, method, path, headers=None):
    conn = http.client.HTTPConnection("localhost", timeout=10)
    conn.sock = socket.socket(socket.AF_UNIX)
    conn.sock.settimeout(10)
    conn.sock.connect(str(sock))
    conn.request(method, path, body=b"{}" if method == "POST" else None, headers=headers or {})
    resp = conn.getresponse()
    resp.read()
    return resp.status


def test_copilots_requests_get_your_login_on_the_host(tmp_path, short_tmp, upstream, monkeypatch):
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"lastLoggedInUser": {"host": "https://github.com", "login": "me"},
                                  "copilotTokens": {"https://github.com:me": "gho_real"}}))
    monkeypatch.setattr(routes, "copilot_api", lambda token: "https://api.githubcopilot.com")
    planned = routes.plan(47930, {"source": "login", "config": str(config)}, "gho_real")
    for r in planned:
        r["upstream"] = upstream.url
    (short_tmp / "routes.json").write_text(json.dumps(planned))
    proc = subprocess.Popen([sys.executable, REPO / "src/services/credproxy/host/proxy.py", short_tmp / "routes.json", short_tmp],
                            env={"PATH": os.environ["PATH"]}, stderr=subprocess.PIPE, text=True)
    try:
        deadline = time.time() + 10
        while not all((short_tmp / f"sandbox/{r['name']}.sock").exists() for r in planned):
            if proc.poll() is not None:
                raise AssertionError(proc.stderr.read())
            assert time.time() < deadline
            time.sleep(0.05)
        placeholder = {"Authorization": "Bearer proxied-on-the-host"}
        assert request(short_tmp / "sandbox/github.sock", "GET", "/copilot_internal/user", placeholder) == 200
        assert request(short_tmp / "sandbox/copilot-api.sock", "POST", "/chat/completions", placeholder) == 200
        # The token is good for the whole GitHub API; through the proxy it reaches Copilot's part alone.
        assert request(short_tmp / "sandbox/github.sock", "GET", "/user/repos", placeholder) == 403
        assert request(short_tmp / "sandbox/github.sock", "DELETE", "/copilot_internal/user", placeholder) == 403
        assert upstream.seen == [("GET", "/copilot_internal/user", "Bearer gho_real"),
                                 ("POST", "/chat/completions", "Bearer gho_real")]
        assert (short_tmp / "sandbox/routes").read_text() == "47930 github 0\n47931 copilot-api 0\n"
    finally:
        proc.kill()
        proc.wait()
