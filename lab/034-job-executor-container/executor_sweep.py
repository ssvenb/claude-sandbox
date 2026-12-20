# Variant b of executor.py: the same, plus a sweep. Whenever the last running job ends, every process
# of the container outside the executor's own session (and PID 1's) is killed: what a double-forked
# job left behind, which jobs.kill() cannot find (it is no longer a descendant, nor in the job's
# group or session) and which no systemd scope holds here.
import json, os, signal, socket, sys, threading
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cs.server import jobs
active, lock = 0, threading.Lock()
def sweep():
    keep = {os.getsid(0), os.getsid(1)}
    for pid, parent, group, session in jobs._processes():
        if session not in keep and pid != os.getpid():
            try:
                os.kill(pid, signal.SIGKILL); print("swept", pid, flush=True)
            except OSError:
                pass
def serve(c):
    global active
    f = c.makefile("rwb"); req = json.loads(f.readline())
    with lock:
        active += 1
    try:
        ans = {"ok": jobs.run(req["argv"], req["env"], None, req["timeout"])}
    except jobs.Error as e:
        ans = {"error": [e.kind, e.message]}
    finally:
        with lock:
            active -= 1
            if active == 0:
                sweep()
    f.write(json.dumps(ans).encode() + b"\n"); f.flush(); c.close()
s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.bind(("0.0.0.0", 9100)); s.listen(64)
print("executor (sweep) ready, uid", os.getuid(), flush=True)
while True:
    c, _ = s.accept(); threading.Thread(target=serve, args=(c,), daemon=True).start()
