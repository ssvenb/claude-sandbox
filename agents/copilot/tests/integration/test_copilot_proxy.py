"""The copilot agent's routes running: the core proxy (src/services/credproxy/host/proxy.py) with
what host/routes.py plans, host/credentials.py loaded into it, a fake GitHub and Copilot API behind
it. The container's side is a plain HTTP client on a connection to each route (support/routes.py), as Copilot CLI's requests
come (COPILOT_DEBUG_GITHUB_API_URL, COPILOT_API_URL)."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from interfaces.service.host import provider
from support import routes as routes_of
from support.agents import kept_login  # noqa: F401
from support.harness import load

routes = load("agents/copilot/host/routes.py")
proxy = load("src/services/credproxy/host/proxy.py")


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


def test_copilots_requests_get_the_login_that_is_kept_on_the_host(upstream, monkeypatch, kept_login):  # noqa: F811  the fixture, by name
    kept_login.text = json.dumps({"lastLoggedInUser": {"host": "https://github.com", "login": "me"}, "copilotTokens": {"https://github.com:me": "gho_real"}})
    monkeypatch.setattr(routes, "copilot_api", lambda token: "https://api.githubcopilot.com")
    planned = routes.plan(47930, {"source": "login"}, "gho_real")
    assert [(r["port"], r["name"], r["brief"]) for r in planned] == [(47930, "github-api", False), (47931, "copilot-api", False)]
    loaded = lambda path, options: proxy.load_provider(path, options, provider)  # noqa: E731
    parsed = {r["name"]: proxy._Route({**r, "upstream": upstream.url}, provider=loaded) for r in planned}

    def request(name, method, path):
        return routes_of.ask(proxy, parsed[name], method, path, b"{}" if method == "POST" else None, {"Authorization": "Bearer proxied-on-the-host"})[0].status
    assert request("github-api", "GET", "/copilot_internal/user") == 200
    assert request("copilot-api", "POST", "/chat/completions") == 200
    # The token is good for the whole GitHub API; through the proxy it reaches Copilot's part alone.
    assert request("github-api", "GET", "/user/repos") == 403
    assert request("github-api", "DELETE", "/copilot_internal/user") == 403
    assert upstream.seen == [("GET", "/copilot_internal/user", "Bearer gho_real"),
                             ("POST", "/chat/completions", "Bearer gho_real")]
