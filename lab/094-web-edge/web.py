#!/usr/bin/env python3
"""A stand-in of the web driver: GET /api asks the service `list` by the gateway, as the driver, and answers with what it said; /events passes its stream on; else a page."""
import http.client, http.server
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        self.send_response(200); self.send_header("Content-Type", "text/html" if self.path == "/" else "application/json"); self.end_headers()
        if self.path == "/": self.wfile.write(b"<!doctype html><title>web UI</title>web UI"); return
        c = http.client.HTTPConnection("sandbox", 80, timeout=5); c.request(*(("GET", "/events") if self.path == "/events" else ("POST", "/list", "x"))); r = c.getresponse()
        for _ in range(3 if self.path == "/events" else 1): self.wfile.write(r.readline()); self.wfile.flush()
http.server.ThreadingHTTPServer(("0.0.0.0", 8787), H).serve_forever()
