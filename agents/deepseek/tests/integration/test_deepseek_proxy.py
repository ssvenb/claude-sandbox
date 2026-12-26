"""The deepseek agent's route running: the core proxy (src/services/credproxy/host/proxy.py) with
what agent.py plans, a fake DeepSeek API behind it. The container's side is a plain HTTP client
on a connection to the route (support/routes.py), as dsh's requests come (DEEPSEEK_BASE_URL, DEEPSEEK_API_KEY the placeholder)."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from support import routes as routes_of
from support.harness import load

from interfaces.plugin.host import api

proxy = load("src/services/credproxy/host/proxy.py")


class Upstream(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        self.seen = []
        super().__init__(("127.0.0.1", 0), self.Handler)

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def _any(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self.server.seen.append((self.command, self.path, self.headers.get("x-api-key")))
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

        do_GET = do_POST = do_DELETE = _any


def test_dsh_requests_get_your_key_on_the_host(sb, monkeypatch):
    auth = sb.tmp / "auth.json"
    auth.write_text(json.dumps({"ds": {"type": "api-key", "key": "sk-real"}}))
    auth.chmod(0o600)
    # What agent.py plans: its routes, as credential_proxy_serve is handed them (not run: this test
    # has the proxy itself answer).
    planned = []

    def serve(helpers, instance, routes):
        planned.extend(routes)
    monkeypatch.setattr(api.credproxy, "credential_proxy_serve", serve)
    sb.agent(AGENT="deepseek", DEEPSEEK_AUTH="ds", SANDBOX_SETTINGS_DIR=sb.tmp, XDG_STATE_HOME=sb.tmp / "state").ok()
    up = Upstream()
    threading.Thread(target=up.serve_forever, daemon=True).start()
    monkeypatch.setattr(proxy, "AUTH_FILE", str(auth))
    route = proxy._Route({**planned[0], "upstream": f"http://127.0.0.1:{up.server_address[1]}"})

    def request(method, path):
        return routes_of.ask(proxy, route, method, path, b"{}" if method == "POST" else None, {"x-api-key": "proxied-on-the-host"})[0].status
    try:
        assert request("POST", "/anthropic/v1/messages") == 200
        assert request("GET", "/models") == 200
        assert request("POST", "/v1/tools/search") == 200
        assert request("GET", "/user/balance") == 403  # the key reaches what dsh needs alone
        assert request("PUT", "/anthropic/v1/messages") == 403
        assert up.seen == [("POST", "/anthropic/v1/messages", "sk-real"), ("GET", "/models", "sk-real"),
                           ("POST", "/v1/tools/search", "sk-real")]
    finally:
        up.shutdown()
