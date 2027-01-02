#!/usr/bin/env python3
"""Holds a stream or a tunnel open until /tmp/stop is there, and says whether it ever broke or paused: hold.py events|tunnel PATH"""
import os, socket, sys, time
kind, path = sys.argv[1:3]; s = socket.create_connection((sys.argv[3] if len(sys.argv) > 3 else "sandbox", 80)); up = "Connection: Upgrade\r\nUpgrade: tunnel\r\n" if kind == "tunnel" else ""
s.sendall(f"GET {path} HTTP/1.1\r\nHost: sandbox\r\n{up}\r\n".encode()); s.recv(4096); t0 = last = time.time(); gap = n = 0; why = "never ended"; s.settimeout(5)
while not os.path.exists("/tmp/stop"):
    try:
        if kind == "tunnel": s.sendall(b"x"); time.sleep(.1)
        if not s.recv(65536): why = "ENDED"; break
    except OSError as e: why = f"ENDED: {type(e).__name__}"; break
    n += 1; gap = max(gap, time.time() - last); last = time.time()
print(f"{kind}: {why} in {time.time() - t0:.0f} s, {n} pieces, the longest pause {gap:.2f} s")
