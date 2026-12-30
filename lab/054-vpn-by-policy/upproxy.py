#!/usr/bin/env python3
"""The gateway's upstream proxy: CONNECT alone, with a login (AUTH=user:pass). It stands where a VPN client would be: on the VPN's network."""
import base64, os, select, socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
WANT = "Basic " + base64.b64encode(os.environ["AUTH"].encode()).decode()
class H(BaseHTTPRequestHandler):
    def do_CONNECT(self):
        if self.headers.get("Proxy-Authorization") != WANT:
            self.log_message("NO LOGIN %s", self.path); self.send_response(407); self.send_header("Proxy-Authenticate", "Basic"); self.send_header("Content-Length", "0"); self.end_headers(); return
        h, _, p = self.path.rpartition(":")
        try: b = socket.create_connection((h, int(p)), 15)
        except OSError as e: self.log_message("FAILED %s %s", self.path, e); self.send_error(502); return
        self.log_message("CONNECT %s", self.path); self.send_response(200); self.end_headers(); a = self.connection
        while True:
            for s in select.select([a, b], [], [], 120)[0] or [None]:
                d = s.recv(65536) if s else b""
                if not d: b.close(); self.close_connection = True; return
                (b if s is a else a).sendall(d)
    def do_GET(self): self.log_message("NOT A CONNECT %s", self.path); self.send_error(405)
    do_POST = do_GET
ThreadingHTTPServer(("0.0.0.0", 3129), H).serve_forever()
