#!/usr/bin/env python3
"""A stand-in of a service, its ops over HTTP, WITHOUT any check: it answers whoever reaches it, and writes down what the gateway said of the caller.
POST /open_run /list  POST /runs/R/token   plain: one JSON answer
GET  /events          GET  /runs/R/jobs    a stream: one JSON line every 0.5 s, for as long as the client is there
GET  /hold                                 a stream that says nothing more, until the client is gone
GET  /runs/R/tunnel   Upgrade: tunnel      bytes both ways: echoes; at the client's end of sending it says how much came, then ends"""
import hashlib, http.server, json, sys, time
def log(*a): sys.stdout.write(" ".join(map(str, (f"{time.time():.3f}", *a))) + "\n"); sys.stdout.flush()      # a line in one piece: many threads write
class H(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"; wbufsize = 1 << 16; disable_nagle_algorithm = True
    def log_message(self, *a): pass
    def one(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if "chunked" in self.headers.get("Transfer-Encoding", "") and "naive" not in self.path:      # http.server does not do this by itself ("naive": as it comes)
            while n := int(self.rfile.readline(), 16): body += self.rfile.read(n); self.rfile.readline()
            while self.rfile.readline().strip(): pass
        caller, op = self.headers.get_all("x-caller"), self.path.split("?")[0].split("/")[-1]
        log("op", self.command, self.path, "caller", caller)
        if op == "tunnel":
            self.send_response(101); self.send_header("Upgrade", "tunnel"); self.send_header("Connection", "Upgrade"); self.end_headers(); self.wfile.flush()
            n, h = 0, hashlib.sha256()
            while d := self.rfile.read1(65536): n += len(d); h.update(d); self.wfile.write(d); self.wfile.flush()
            self.wfile.write(f"\nEND {n} {h.hexdigest()[:16]}\n".encode()); self.wfile.flush(); self.close_connection = True; log("tunnel ended", n); return
        if "quiet=" in self.path:   # says one word, is silent for that long, and says another
            self.send_response(200); self.send_header("Transfer-Encoding", "chunked"); self.end_headers(); self.wfile.write(b"5\r\nfirst\r\n"); self.wfile.flush()
            time.sleep(float(self.path.split("quiet=")[1])); self.wfile.write(b"4\r\nlast\r\n0\r\n\r\n"); return
        if op == "hold":    # as our hold_run: says nothing, and waits for the other end to be gone
            self.send_response(200); self.send_header("Transfer-Encoding", "chunked"); self.end_headers(); self.wfile.write(b"5\r\nheld\n\r\n"); self.wfile.flush()
            try: self.connection.recv(1); how = "its end was told"
            except OSError as e: how = type(e).__name__
            log("hold: the client is gone:", how); self.close_connection = True; return
        if op in ("events", "jobs"):
            self.send_response(200); self.send_header("Content-Type", "application/x-ndjson"); self.send_header("Transfer-Encoding", "chunked"); self.end_headers(); i = 0
            try:
                while True:
                    i += 1; d = json.dumps({"event": i, "at": time.time()}).encode() + b"\n"; self.wfile.write(b"%x\r\n%s\r\n" % (len(d), d)); self.wfile.flush(); time.sleep(.5)
            except OSError: log("stream: the client is gone after", i); self.close_connection = True; return
        out = json.dumps({"ok": op, "path": self.path, "caller": caller, "bytes": len(body)}).encode() + b"\n"
        self.send_response(200); self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)
    do_GET = do_POST = one
class S(http.server.ThreadingHTTPServer):
    def handle_error(self, *a): pass      # a client that went: said above
S(("0.0.0.0", 8000), H).serve_forever()
