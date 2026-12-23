# Runs in the service's container: the double-forked escapee job alone, through the executor at "job".
import json, socket
s = socket.create_connection(("job", 9100), 5); f = s.makefile("rwb")
f.write(json.dumps({"argv": ["sh", "-c", "(setsid sh -c 'sleep 1005 &' &); sleep 1006"], "env": {"PATH": "/usr/local/bin:/usr/bin:/bin"}, "timeout": 2}).encode() + b"\n"); f.flush()
print("escapee job:", json.loads(f.readline()))
