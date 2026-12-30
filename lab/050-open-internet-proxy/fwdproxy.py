#!/usr/bin/env python3
"""Forward proxy: CONNECT and plain HTTP, public addresses only. It resolves the name itself, refuses if any
address is not public, and connects to the address it checked (no second lookup). Usage: fwdproxy.py HOST:PORT"""
import http.client, ipaddress, select, socket, sys, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

def public(host, port):
    ips = {i[4][0] for i in socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)}
    bad = [i for i in ips if not ipaddress.ip_address(i).is_global or ipaddress.ip_address(i).is_multicast]
    if bad or not ips:
        raise PermissionError(f"{host} is at {bad}, not a public address")
    return sorted(ips)[0]

class H(BaseHTTPRequestHandler):
    def refuse(self, code, why):
        self.log_message("REFUSED %s: %s", self.path, why)
        body = f"forward proxy: {why}\n".encode()
        self.send_response(code); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_CONNECT(self):
        try:
            host, _, port = self.path.rpartition(":"); host = host.strip("[]")
            up = socket.create_connection((public(host, int(port)), int(port)), 15)
        except PermissionError as e: return self.refuse(403, e)
        except (OSError, ValueError) as e: return self.refuse(502, e)
        self.send_response(200); self.end_headers(); self.log_message("CONNECT %s", self.path)
        a, b = self.connection, up
        while True:
            for s in select.select([a, b], [], [], 120)[0] or [None]:
                d = s.recv(65536) if s else b""
                if not d: up.close(); self.close_connection = True; return
                (b if s is a else a).sendall(d)
    def do_GET(self):
        u = urllib.parse.urlsplit(self.path)
        try:
            c = http.client.HTTPConnection(public(u.hostname, u.port or 80), u.port or 80, timeout=15)
            n = int(self.headers.get("Content-Length") or 0)
            h = {k: v for k, v in self.headers.items() if k.lower() not in ("proxy-connection", "connection", "host")}
            c.request(self.command, urllib.parse.urlunsplit(("", "", u.path or "/", u.query, "")), self.rfile.read(n), {**h, "Host": u.netloc})
            r = c.getresponse(); d = r.read()
        except PermissionError as e: return self.refuse(403, e)
        except (OSError, TypeError) as e: return self.refuse(502, e)
        self.send_response(r.status)
        for k, v in r.getheaders():
            if k.lower() not in ("transfer-encoding", "connection", "content-length"): self.send_header(k, v)
        self.send_header("Content-Length", str(len(d))); self.end_headers(); self.wfile.write(d)
    do_POST = do_HEAD = do_PUT = do_DELETE = do_GET

host, port = sys.argv[1].rsplit(":", 1)
ThreadingHTTPServer((host, int(port)), H).serve_forever()
