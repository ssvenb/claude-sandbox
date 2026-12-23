# One TCP listener per "ip:device" argument (device "-" = none) on PORT (default 8000).
# Each connection is answered with the listener, the connection's local address and the peer.
import os, socket, sys, threading
PORT = int(os.environ.get("PORT", "8000"))
def serve(ip, dev):
    fam = socket.AF_INET6 if ":" in ip else socket.AF_INET
    s = socket.socket(fam); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    if dev != "-":
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, dev.encode())
    s.bind((ip, PORT)); s.listen()
    while True:
        c, peer = s.accept()
        c.sendall(f"listener={ip}%{dev} local={c.getsockname()[0]} peer={peer[0]}\n".encode()); c.close()
for spec in sys.argv[1:] or ["0.0.0.0/-"]:
    ip, dev = spec.rsplit("/", 1)
    threading.Thread(target=serve, args=(ip, dev)).start()
print("ready", flush=True)
