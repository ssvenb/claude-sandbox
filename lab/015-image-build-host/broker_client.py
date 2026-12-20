"""One request to the claude-sandbox broker ({"v":1,"op","args"}, one per connection), each frame it
answers printed with base64 output decoded. Standard library only, as layer 2's BrokerDocker speaks it.
    broker_client.py SOCKET OP JSON_ARGS [CONTEXT_TAR]
CONTEXT_TAR: a file streamed as the op's input ({"in": base64} frames, then {"in_eof": true}),
as image.build's context."""
import base64
import json
import os
import socket
import sys

sock, op, args = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
me = f"uid={os.getuid()} gid={os.getgid()}"
c = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
try:
    c.connect(sock)
except OSError as e:
    print(f"    {op} [{me}] -> connect failed: {type(e).__name__}: {e}")
    sys.exit(2)
c.sendall((json.dumps({"v": 1, "op": op, "args": args}) + "\n").encode())
if len(sys.argv) > 4:
    with open(sys.argv[4], "rb") as f:
        while chunk := f.read(65536):
            c.sendall((json.dumps({"in": base64.b64encode(chunk).decode()}) + "\n").encode())
    c.sendall(b'{"in_eof": true}\n')
frames = 0
try:
    for line in c.makefile("rb"):
        frames += 1
        msg = json.loads(line)
        for key in ("out", "err"):
            if isinstance(msg.get(key), str):
                msg[key] = base64.b64decode(msg[key]).decode(errors="replace")
        print(f"    {op} [{me}] ->", json.dumps(msg)[:400])
except OSError as e:
    print(f"    {op} [{me}] -> {type(e).__name__}: {e}")
if frames == 0:
    print(f"    {op} [{me}] -> the broker closed the connection with no answer")
