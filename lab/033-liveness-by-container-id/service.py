# A stand-in for a service in its container that holds runs by their container's id, not a pid.
# It learns a run's end two ways, and logs each with the wall clock (one kernel, one clock):
#  (a) POLL: every POLL_S seconds, GET /v1.41/containers/<id>/json on the Docker socket mounted here
#      (a stand-in for the broker's sandbox.inspect: same Docker answer, without the broker's checks);
#  (b) CONN: a TCP connection the run's container opens to it over the run network and holds open;
#      its end (EOF or reset) is the run's end.
# Its runs live in /state/runs.json (the service's state, kept across its re-creation). On start it
# takes back only the runs whose container still runs (State.Running), forgets the others.
import http.client, json, os, socket, sys, threading, time
POLL_S = float(os.environ.get("POLL_S", "2"))
STATE = "/state/runs.json"
lock = threading.Lock()
runs = {}  # id -> {"name":..., "ended": {method: t}}
def log(*a):
    print(f"{time.time():.3f}", *a, flush=True)
class UnixHTTP(http.client.HTTPConnection):
    def __init__(self): super().__init__("localhost", timeout=10)
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX); self.sock.connect("/var/run/docker.sock")
def inspect(cid):
    c = UnixHTTP(); c.request("GET", f"/v1.41/containers/{cid}/json"); r = c.getresponse(); d = r.read(); c.close()
    if r.status == 404:
        return "gone"
    s = json.loads(d)["State"]
    return "running" if s["Running"] else s["Status"]
def load():
    try:
        return json.load(open(STATE))
    except (OSError, ValueError):
        return {}
def save():
    json.dump({cid: r["name"] for cid, r in runs.items()}, open(STATE + ".tmp", "w")); os.replace(STATE + ".tmp", STATE)
def ended(cid, how, detail):
    with lock:
        r = runs.get(cid)
        if r is None or how in r["ended"]:
            return
        r["ended"][how] = time.time()
    log("ENDED", how, r["name"], cid[:12], detail)
def poller():
    while True:
        with lock:
            ids = [cid for cid, r in runs.items() if "POLL" not in r["ended"]]
        for cid in ids:
            st = inspect(cid)
            if st != "running":
                ended(cid, "POLL", st)
        time.sleep(POLL_S)
def held(conn):
    cid = b""
    while not cid.endswith(b"\n"):
        b = conn.recv(100)
        if not b:
            return
        cid += b
    cid = cid.decode().strip()
    with lock:
        match = [k for k in runs if k.startswith(cid)]
    if not match:
        log("REFUSED", "connection for unknown run", cid); conn.close(); return
    cid = match[0]; log("HELD", runs[cid]["name"], cid[:12])
    try:
        while conn.recv(100):
            pass
        detail = "eof"
    except OSError as e:
        detail = f"error {e}"
    ended(cid, "CONN", detail)
def listener():
    s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.bind(("0.0.0.0", 9000)); s.listen()
    while True:
        c, _ = s.accept(); threading.Thread(target=held, args=(c,), daemon=True).start()
# start: take back what still runs
for cid, name in load().items():
    st = inspect(cid)
    if st == "running":
        runs[cid] = {"name": name, "ended": {}}; log("TAKEN_BACK", name, cid[:12])
    else:
        log("FORGOTTEN", name, cid[:12], st)
save()
try:
    seen_before = len(open("/state/new").read().splitlines())
except OSError:
    seen_before = 0
open("/state/new", "a").close()
threading.Thread(target=listener, daemon=True).start()
threading.Thread(target=poller, daemon=True).start()
log("READY", "uid", os.getuid(), "runs", len(runs))
# only lines handed in after this start are new
def reg():
    seen = seen_before
    while True:
        lines = open("/state/new").read().splitlines()
        for line in lines[seen:]:
            cid, name = line.split()
            with lock:
                runs[cid] = {"name": name, "ended": {}}; save()
            log("OPENED", name, cid[:12])
        seen = len(lines); time.sleep(0.1)
reg()
