"""ASM-20 (b), run in the container: a terminal session on the real sandbox daemon, as the web UI's
server would start one (the driver's `start`); prints its id.    start.py   (HOME from the env)"""
import json
import os
import socket
import time
from pathlib import Path

sock = Path(os.environ["HOME"]) / ".local/state/claude-sandbox/sessions/daemon.sock"
for _ in range(100):
    if sock.exists():
        break
    time.sleep(0.2)
c = socket.socket(socket.AF_UNIX)
c.connect(str(sock))
f = c.makefile("rb")
argv = ["sh", "-c", 'echo "ready in pid $$, uid $(id -u)"; while read -r l; do echo "the container got: $l"; done']
for op, args in (("hello", {}), ("start", {"argv": argv, "cwd": "/", "ui": "terminal", "size": [24, 80], "title": "lab020",
                                          "env": {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": os.environ["HOME"]}})):
    c.sendall((json.dumps({"v": 1, "op": op, "args": args}) + "\n").encode())
    said = json.loads(f.readline())
print(said["ok"]["session"]["id"])
