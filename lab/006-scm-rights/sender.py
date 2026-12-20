"""ASM-06 sender (container 1): makes a listening TCP socket on 127.0.0.1 (its own network namespace) and a
listening unix socket (in its own mount namespace's /tmp), then hands both descriptors with SCM_RIGHTS
over the shared handoff socket.   sender.py HANDOFF_SOCKET"""
import os, socket, sys
tcp = socket.socket(); tcp.bind(("127.0.0.1", 0)); tcp.listen(4)
os.makedirs("/tmp/private", exist_ok=True)
unix = socket.socket(socket.AF_UNIX); unix.bind("/tmp/private/l.sock"); unix.listen(4)
print(f"sender pid={os.getpid()} tcp={tcp.getsockname()} unix=/tmp/private/l.sock (only in this container)", flush=True)
srv = socket.socket(socket.AF_UNIX); srv.bind(sys.argv[1]); os.chmod(sys.argv[1], 0o666); srv.listen(1); srv.settimeout(60)
c, _ = srv.accept()
socket.send_fds(c, [b"tcp,unix"], [tcp.fileno(), unix.fileno()])
print("sender: sent both listening descriptors; closing its own copies", flush=True)
c.close(); srv.close(); tcp.close(); unix.close()
def socks():
    out = []
    for n in os.listdir("/proc/self/fd"):
        try:
            if os.readlink("/proc/self/fd/" + n).startswith("socket:"):
                out.append(n)
        except OSError:
            pass
    return out
print(f"sender: its open socket descriptors now: {socks()} (none: only the receiver holds the listeners)", flush=True)
import time; time.sleep(120)  # stays, so that a client can run in its namespaces
