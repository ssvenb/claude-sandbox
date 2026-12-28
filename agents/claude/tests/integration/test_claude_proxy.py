"""The claude agent's routes running: the core proxy (src/services/credproxy/host/proxy.py) with what
host/routes.py plans, host/credentials.py loaded into it, a fake upstream behind it. The container's
side is a plain HTTP client on a connection to the route (support/routes.py)."""
import http.client
import json
import threading
import time
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from support import routes as routes_of
from support.harness import load

routes = load("agents/claude/host/routes.py")
proxy = load("src/services/credproxy/host/proxy.py")


class Upstream(ThreadingHTTPServer):
    """Records each request; answers a stream of three events, flushed one by one."""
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

        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self.server.seen.append({"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}, "body": body})
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()  # no length: the stream ends with the connection
            for i in range(3):
                self.wfile.write(f"event: e{i}\ndata: {{}}\n\n".encode())
                self.wfile.flush()
                time.sleep(0.2)
            self.close_connection = True


@pytest.fixture
def upstream():
    up = Upstream()
    threading.Thread(target=up.serve_forever, daemon=True).start()
    yield up
    up.shutdown()


@pytest.fixture
def host(tmp_path):
    """Your ~/.claude with a login, and ~/.claude.json with a remote MCP server that has a token."""
    claude_dir = tmp_path / ".claude"
    claude_dir.mkdir()
    later = int((time.time() + 3600) * 1000)
    (claude_dir / ".credentials.json").write_text(json.dumps({
        "claudeAiOauth": {"accessToken": "sk-ant-oat-real", "refreshToken": "r", "expiresAt": later},
        "mcpOAuth": {"linear|1": {"serverName": "linear", "serverUrl": "https://mcp.linear.app/mcp",
                                  "accessToken": "mcp-real", "expiresAt": later}}}))
    (tmp_path / ".claude.json").write_text(json.dumps({"mcpServers": {
        "linear": {"type": "http", "url": "https://mcp.linear.app/mcp", "headers": {"X-Team": "core"}}}}))
    return claude_dir


def started(planned, upstream):
    """The planned routes, each sent to the fake upstream instead: connect(name), a connection of a client's to one."""
    parsed = {r["name"]: proxy._Route({**r, "upstream": upstream.url}) for r in planned}

    def connect(name):
        conn = http.client.HTTPConnection("localhost")
        conn.sock = routes_of.connect(proxy, parsed[name])
        return conn
    return connect


def plan(host, **mcp):
    args = types.SimpleNamespace(first_port=47920, dir=str(host), home=str(host.parent), token=None, login=True,
                                 mcp=json.dumps(mcp))
    return routes.plan(args, core=proxy)


def test_claudes_requests_get_your_login_on_the_host_and_stream_back(host, upstream):
    planned = plan(host)
    connect = started(planned["routes"], upstream)
    conn = connect("anthropic")
    conn.request("POST", "/v1/messages?beta=true", body=b'{"model": "x"}',
                 headers={"Authorization": "Bearer proxied-on-the-host", "Content-Type": "application/json",
                          "anthropic-beta": "oauth-2025-04-20"})
    resp = conn.getresponse()
    assert resp.status == 200 and resp.getheader("Transfer-Encoding") == "chunked"
    first = resp.readline()
    arrived = time.time()
    rest = resp.read()
    assert first == b"event: e0\n" and time.time() - arrived > 0.2  # the first event came before the last was sent
    assert rest.count(b"event:") == 2
    [seen] = upstream.seen
    assert seen["headers"]["authorization"] == "Bearer sk-ant-oat-real"
    assert seen["headers"]["anthropic-beta"] == "oauth-2025-04-20"  # the client's own headers go on

    # Nothing but the API Claude Code calls: not the account's other endpoints, no way around the prefix.
    for path in ("/api/oauth/profile", "/v1/messages/../organizations", "/v1/files"):
        conn = connect("anthropic")
        conn.request("POST", path, body=b"{}")
        assert conn.getresponse().status == 403
    assert len(upstream.seen) == 1


def test_an_allowed_mcp_server_gets_its_headers_and_token_on_the_host(host, upstream):
    planned = plan(host, servers=["linear"])
    assert planned["mcpServers"] == {"linear": {"type": "http", "url": "http://127.0.0.1:47922/mcp"}}
    connect = started(planned["routes"], upstream)
    conn = connect("mcp-linear")
    conn.request("POST", "/mcp", body=b'{"jsonrpc": "2.0"}', headers={"Content-Type": "application/json"})
    assert conn.getresponse().read().count(b"event:") == 3
    [seen] = upstream.seen
    assert (seen["headers"]["authorization"], seen["headers"]["x-team"]) == ("Bearer mcp-real", "core")
    conn = connect("mcp-linear")
    conn.request("POST", "/other", body=b"{}")
    assert conn.getresponse().status == 403


def test_a_connector_reaches_claude_ais_mcp_proxy_with_your_login_and_its_session(host, upstream, monkeypatch):
    """What the run's Claude Code sends a connector (its config entry's URL and headers) reaches the
    proxy with your login and the session headers claude.ai's MCP proxy wants (issue #190)."""
    monkeypatch.setattr(routes, "list_connectors", lambda token: [{"id": "mcpsrv_02Notion", "display_name": "Notion"}])
    planned = plan(host, connectors=["Notion"])
    entry = planned["mcpServers"]["claude_ai_Notion"]
    assert entry["url"] == "http://127.0.0.1:47921/v1/mcp/mcpsrv_02Notion"
    connect = started(planned["routes"], upstream)
    conn = connect("claude-connectors")
    conn.request("POST", "/v1/mcp/mcpsrv_02Notion", body=b'{"jsonrpc": "2.0"}',
                 headers={"Content-Type": "application/json", **entry["headers"]})
    assert conn.getresponse().read().count(b"event:") == 3
    [seen] = upstream.seen
    assert seen["headers"]["authorization"] == "Bearer sk-ant-oat-real"
    session = entry["headers"]["X-Mcp-Client-Session-Id"]
    assert (seen["headers"]["x-mcp-client-session-id"], seen["headers"]["x-claude-code-session-id"]) == (session, session)
