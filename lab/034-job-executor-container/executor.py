# The job executor of a run's job container: one TCP listener (port 9100) on the run's network; each
# connection carries one request line {"argv", "env", "timeout"}, run with today's job runner
# (cs/server/jobs.py, a verbatim copy), answered with one line {"ok": value} or {"error": [kind, msg]}.
import json, os, socket, sys, threading
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cs.server import jobs
def serve(c):
    f = c.makefile("rwb")
    req = json.loads(f.readline())
    try:
        ans = {"ok": jobs.run(req["argv"], req["env"], None, req["timeout"])}
    except jobs.Error as e:
        ans = {"error": [e.kind, e.message]}
    f.write(json.dumps(ans).encode() + b"\n"); f.flush(); c.close()
s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.bind(("0.0.0.0", 9100)); s.listen(64)
print("executor ready, uid", os.getuid(), "systemd scopes:", jobs.scopes(), flush=True)
while True:
    c, _ = s.accept(); threading.Thread(target=serve, args=(c,), daemon=True).start()
