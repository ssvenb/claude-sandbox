# Runs in the service's container. Usage: bench.py N. The same trivial job N times through the job
# runner in this container (jobs.run, local) and N times through the job container's executor over the
# run network (remote: one TCP connection per job, as a service would ask). Then the limits through
# the executor: a timeout with children, a grandchild in another session and a double-forked escapee;
# an answer past 64 MiB; standard error past 64 MiB.
import json, os, socket, statistics, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cs.server import jobs
N = int(sys.argv[1]); ENV = {"PATH": "/usr/local/bin:/usr/bin:/bin"}
def remote(argv, timeout):
    s = socket.create_connection(("job", 9100), 5); s.settimeout(timeout + 30)
    f = s.makefile("rwb"); f.write(json.dumps({"argv": argv, "env": ENV, "timeout": timeout}).encode() + b"\n"); f.flush()
    ans = json.loads(f.readline()); s.close(); return ans
def local(argv, timeout):
    try:
        return {"ok": jobs.run(argv, ENV, None, timeout)}
    except jobs.Error as e:
        return {"error": [e.kind, e.message]}
def stats(xs):
    xs = sorted(xs); return {"median": round(statistics.median(xs), 4), "p95": round(xs[int(0.95 * len(xs)) - 1], 4), "max": round(xs[-1], 4)}
for label, argv in (("echo", ["sh", "-c", "echo 1"]), ("python", ["python3", "-c", "print(1)"])):
    res = {}
    for name, fn in (("local", local), ("remote", remote)):
        fn(argv, 30)  # warm up
        ts = []
        for _ in range(N):
            t = time.monotonic(); a = fn(argv, 30); ts.append(time.monotonic() - t)
            assert a == {"ok": 1}, a
        res[name] = stats(ts)
    print(f"trivial job {label} {argv}, {N} runs each: local {res['local']}  remote {res['remote']}  "
          f"remote-local median {res['remote']['median'] - res['local']['median']:+.4f} s, p95 {res['remote']['p95'] - res['local']['p95']:+.4f} s", flush=True)
t = time.monotonic()
a = remote(["sh", "-c", "sleep 1001 & sleep 1002 & setsid sleep 1003 & sleep 1004"], 2)
print(f"timeout job (children, a setsid grandchild): {a} after {time.monotonic() - t:.2f} s", flush=True)
t = time.monotonic()
a = remote(["sh", "-c", "(setsid sh -c 'sleep 1005 &' &); sleep 1006"], 2)
print(f"timeout job (a double-forked setsid escapee): {a} after {time.monotonic() - t:.2f} s", flush=True)
t = time.monotonic()
a = remote(["sh", "-c", "head -c 70000000 /dev/zero; sleep 1007"], 30)
print(f"answer past 64 MiB: {a} after {time.monotonic() - t:.2f} s", flush=True)
t = time.monotonic()
a = remote(["sh", "-c", "head -c 70000000 /dev/zero >&2; sleep 1008"], 30)
print(f"standard error past 64 MiB: {a} after {time.monotonic() - t:.2f} s", flush=True)
