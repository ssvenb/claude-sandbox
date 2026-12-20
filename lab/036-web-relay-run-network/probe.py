# Probe an HTTP listener: connect to argv[1]:argv[2] (3 s timeout), send a GET, print the status
# line (CONNECTED ...) or the error (FAILED ...).
import socket, sys
try:
    s = socket.create_connection((sys.argv[1], int(sys.argv[2])), 3); s.settimeout(3)
    s.sendall(b"GET /demo/x?to=127.0.0.1:1 HTTP/1.0\r\n\r\n")
    print("CONNECTED, answered:", s.recv(200).split(b"\r\n")[0].decode())
except Exception as e:
    print("FAILED", type(e).__name__, e)
