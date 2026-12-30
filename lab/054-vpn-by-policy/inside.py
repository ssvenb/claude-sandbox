#!/usr/bin/env python3
"""A host inside the VPN: HTTPS on 443, plain HTTP on 80, a line of its own on raw TCP 5432 (it answers what it is sent)."""
import http.server, socketserver, ssl, threading
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        b = b"inside-the-vpn\n"; self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
class T(socketserver.StreamRequestHandler):
    def handle(self): self.wfile.write(b"raw:" + self.rfile.readline())
w = http.server.ThreadingHTTPServer(("0.0.0.0", 443), H); c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); c.load_cert_chain("/x/cert.pem", "/x/key.pem")
w.socket = c.wrap_socket(w.socket, server_side=True)
for s in (w, http.server.ThreadingHTTPServer(("0.0.0.0", 80), H)): threading.Thread(target=s.serve_forever, daemon=True).start()
socketserver.ThreadingTCPServer(("0.0.0.0", 5432), T).serve_forever()
