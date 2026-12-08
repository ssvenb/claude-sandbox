"""The deepseek agent's route running: the core proxy (src/services/credproxy/host/proxy.py) started
with what host.sh plans, a fake DeepSeek API behind it. The container's side is a plain HTTP client
on the route's socket, as dsh's requests come (DEEPSEEK_BASE_URL, DEEPSEEK_API_KEY the placeholder)."""
import http.client
import json
import os
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from support.harness import REPO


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


def request(sock, method, path):
    conn = http.client.HTTPConnection("localhost", timeout=10)
    conn.sock = socket.socket(socket.AF_UNIX)
    conn.sock.connect(str(sock))
    conn.request(method, path, body=b"{}" if method == "POST" else None, headers={"x-api-key": "proxied-on-the-host"})
    resp = conn.getresponse()
    resp.read()
    return resp.status


def test_dsh_requests_get_your_key_on_the_host(sb, short_tmp):
    auth = sb.tmp / "auth.json"
    auth.write_text(json.dumps({"ds": {"type": "api-key", "key": "sk-real"}}))
    auth.chmod(0o600)
    # What host.sh plans: its routes, as credential_proxy_serve is handed them.
    # not run: this test starts the proxy itself
    sb.bash(f'credential_proxy_serve() {{ printf "%s" "$2" > "{short_tmp}/routes.json"; }}\nagent_host_stage',
                  AGENT="deepseek", DEEPSEEK_AUTH="ds", SANDBOX_AUTH_FILE=auth, XDG_STATE_HOME=sb.tmp / "state").ok()
    up = Upstream()
    threading.Thread(target=up.serve_forever, daemon=True).start()
    planned = json.loads((short_tmp / "routes.json").read_text())
    planned[0]["upstream"] = f"http://127.0.0.1:{up.server_address[1]}"
    (short_tmp / "routes.json").write_text(json.dumps(planned))
    proc = subprocess.Popen([sys.executable, REPO / "src/services/credproxy/host/proxy.py", "--auth-file", auth,
                             short_tmp / "routes.json", short_tmp], env={"PATH": os.environ["PATH"]},
                            stderr=subprocess.PIPE, text=True)
    sock = short_tmp / "sandbox/deepseek.sock"
    try:
        deadline = time.time() + 10
        while not sock.exists():
            if proc.poll() is not None:
                raise AssertionError(proc.stderr.read())
            assert time.time() < deadline
            time.sleep(0.05)
        assert request(sock, "POST", "/anthropic/v1/messages") == 200
        assert request(sock, "GET", "/models") == 200
        assert request(sock, "POST", "/v1/tools/search") == 200
        assert request(sock, "GET", "/user/balance") == 403  # the key reaches what dsh needs alone
        assert request(sock, "PUT", "/anthropic/v1/messages") == 403
        assert up.seen == [("POST", "/anthropic/v1/messages", "sk-real"), ("GET", "/models", "sk-real"),
                           ("POST", "/v1/tools/search", "sk-real")]
    finally:
        proc.kill()
        proc.wait()
        up.shutdown()
