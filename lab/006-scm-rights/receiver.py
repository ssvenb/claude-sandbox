"""ASM-06 receiver (container 2, its own mount, PID and network namespaces): receives the two listening
descriptors, then accepts one connection on each, made by a client in container 1's namespaces.
    receiver.py HANDOFF_SOCKET READY_FILE"""
import os, socket, sys
c = socket.socket(socket.AF_UNIX); c.connect(sys.argv[1])
msg, fds, _, _ = socket.recv_fds(c, 100, 2)
tcp = socket.socket(fileno=fds[0]); unix = socket.socket(fileno=fds[1])
print(f"receiver pid={os.getpid()} got {msg!r}: tcp {tcp.getsockname()}, unix {unix.getsockname()!r}; "
      f"/tmp/private exists here: {os.path.exists('/tmp/private')}", flush=True)
open(sys.argv[2], "w").write(f"{tcp.getsockname()[1]}\n")
for name, s in (("tcp", tcp), ("unix", unix)):
    s.settimeout(30)
    conn, _ = s.accept()
    print(f"receiver: accepted on the {name} listener: {conn.recv(100).decode()!r}", flush=True)
    conn.sendall(f"hello from receiver pid {os.getpid()}".encode()); conn.close()
