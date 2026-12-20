"""ASM-14: a socket server (root, on the dind "host") that prints SO_PEERCRED of each client: the uid the
broker's peer_uid() would see. Mode 666 so that a remapped client can connect at all.
    peercred_server.py SOCKET"""
import os, socket, struct, sys
path = sys.argv[1]
if os.path.exists(path):
    os.unlink(path)
s = socket.socket(socket.AF_UNIX); s.bind(path); os.chmod(path, 0o666); s.listen(8)
while True:
    c, _ = s.accept()
    pid, uid, gid = struct.unpack("3i", c.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    said = c.recv(200).decode().strip()
    print(f"    peercred: [{said}] -> uid={uid} gid={gid}", flush=True)
    c.sendall(f"{uid}".encode()); c.close()
