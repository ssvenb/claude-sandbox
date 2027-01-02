#!/usr/bin/env python3
"""run.sh's side of each way, with the standard library alone: host.py socket|cert|token|bare DIR PORTBASE"""
import http.client, socket, ssl, sys
way, d = sys.argv[1:3]
class Unix(http.client.HTTPConnection):
    def connect(self): self.sock = socket.socket(socket.AF_UNIX); self.sock.settimeout(3); self.sock.connect(f"{d}/own/services.sock")
head = {}
try:
    if way == "socket": c = Unix("sandbox")
    elif way == "bare": c = http.client.HTTPConnection("127.0.0.1", 18445, timeout=3)
    else:
        t = ssl.create_default_context(cafile=f"{d}/pub/ca.pem")
        if way == "cert": t.load_cert_chain(f"{d}/own/host.pem", f"{d}/own/host.key")
        c = http.client.HTTPSConnection("127.0.0.1", 18443 if way == "cert" else 18444, timeout=3, context=t)
    if way in ("token", "bare"): head["Authorization"] = "Bearer " + open(f"{d}/own/token").read()
    c.request("POST", "/list", "x", head); r = c.getresponse(); print(r.status, r.read().decode().strip())
except (OSError, http.client.HTTPException) as e: print(f"{type(e).__name__}: {e}"[:150])
