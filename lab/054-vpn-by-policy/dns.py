#!/usr/bin/env python3
"""A name server that knows the names in ZONE ("name=address,…") and asks the first name server of its own container for the rest."""
import os, socket, struct, threading
zone = dict(p.split("=") for p in os.environ["ZONE"].split(","))
up = next(l.split()[1] for l in open("/etc/resolv.conf") if l.startswith("nameserver"))
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(("0.0.0.0", 53))
def answer(q, who):
    i, labels = 12, []
    while q[i]: labels.append(q[i+1:i+1+q[i]].decode().lower()); i += q[i] + 1
    name, (kind,) = ".".join(labels), struct.unpack("!H", q[i+1:i+3])
    if name in zone:
        a = b"" if kind != 1 else b"\xc0\x0c\x00\x01\x00\x01\x00\x00\x00\x1e\x00\x04" + socket.inet_aton(zone[name])
        r = q[:2] + b"\x85\x80\x00\x01" + struct.pack("!H", bool(a)) + b"\0\0\0\0" + q[12:i+5] + a
    else:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as u:
            u.settimeout(10); u.sendto(q, (up, 53)); r = u.recv(4096)
    print(name, kind, "own" if name in zone else "forwarded", flush=True); s.sendto(r, who)
while True:
    q, who = s.recvfrom(4096); threading.Thread(target=answer, args=(q, who), daemon=True).start()
