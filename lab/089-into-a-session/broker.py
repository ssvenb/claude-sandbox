#!/usr/bin/env python3
"""A stand-in of a plugin's broker that lets itself be used: it connects to whatever the request names, and says what answered. By the gateway, or (direct) by itself.
GET /?to=NAME:PORT[&direct=1]. Any other path: its name."""
import http.server, socket, sys, urllib.parse
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(self.path).query)); out = f"{sys.argv[1]}, asked by {self.headers['x-caller']}"
        if "to" in q:
            try:
                h, p = q["to"].split(":")
                if "direct" in q: s = socket.create_connection((h, int(p)), 2); head = "connected "
                else:
                    s = socket.create_connection(("gateway", 80), 2); s.sendall(f"CONNECT {q['to']} HTTP/1.1\r\nHost: {q['to']}\r\n\r\n".encode()); head = ""
                    while not head.endswith("\r\n\r\n"): head += s.recv(1).decode()
                    head = head.split("\r\n")[0] + " "
                s.settimeout(1); out += f": {head}{s.recv(40)!r}"
            except Exception as e: out += f": {type(e).__name__}"
        self.send_response(200); self.end_headers(); self.wfile.write(out.encode() + b"\n")
http.server.ThreadingHTTPServer(("0.0.0.0", 8000), H).serve_forever()
