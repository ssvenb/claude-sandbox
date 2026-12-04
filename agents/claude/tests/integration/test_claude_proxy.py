"""The claude agent's routes running: the core proxy (src/services/credproxy/host/proxy.py) started with what
host/routes.py plans, host/credentials.py loaded into it, a fake upstream behind it. The container's
side is a plain HTTP client on the route's socket."""
import http.client
import json
import os
import socket
import subprocess
import sys
import threading
import time
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from support.harness import REPO, load

routes = load("agents/claude/host/routes.py")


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


def start(sock_dir, planned, upstream):
    """proxy.py with the planned routes, each sent to the fake upstream instead."""
    for r in planned:
        r["upstream"] = upstream.url
    (sock_dir / "routes.json").write_text(json.dumps(planned))
    proc = subprocess.Popen([sys.executable, REPO / "src/services/credproxy/host/proxy.py", sock_dir / "routes.json", sock_dir],
                            env={"PATH": os.environ["PATH"]}, stderr=subprocess.PIPE, text=True)
    deadline = time.time() + 10
    while not all((sock_dir / f"sandbox/{r['name']}.sock").exists() for r in planned):
        if proc.poll() is not None:
            raise AssertionError(f"proxy exited: {proc.stderr.read()}")
        assert time.time() < deadline, "proxy sockets never appeared"
        time.sleep(0.05)
    return proc


def connect(path):
    conn = http.client.HTTPConnection("localhost", timeout=10)
    conn.sock = socket.socket(socket.AF_UNIX)
    conn.sock.settimeout(10)
    conn.sock.connect(str(path))
    return conn


def plan(host, **mcp):
    args = types.SimpleNamespace(port=47920, dir=str(host), home=str(host.parent), token=None, login=True,
                                 mcp=json.dumps(mcp))
    return routes.plan(args, core=load("src/services/credproxy/host/proxy.py"))


def test_claudes_requests_get_your_login_on_the_host_and_stream_back(host, upstream, short_tmp):
    planned = plan(host)
    proc = start(short_tmp, planned["routes"], upstream)
    try:
        conn = connect(short_tmp / "sandbox/anthropic.sock")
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
            conn = connect(short_tmp / "sandbox/anthropic.sock")
            conn.request("POST", path, body=b"{}")
            assert conn.getresponse().status == 403
        assert len(upstream.seen) == 1
    finally:
        proc.kill()
        proc.wait()


def test_an_allowed_mcp_server_gets_its_headers_and_token_on_the_host(host, upstream, short_tmp):
    planned = plan(host, servers=["linear"])
    assert planned["mcpServers"] == {"linear": {"type": "http", "url": "http://127.0.0.1:47922/mcp"}}
    proc = start(short_tmp, planned["routes"], upstream)
    try:
        conn = connect(short_tmp / "sandbox/mcp-linear.sock")
        conn.request("POST", "/mcp", body=b'{"jsonrpc": "2.0"}', headers={"Content-Type": "application/json"})
        assert conn.getresponse().read().count(b"event:") == 3
        [seen] = upstream.seen
        assert (seen["headers"]["authorization"], seen["headers"]["x-team"]) == ("Bearer mcp-real", "core")
        conn = connect(short_tmp / "sandbox/mcp-linear.sock")
        conn.request("POST", "/other", body=b"{}")
        assert conn.getresponse().status == 403
    finally:
        proc.kill()
        proc.wait()


def test_a_connector_reaches_claude_ais_mcp_proxy_with_your_login_and_its_session(host, upstream, short_tmp,
                                                                                   monkeypatch):
    """What the run's Claude Code sends a connector (its config entry's URL and headers) reaches the
    proxy with your login and the session headers claude.ai's MCP proxy wants (issue #190)."""
    monkeypatch.setattr(routes, "list_connectors", lambda token: [{"id": "mcpsrv_02Notion", "display_name": "Notion"}])
    planned = plan(host, connectors=["Notion"])
    entry = planned["mcpServers"]["claude_ai_Notion"]
    assert entry["url"] == "http://127.0.0.1:47921/v1/mcp/mcpsrv_02Notion"
    proc = start(short_tmp, planned["routes"], upstream)
    try:
        conn = connect(short_tmp / "sandbox/claude-connectors.sock")
        conn.request("POST", "/v1/mcp/mcpsrv_02Notion", body=b'{"jsonrpc": "2.0"}',
                     headers={"Content-Type": "application/json", **entry["headers"]})
        assert conn.getresponse().read().count(b"event:") == 3
        [seen] = upstream.seen
        assert seen["headers"]["authorization"] == "Bearer sk-ant-oat-real"
        session = entry["headers"]["X-Mcp-Client-Session-Id"]
        assert (seen["headers"]["x-mcp-client-session-id"], seen["headers"]["x-claude-code-session-id"]) == (session, session)
    finally:
        proc.kill()
        proc.wait()
