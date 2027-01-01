#!/usr/bin/env python3
"""A small service for the stand: answers each request with what it saw (name, method, path, Host, caller's address, a header or two) and logs it.
/bytes?n=N&ms=M: N chunks of 1 KB, one every M ms. A WebSocket upgrade: says its name, then echoes text frames. Usage: svc.py NAME PORT"""
import base64, hashlib, http.server, json, sys, time, urllib.parse
NAME, PORT = sys.argv[1], int(sys.argv[2])
class H(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def frame(self, s): b = s.encode(); self.wfile.write(bytes([0x81, len(b)]) + b); self.wfile.flush()
    def ws(self):
        k = base64.b64encode(hashlib.sha1((self.headers["Sec-WebSocket-Key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
        self.wfile.write(f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: {k}\r\n\r\n".encode()); self.frame(f"hello from {NAME}")
        while True:
            h = self.rfile.read(2)
            if len(h) < 2 or h[0] & 15 == 8: break
            m = self.rfile.read(4); d = self.rfile.read(h[1] & 127); self.frame(bytes(c ^ m[i % 4] for i, c in enumerate(d)).decode())
        self.close_connection = True
    def any(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        sys.stdout.write(" ".join([self.client_address[0], self.command, self.path, "host=" + self.headers.get("Host", ""), *(f"{k.lower()}={self.headers[k]}" for k in ("Origin", "Sec-Fetch-Site", "Sec-Fetch-Mode", "Sec-Fetch-Dest") if self.headers[k])]) + "\n"); sys.stdout.flush()
        if self.headers.get("Upgrade", "").lower() == "websocket": return self.ws()
        u = urllib.parse.urlparse(self.path); q = dict(urllib.parse.parse_qsl(u.query))
        if u.path.endswith("/bytes"):
            n, ms = int(q.get("n", 10)), int(q.get("ms", 100)); self.send_response(200); self.send_header("Content-Length", str(n * 1024)); self.end_headers()
            for _ in range(n): self.wfile.write(b"x" * 1024); self.wfile.flush(); time.sleep(ms / 1000)
            return
        page = u.path.endswith(".html")
        out = f"<!doctype html><title>{NAME}</title>{NAME}".encode() if page else json.dumps({"service": NAME, "method": self.command, "path": self.path, "host": self.headers.get("Host"), "from": self.client_address[0], "authorization": self.headers.get("Authorization"), "body": len(body)}).encode() + b"\n"
        self.send_response(200); self.send_header("Content-Type", "text/html" if page else "application/json"); self.send_header("Content-Length", str(len(out))); self.end_headers()
        if self.command != "HEAD": self.wfile.write(out)
    do_GET = do_POST = do_PUT = do_DELETE = do_HEAD = any
http.server.ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()
