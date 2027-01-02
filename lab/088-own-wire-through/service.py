#!/usr/bin/env python3
"""Our wire's service side, as it is today (:17810, the handshake) and three ways without the key (a plain JSON line):
:9000 says what came first on the connection, :9001… a port for each caller, :9100 a CONNECT proxy that reads the headers the gateway sends it."""
import json, os, socket, sys, threading, time
sys.path.insert(0, "/x")
from theirs import sealed, wire
KEY = b"lab-service-key"
ALLOWED = {"list": ("driver",), "token": ("executor",)}     # each op's callers, as a service of ours declares them
def log(*a): print(*a, flush=True)
def serve(port, fn):
    s = socket.create_server(("0.0.0.0", port))
    def go(c, a):
        try: fn(c, a)
        except Exception as e: log(port, "ended:", type(e).__name__, e)
        finally: c.close()
    while True: threading.Thread(target=go, args=s.accept(), daemon=True).start()
def today(c, a):
    conn, who = sealed.server(c, lambda i: wire.key(wire.sign(i, KEY), "sandbox"), time.monotonic() + 5)
    lines = wire.Lines(conn)
    while line := lines.readline():
        op = wire.decode(line)["op"]; kind = who.split("@")[0]
        log(f"17810: {op} by {who} (its key says), connection from {a[0]}")
        conn.sendall(wire.encode({"ok": op} if kind in ALLOWED[op] else {"error": {"kind": "refused", "message": f"{who} may not call {op}"}}))
def first(c, a): d = c.recv(300); log(f"9000: from {a[0]}, the first bytes: {d[:60]!r}"); c.sendall(wire.encode({"ok": "?"}))
def byport(name):
    def fn(c, a): op = wire.decode(wire.Lines(c).readline())["op"]; log(f"port of {name}: {op}"); c.sendall(wire.encode({"ok": op, "caller": name}))
    return fn
def connect(c, a):
    lines, head = wire.Lines(c), []
    while (l := lines.readline().strip()): head.append(l.decode())
    log("9100:", head); c.sendall(b"HTTP/1.1 200 OK\r\n\r\n"); lines.readline(); c.sendall(wire.encode({"ok": "?", "caller": next((h for h in head if h.lower().startswith("x-caller")), None)}))
for port, fn in ((17810, today), (9000, first), (9001, byport("driver")), (9002, byport("executor@a")), (9100, connect)): threading.Thread(target=serve, args=(port, fn)).start()
