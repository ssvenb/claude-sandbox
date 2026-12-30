#!/usr/bin/env python3
"""A stand-in for Anthropic's API: a streamed answer to each prompt whose bearer token is WANT, 401 else. Each request in LOGFILE: its path, and of
its credential only what kind it is. Usage: claude_api.py ADDRESS PORT LOGFILE [CERT KEY]   (WANT in the environment)"""
import http.server, json, os, ssl, sys, threading
class H(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def any(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        a, k = self.headers.get("Authorization", ""), self.headers.get("x-api-key", "")
        t = a.removeprefix("Bearer ")
        kind = "the real one" if t == self.server.want else "our placeholder" if t == "proxied-on-the-host" else "OpenShell's placeholder" if "openshell" in t else "none" if not t else "another"
        with open(self.server.file, "a") as f: f.write(f"{self.command} {self.path.split('?')[0]} bearer: {kind}{' x-api-key: set' if k else ''} beta: {self.headers.get('anthropic-beta', '')[:80]}\n")
        if kind != "the real one": return self.out(401, "application/json", json.dumps({"type": "error", "error": {"type": "authentication_error", "message": "invalid bearer token"}}).encode())
        if not self.path.startswith("/v1/messages"): return self.out(200, "application/json", b"{}")
        try: model, stream = (lambda d: (d.get("model", "m"), d.get("stream")))(json.loads(body))
        except ValueError: model, stream = "m", False
        msg = {"id": "msg_lab", "type": "message", "role": "assistant", "model": model, "content": [], "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 3, "output_tokens": 3}}
        text = "answer-of-the-stand-in"
        if not stream: return self.out(200, "application/json", json.dumps({**msg, "content": [{"type": "text", "text": text}], "stop_reason": "end_turn"}).encode())
        ev = [("message_start", {"message": msg}), ("content_block_start", {"index": 0, "content_block": {"type": "text", "text": ""}}), ("content_block_delta", {"index": 0, "delta": {"type": "text_delta", "text": text}}),
              ("content_block_stop", {"index": 0}), ("message_delta", {"delta": {"stop_reason": "end_turn", "stop_sequence": None}, "usage": {"output_tokens": 3}}), ("message_stop", {})]
        self.out(200, "text/event-stream", "".join(f"event: {n}\ndata: {json.dumps({'type': n, **d})}\n\n" for n, d in ev).encode())
    def out(self, code, kind, body):
        self.send_response(code); self.send_header("Content-Type", kind); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    do_GET = do_POST = do_HEAD = any
def serve(address, port, file, want, cert=None):
    s = http.server.ThreadingHTTPServer((address, port), H); s.want, s.file = want, file
    if cert: c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); c.load_cert_chain(*cert); s.socket = c.wrap_socket(s.socket, server_side=True)
    threading.Thread(target=s.serve_forever, daemon=True).start(); return s
if __name__ == "__main__":
    serve(sys.argv[1], int(sys.argv[2]), sys.argv[3], os.environ["WANT"], sys.argv[4:6] or None); threading.Event().wait()
