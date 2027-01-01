#!/usr/bin/env python3
"""A model host's stand-in over TLS: answers 200 to the right x-api-key, else 401. It says what it got only as right, placeholder or other."""
import http.server, os, ssl, sys
KEY = os.environ["MODEL_KEY"]
class H(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        got = self.headers.get("x-api-key", "")
        kind = "right" if got == KEY else "placeholder" if "openshell" in got else "none" if not got else "other"
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        body = (f'{{"key": "{kind}", "path": "{self.path}"}}\n').encode()
        self.send_response(200 if kind == "right" else 401); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    do_GET = do_POST
s = http.server.ThreadingHTTPServer(("0.0.0.0", 8443), H)
c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); c.load_cert_chain("/x/cert.pem", "/x/key.pem")
s.socket = c.wrap_socket(s.socket, server_side=True); s.serve_forever()
