"""The VPN container's stand-in of an HTTP CONNECT proxy, as openconnect-proxy has one: CONNECT host:port, nothing else. Logs the targets."""
import socket, threading
def pipe(a, b):
    try:
        while d := a.recv(65536): b.sendall(d)
    except OSError: pass
    try: b.shutdown(socket.SHUT_WR)
    except OSError: pass
def one(c):
    h = b""
    while b"\r\n\r\n" not in h: h += c.recv(4096)
    m, t, _ = h.split(b"\r\n")[0].decode().split(" "); print(m, t, flush=True); host, port = t.rsplit(":", 1)
    try: u = socket.create_connection((host, int(port)), 5)
    except OSError as e: c.sendall(f"HTTP/1.1 502 {e}\r\n\r\n".encode()); return c.close()
    c.sendall(b"HTTP/1.1 200 OK\r\n\r\n"); threading.Thread(target=pipe, args=(c, u), daemon=True).start(); pipe(u, c)
s = socket.create_server(("0.0.0.0", 3128))
while True: threading.Thread(target=one, args=(s.accept()[0],), daemon=True).start()
