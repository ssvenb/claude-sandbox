#!/usr/bin/env python3
"""A stand-in of every upstream and of the token server, over TLS: answers with what it saw. /…/stream: events; /…/moved: a redirect elsewhere; POST login.test/oauth/token and google.test/token: a token."""
import http.server, json, ssl, time
minted = 0
class H(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"; wbufsize = 1 << 16
    def log_message(self, *a): pass
    def any(self):
        global minted
        body = b""
        if "chunked" in self.headers.get("Transfer-Encoding", ""):
            while n := int(self.rfile.readline(), 16): body += self.rfile.read(n); self.rfile.readline()
            self.rfile.readline()
        else: body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        host, h = self.headers["Host"], {k.lower(): v for k, v in self.headers.items()}
        print(json.dumps({"host": host, "method": self.command, "path": self.path, "headers": {k: v for k, v in h.items() if k not in ("host", "user-agent", "accept", "content-length")}, "body": body[:400].decode("latin-1")}), flush=True)
        if self.path.endswith("token"): minted += 1; out = {"access_token": f"MINTED-{minted}", "token_type": "Bearer", "expires_in": 3600}
        elif self.path.endswith(":generateAccessToken"): out = {"accessToken": "IMPERSONATED-1", "expireTime": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 3600))}
        elif self.path.endswith("/stream"):
            self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.send_header("Transfer-Encoding", "chunked"); self.end_headers()
            for i in range(5): d = f"data: {i} {time.time()}\n\n".encode(); self.wfile.write(b"%x\r\n%s\r\n" % (len(d), d)); self.wfile.flush(); time.sleep(.3)
            self.wfile.write(b"0\r\n\r\n"); return
        else: out = {"saw": {k: h.get(k) for k in ("authorization", "x-api-key", "api-key", "x-run")}, "path": self.path, "self": f"https://{host}/v1/next", "body": body[:200].decode("latin-1"), "bytes": len(body)}
        moved = {"/moved": "https://elsewhere.test/x", "/moved-here": f"https://{host}/v1/new"}.get(self.path); out = json.dumps(out).encode()
        self.send_response(302 if moved else 200); [self.send_header("Location", moved)] if moved else None
        self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)
    do_GET = do_POST = do_PUT = do_DELETE = any
s = http.server.ThreadingHTTPServer(("0.0.0.0", 443), H); c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); c.load_cert_chain("/s/cert.pem", "/s/key.pem"); s.socket = c.wrap_socket(s.socket, server_side=True, do_handshake_on_connect=False); s.serve_forever()
