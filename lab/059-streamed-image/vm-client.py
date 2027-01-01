#!/usr/bin/env python3
"""In the agent's container: vm-client.py RELAY SECRET send URL|FILE SHA256|-      downloads and streams at once, prints the sum that came back
                                          vm-client.py RELAY SECRET proxy                      ssh's ProxyCommand"""
import json
import os
import socket
import sys
import threading
import time
import urllib.request

relay, secret, how = sys.argv[1:4]
port = 7000 if how == "send" else 2222
for _ in range(600):
    c = socket.create_connection((relay, 7001), 30)
    c.settimeout(None)
    c.sendall(f"{secret} {port}\n".encode())
    break
if how == "send":
    source = urllib.request.urlopen(sys.argv[4]) if "://" in sys.argv[4] else open(sys.argv[4], "rb")
    size = int(source.headers["Content-Length"]) if "://" in sys.argv[4] else os.path.getsize(sys.argv[4])
    c.sendall(json.dumps({"size": size, "sha256": None if sys.argv[5] == "-" else sys.argv[5]}).encode() + b"\n")
    t, n = time.monotonic(), 0
    while got := source.read(1 << 20):
        c.sendall(got)
        n += len(got)
    said = c.makefile().readline().strip()
    took = time.monotonic() - t
    print(json.dumps({"bytes": n, "seconds": round(took, 2), "MB_s": round(n / 1e6 / took, 1), "answer": json.loads(said) if said else None}))
else:
    def back():
        while got := c.recv(1 << 16):
            os.write(1, got)
        os._exit(0)
    threading.Thread(target=back, daemon=True).start()
    while got := os.read(0, 1 << 16):
        c.sendall(got)
    c.shutdown(socket.SHUT_WR)
    time.sleep(5)
