#!/usr/bin/env python3
"""client.py PORT OP [IDENTITY]: one request of our wire to the gateway's PORT; with IDENTITY by the handshake with that caller's key, else without."""
import socket, sys, time
sys.path.insert(0, "/x")
from theirs import sealed, wire
port, op, who = int(sys.argv[1]), sys.argv[2], (sys.argv[3:] or [None])[0]
try:
    s = socket.create_connection(("sandbox", port), 3); s.settimeout(3)
    if who: s = sealed.client(s, "sandbox", wire.sign(who, b"lab-service-key"), time.monotonic() + 3)
    s.sendall(wire.request(op, {})); print(wire.Lines(s).readline().decode().strip() or "closed without an answer")
except OSError as e: print("no connection:", type(e).__name__, e)
