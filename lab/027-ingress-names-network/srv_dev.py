# The listener rule C4: one TCP listener per interface (SO_BINDTODEVICE), on PORT (8000), as the
# unprivileged uid it is started with. A connection is answered with the listener's device, the
# connection's local address and the peer address. Also one plain listener on PORT+1 (no device,
# the losing alternative: tell the network by the local address).
import os, socket, threading
PORT = int(os.environ.get("PORT", "8000"))
def serve(dev, port):
    s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    if dev:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, dev.encode())
    s.bind(("0.0.0.0", port)); s.listen()
    while True:
        c, peer = s.accept()
        c.sendall(f"listener=%{dev or '-'} local={c.getsockname()[0]} peer={peer[0]}\n".encode()); c.close()
devs = [n for _, n in socket.if_nameindex() if n != "lo"]
for d in devs:
    threading.Thread(target=serve, args=(d, PORT)).start()
threading.Thread(target=serve, args=(None, PORT + 1)).start()
print("ready uid", os.getuid(), "devices", devs, flush=True)
