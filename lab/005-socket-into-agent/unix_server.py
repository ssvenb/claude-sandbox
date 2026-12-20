"""A service-side unix socket, as a run socket (pass_socket), the credproxy or delegation socket are:
made in a 0700 directory with mode 0600, it answers each client with what it said and the client's
SO_PEERCRED, for COUNT clients.    unix_server.py SOCKET COUNT"""
import os
import socket
import struct
import sys

path, count = sys.argv[1], int(sys.argv[2])
os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
old = os.umask(0o177)
s.bind(path)
os.umask(old)
s.listen(8)
s.settimeout(60)
print(f"    server in the host-side container: pid={os.getpid()} uid={os.getuid()} listening on {path}", flush=True)
for _ in range(count):
    c, _ = s.accept()
    pid, uid, gid = struct.unpack("3i", c.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    said = c.recv(200).decode().strip()
    c.sendall(f"hello from the host-side container (pid {os.getpid()}); you said {said!r}; "
              f"your SO_PEERCRED here: pid={pid} uid={uid} gid={gid}\n".encode())
    c.close()
