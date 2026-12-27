"""What stands in for VS Code's own program in a run's VS Code container (REQUIREMENTS.md › Web UI › VS Code): a small image in place of the plugin's, which would have some hundred MB fetched, and in it
CODE as `code`. All else is as it is in the real one: the plugin's program that the container starts, which has the port and guards it (WEB-116), its settings, its volumes and the mirror.

    CODE      `code serve-web`: serves on `--host` and `--port` (127.0.0.1 and 8000 without them, as the real one), under `--server-base-path` alone, but only two seconds after it was started, as the real one
              takes its time: who says before that that VS Code is there has its first request fail. Answers a request with its head as it came, less the page server's header (SEC-114), and a WebSocket with one
              message, WS; each it got is a line of LOG in its container: {"method", "path", "secret": the header's values, "cookie": its Cookie headers'}
    BASE      the image it runs in; RECIPE  a Dockerfile with both"""
import base64

BASE = "python:3.13-alpine"
LOG = "/tmp/code-requests"
WS = "VS Code!"
CODE = r'''#!/usr/bin/env python3
import base64, hashlib, json, sys, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
if sys.argv[1:2] != ["serve-web"]:
    sys.exit("code: only serve-web is there")
given, words = {}, sys.argv[2:]
for i, word in enumerate(words):
    if word.startswith("--"):
        name, eq, value = word[2:].partition("=")
        given[name] = value if eq else words[i + 1] if i + 1 < len(words) and not words[i + 1].startswith("--") else ""
if "socket-path" in given:
    sys.exit("code: VS Code's server is to be on the container's loopback, not on a socket (WEB-116)")
base, page = given.get("server-base-path", ""), "x-claude-sandbox-page"
class Code(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def any(self):
        with open("%(log)s", "a") as f:
            f.write(json.dumps({"method": self.command, "path": self.path, "secret": self.headers.get_all(page) or [], "cookie": self.headers.get_all("Cookie") or []}) + "\n")
        if self.headers.get("Upgrade", "").lower() == "websocket":
            accept = base64.b64encode(hashlib.sha1((self.headers["Sec-WebSocket-Key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
            self.send_response(101)
            for name, value in (("Upgrade", "websocket"), ("Connection", "Upgrade"), ("Sec-WebSocket-Accept", accept)):
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(b"\x81" + bytes([len(b"%(ws)s")]) + b"%(ws)s")
            self.wfile.flush()
            self.rfile.read(1)
            self.close_connection = True
            return
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        head = self.raw_requestline + b"".join(f"{k}: {v}\r\n".encode("latin-1") for k, v in self.headers.items() if k.lower() != page) + b"\r\n"
        self.send_response(200 if self.path.startswith(base) else 404)
        self.send_header("Content-Length", str(len(head)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(head)
    do_GET = do_HEAD = do_POST = do_PUT = do_DELETE = do_OPTIONS = any
    def log_message(self, *_):
        pass
time.sleep(2)
server = ThreadingHTTPServer((given.get("host") or "127.0.0.1", int(given.get("port") or 8000)), Code)
print("Web UI available at http://%%s:%%s%%s" %% (*server.server_address[:2], base), flush=True)
server.serve_forever()
''' % {"log": LOG, "ws": WS}
RECIPE = f"""FROM {BASE}
ENV VSCODE_COMMIT=0000000000000000000000000000000000000000
RUN echo {base64.b64encode(CODE.encode()).decode()} | base64 -d >/usr/local/bin/code && chmod 755 /usr/local/bin/code
"""
