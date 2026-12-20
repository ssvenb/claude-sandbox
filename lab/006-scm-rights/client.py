"""ASM-06 client (run in container 1's namespaces via docker exec): connects to the listeners the
sender made, which now only the receiver holds.   client.py PORT"""
import socket, sys
for name, fam, addr in (("tcp", socket.AF_INET, ("127.0.0.1", int(sys.argv[1]))), ("unix", socket.AF_UNIX, "/tmp/private/l.sock")):
    s = socket.socket(fam); s.settimeout(10); s.connect(addr); s.sendall(f"client via {name}".encode())
    print(f"client: {name} answer: {s.recv(100).decode()!r}", flush=True); s.close()
