"""ASM-14, run in the host-side container: (1) what uid the host's peercred server sees, (2) write a file
under $HOME, (3) one request to the real broker, its frames printed (base64 output decoded).
    client.py PEER_SOCKET BROKER_SOCKET OP JSON_ARGS"""
import base64, json, os, socket, sys
peer, broker, op, args = sys.argv[1:5]
print(f"  in container: uid={os.getuid()} gid={os.getgid()} HOME={os.environ.get('HOME')}")
try:
    c = socket.socket(socket.AF_UNIX); c.connect(peer); c.sendall(f"uid {os.getuid()} in container".encode())
    print(f"  host's SO_PEERCRED saw uid {c.recv(20).decode()}"); c.close()
except OSError as e:
    print(f"  peercred socket: {e}")
home = os.environ["HOME"]
try:
    os.makedirs(f"{home}/lab014/run1", exist_ok=True)
    with open(f"{home}/lab014/run1/f", "w") as f:
        f.write("written-in-host-side-container\n")
    print(f"  wrote {home}/lab014/run1/f")
except OSError as e:
    print(f"  write under $HOME: {e}")
try:
    c = socket.socket(socket.AF_UNIX); c.connect(broker)
    c.sendall((json.dumps({"v": 1, "op": op, "args": json.loads(args)}) + "\n").encode())
    got = False
    for line in c.makefile("rb"):
        got = True
        msg = json.loads(line)
        for k in ("out", "err"):
            if isinstance(msg.get(k), str):
                msg[k] = base64.b64decode(msg[k]).decode(errors="replace")
        print("  broker", op, "->", json.dumps(msg)[:240])
    if not got:
        print("  broker", op, "-> (closed without an answer)")
except OSError as e:
    print(f"  broker socket: {e}")
