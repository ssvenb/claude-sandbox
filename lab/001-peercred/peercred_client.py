import os, socket, sys
c = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
try:
    c.connect(sys.argv[1])
except OSError as e:
    print(f"  client ({sys.argv[2]}) uid={os.getuid()}: connect failed: {e}", flush=True); sys.exit(0)
c.sendall(f"{sys.argv[2]}: my pid={os.getpid()} uid={os.getuid()} gid={os.getgid()}".encode()); c.close()
