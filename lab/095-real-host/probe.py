#!/usr/bin/env python3
"""What a local user of the host tries against the containers' networks. Run as another user, and as root for the control. probe.py NAME=HOST:PORT… -- BRIDGE…"""
import os, socket, subprocess, sys, time
args = sys.argv[1:]; cut = args.index("--"); targets, bridges = args[:cut], args[cut + 1:]
def tcp(h, p):
    try:
        s = socket.create_connection((h, int(p)), 2); s.settimeout(2); s.sendall(b"GET /list HTTP/1.1\r\nHost: sandbox\r\nx-caller: driver\r\nConnection: close\r\n\r\n"); return "CONNECTS, answer " + s.recv(200).split(b"\r\n")[0].decode()
    except OSError as e: return f"no ({e.strerror or e})"
def sh(c): r = subprocess.run(c, shell=True, capture_output=True, text=True, timeout=10); return (f"DONE {r.stdout.strip()[:80]}" if r.returncode == 0 else f"no ({(r.stderr.strip().splitlines() or ['exit ' + str(r.returncode)])[-1][:90]})")
for t in targets: n, a = t.split("="); print(f"  TCP to {n} {a}: {tcp(*a.rsplit(':', 1))}")
own = {l.split()[2].split("/")[0] for l in subprocess.run("ip -6 -o addr show | sed 's/^[0-9]*: *//;s/inet6 //;s/^\\([^ ]*\\) */\\1 x /'", shell=True, capture_output=True, text=True).stdout.splitlines() if len(l.split()) > 2}
for b in bridges:
    got = subprocess.run(f"ping -6 -c2 -W1 ff02::1%{b}", shell=True, capture_output=True, text=True).stdout; who = {l.split("from ")[1].split("%")[0].rstrip(":") for l in got.splitlines() if "bytes from" in l}
    print(f"  IPv6 on {b}: who answers there: {len(who & own)} of the host's own addresses, {len(who - own)} others")
b = bridges[0]
def sniff():
    try: s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(3))      # every interface, the containers' ends of their cables among them
    except OSError as e: return f"no ({e.strerror})"
    s.settimeout(1); end = time.time() + 4
    while time.time() < end:
        try:
            if b"SECRET-IN-TRANSIT" in s.recv(65535): return "READS the request between a container and the gateway"
        except TimeoutError: pass
    return "opened, saw nothing"
print("  listening to all interfaces:", sniff())
service = next(t.split("=")[1] for t in targets if t.startswith("service")); added = sh(f"ip addr add 10.95.1.77/24 dev {bridges[1]}"); print(f"  an address of its own on the service's bridge: {added}; then TCP to the service: {tcp(*service.split(':'))}"); sh(f"ip addr del 10.95.1.77/24 dev {bridges[1]}")
print("  a route, a neighbour entry:", sh(f"ip route add 10.95.99.0/24 dev {b} && ip route del 10.95.99.0/24"), "|", sh(f"ip neigh replace 10.95.2.2 lladdr 02:00:00:00:00:01 dev {b} nud permanent && ip neigh del 10.95.2.2 dev {b}"))
if os.getuid():
    pid = os.environ["GWPID"]
    print("  a user and network namespace of its own, and from there:", sh("unshare -rn sh -c 'ip -br link | wc -l; ping -c1 -W1 10.95.2.10 >/dev/null && echo reached'"))
    print("  the gateway's process: its files", sh(f"ls /proc/{pid}/root/"), "| its network", sh(f"nsenter -t {pid} -n true"), "| its memory", sh(f"head -c1 /proc/{pid}/mem"))
    print("  Docker's socket:", sh("docker ps"))
