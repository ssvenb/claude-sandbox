"""ASM-01: a unix socket server that prints SO_PEERCRED (pid, uid, gid) of each client, as the broker
(peer_uid) reads it.   peercred_server.py SOCKET MODE   (ends after 20 s without a client)"""
import os, socket, struct, sys
path, mode = sys.argv[1], int(sys.argv[2], 8)
try:
    os.unlink(path)
except FileNotFoundError:
    pass
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.bind(path); os.chmod(path, mode); s.listen(8); s.settimeout(20)
print(f"server pid={os.getpid()} uid={os.getuid()} gid={os.getgid()} socket mode={mode:o}", flush=True)
while True:
    try:
        c, _ = s.accept()
    except socket.timeout:
        break
    pid, uid, gid = struct.unpack("3i", c.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    said = c.recv(200).decode().strip()
    print(f"  [{said}] -> SO_PEERCRED pid={pid} uid={uid} gid={gid}", flush=True)
    c.close()
