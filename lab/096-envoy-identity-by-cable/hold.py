"""Holds a raw connection: says its number each 0.5 s and what came back. With `once`: what one connection gets."""
import socket, sys, time
try:
    s = socket.create_connection((sys.argv[1], 5432), 3); s.settimeout(1.5)
    if len(sys.argv) > 2:
        print(repr(s.recv(100).decode().strip()) or "closed without a byte"); sys.exit()
    for i in range(10 ** 6):
        s.sendall(b"y%d\n" % i); print("open", i, repr(s.recv(4096).decode())); time.sleep(.5)
except Exception as e: print("ended:", repr(e))
