#!/usr/bin/env python3
"""The stand-in's server. `serve.py`: its page's, on the port it is handed on standard input, which answers nobody without the secret (SEC-113); `serve.py PORT`: what runs
in a container of its own."""
import http.server
import json
import sys

handed = {"port": int(sys.argv[1]), "secret": None} if sys.argv[1:] else json.loads(sys.stdin.readline())


class Page(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        known = handed["secret"] is None or self.headers.get("X-Claude-Sandbox-Page") == handed["secret"]
        said = f"a-plugin at {self.path}\n".encode() if known else b""
        self.send_response(200 if known else 403)
        self.send_header("Content-Length", str(len(said)))
        self.end_headers()
        self.wfile.write(said)

    def log_message(self, *args):
        pass


server = http.server.ThreadingHTTPServer(("" if sys.argv[1:] else "127.0.0.1", handed["port"]), Page)
print(json.dumps({"host": "127.0.0.1", "port": server.server_port}), flush=True)
server.serve_forever()
