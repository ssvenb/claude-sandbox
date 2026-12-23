# A run's container: connects to the service over the run network, says its container id (its
# hostname, Docker's short id), and holds the connection open; reconnects if the service goes away.
import socket, time
cid = socket.gethostname()
while True:
    try:
        s = socket.create_connection(("svc", 9000), 3); s.settimeout(None); s.sendall(cid.encode() + b"\n")
        while s.recv(100):
            pass
    except OSError:
        pass
    time.sleep(0.5)
