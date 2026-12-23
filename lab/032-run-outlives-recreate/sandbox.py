# The sandbox service stand-in. On start: find the runs by label (lab032.kind=run) and, for each
# whose container still runs, connect itself to the run's network again, check the holder through
# DIR/sock, and only then serve the run on that network (TCP 9000). With no run yet, start run R1:
# an isolated internal network cs-R1 and a run container holding DIR=/srv/sessions/R1 at the same path.
# The Docker API on the mounted socket stands in for the broker's network.* and stack.* ops.
import http.client, json, os, socket, threading, time
GEN = socket.gethostname()           # this container's short id: tells the generations apart
SESS = os.environ["SESSIONS"]
def log(*a): print(f"{time.time():.3f} sandbox[{GEN}]", *a, flush=True)
class UnixHTTP(http.client.HTTPConnection):
    def __init__(self): super().__init__("localhost", timeout=30)
    def connect(self): self.sock = socket.socket(socket.AF_UNIX); self.sock.connect("/var/run/docker.sock")
def api(method, path, body=None):
    c = UnixHTTP(); c.request(method, "/v1.41" + path, json.dumps(body) if body is not None else None,
                             {"Content-Type": "application/json"})
    r = c.getresponse(); d = r.read(); c.close()
    return r.status, (json.loads(d) if d and d[:1] in b"[{" else d)
def addr_on(net):
    st, me = api("GET", f"/containers/{GEN}/json")
    return me["NetworkSettings"]["Networks"][net]["IPAddress"]
def serve(run, net):
    ip = addr_on(net)
    s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.bind((ip, 9000)); s.listen()
    log(f"serving run {run} on {net} at {ip}:9000")
    while True:
        c, _ = s.accept(); c.sendall(f"sandbox {GEN} serves {run}\n".encode()); c.close()
def holder_says(run):
    u = socket.socket(socket.AF_UNIX); u.settimeout(3); u.connect(f"{SESS}/{run}/sock")
    return u.recv(200).decode().strip()
def take_back(run, net):
    st, ans = api("POST", f"/networks/{net}/connect", {"Container": GEN, "EndpointConfig": {"Aliases": ["sandbox"]}})
    log(f"connect to {net}: {st} {ans if st != 200 else 'ok'}")
    log(f"holder of {run} via DIR/sock: {holder_says(run)}")
    threading.Thread(target=serve, args=(run, net), daemon=True).start()
def start_run(run, sub):
    net = f"cs-{run}"; d = f"{SESS}/{run}"; os.makedirs(d, exist_ok=True)
    labels = {"lab032.kind": "run", "lab032.run": run}
    st, ans = api("POST", "/networks/create", {"Name": net, "Internal": True, "Labels": labels,
        "Options": {"com.docker.network.bridge.gateway_mode_ipv4": "isolated"}, "IPAM": {"Config": [{"Subnet": sub}]}})
    log(f"network.create {net}: {st}")
    st, ans = api("POST", f"/containers/create?name=run-{run}", {"Image": "py", "Labels": labels,
        "Cmd": ["python3", "-u", "/x/holder.py", d, run],
        "HostConfig": {"Binds": [f"{d}:{d}", "/x:/x:ro"], "Init": True, "NetworkMode": net}})
    log(f"stack.run run-{run}: {st}"); api("POST", f"/containers/{ans['Id']}/start")
    time.sleep(1); return net
log("started")
st, runs = api("GET", "/containers/json?all=1&filters=" + json.dumps({"label": ["lab032.kind=run"]}).replace(" ", ""))
if not runs:
    take_back("R1", start_run("R1", "10.32.1.0/24"))
for c in runs:
    run = c["Labels"]["lab032.run"]
    if c["State"] != "running":
        log(f"run {run}: container {c['State']}, not taken back"); continue
    log(f"found run {run} (container {c['Id'][:12]}, {c['Status']})"); take_back(run, f"cs-{run}")
while True: time.sleep(3600)
