import os
import socket
import sys
c = socket.socket(socket.AF_UNIX)
c.connect(sys.argv[1])
c.sendall(f"agent container pid={os.getpid()} uid={os.getuid()}".encode())
print("agent container got:", c.recv(400).decode().strip())
