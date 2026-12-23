# ASM-31 inside a stand-in host: 300 isolated internal networks with explicit /28 subnets from
# 10.213.0.0/16, through Docker's Engine API (as the broker would, at /v1.41), each operation timed.
# One "service" container (uid 1000, --cap-drop ALL, one listener on 0.0.0.0:8000) connected to 150
# of them; one client per network connects to it. Prints a line per phase and a JSON summary.
import http.client, json, socket, statistics, subprocess, sys, time
N, M, V = int(sys.argv[1]), int(sys.argv[2]), "/v1.41"
class UnixHTTP(http.client.HTTPConnection):
    def __init__(self): super().__init__("localhost", timeout=120)
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX); self.sock.connect("/var/run/docker.sock")
def call(method, path, body=None):
    c = UnixHTTP(); t = time.monotonic()
    c.request(method, V + path, body=json.dumps(body) if body is not None else None, headers={"Content-Type": "application/json"})
    r = c.getresponse(); d = r.read(); c.close(); dt = time.monotonic() - t
    if r.status >= 300: raise SystemExit(f"{method} {path} -> {r.status} {d[:300]!r}")
    return dt, (json.loads(d) if d else {})
def subnet(i):  # the i-th /28 of 10.213.0.0/16
    return f"10.213.{(i * 16) // 256}.{(i * 16) % 256}/28"
def stats(name, xs):
    xs = sorted(xs); p95 = xs[min(len(xs) - 1, int(round(0.95 * len(xs))) - 1)]
    return {"op": name, "n": len(xs), "median": round(statistics.median(xs), 4), "p95": round(p95, 4), "max": round(xs[-1], 4)}
times = {"create": [], "connect": [], "disconnect": [], "remove": []}
series = {k: [] for k in times}
for i in range(N):
    dt, _ = call("POST", "/networks/create", {"Name": f"st031-n{i}", "Driver": "bridge", "Internal": True, "EnableIPv6": False,
            "Options": {"com.docker.network.bridge.gateway_mode_ipv4": "isolated", "com.docker.network.bridge.gateway_mode_ipv6": "isolated"},
            "IPAM": {"Config": [{"Subnet": subnet(i)}]}})
    times["create"].append(dt); series["create"].append((i, dt))
print(f"created {N} networks; networks now on the daemon: {len(call('GET', '/networks')[1])}", flush=True)
subprocess.run(["docker", "run", "-d", "--name", "st031-svc", "--network", "st031-n0", "--user", "1000", "--cap-drop", "ALL",
                "py", "python3", "-c", "import socket\ns=socket.socket();s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1);s.bind(('0.0.0.0',8000));s.listen(512)\nwhile 1:\n c,p=s.accept();c.sendall(p[0].encode());c.close()"],
               check=True, stdout=subprocess.DEVNULL)
for i in range(1, M):
    dt, _ = call("POST", f"/networks/st031-n{i}/connect", {"Container": "st031-svc"})
    times["connect"].append(dt); series["connect"].append((i, dt))
_, info = call("GET", "/containers/st031-svc/json")
ips = {n: v["IPAddress"] for n, v in info["NetworkSettings"]["Networks"].items()}
ifaces = subprocess.run(["docker", "exec", "st031-svc", "sh", "-c", "ls /sys/class/net | grep -vc '^lo$'"], capture_output=True, text=True).stdout.strip()
print(f"service on {len(ips)} networks, {ifaces} interfaces besides lo", flush=True)
# one client per network: a single container per network would take 150 container starts; instead one
# client container (started on the last network, which the service is not on) is connected to each
# network in turn (connect, connect to the service there, disconnect)
subprocess.run(["docker", "run", "-d", "--name", "st031-cli", "--network", f"st031-n{N - 1}", "py", "sleep", "3600"], check=True, stdout=subprocess.DEVNULL)
ok, bad = 0, []
for i in range(M):
    n = f"st031-n{i}"
    call("POST", f"/networks/{n}/connect", {"Container": "st031-cli"})
    r = subprocess.run(["docker", "exec", "st031-cli", "python3", "-c",
                        f"import socket;s=socket.create_connection(('{ips[n]}',8000),3);print(s.recv(64).decode())"], capture_output=True, text=True)
    peer = r.stdout.strip()
    if r.returncode == 0 and peer.startswith(subnet(i).rsplit('.', 1)[0]):
        ok += 1
    else:
        bad.append((n, r.stdout.strip(), r.stderr.strip()[-120:]))
    call("POST", f"/networks/{n}/disconnect", {"Container": "st031-cli", "Force": True})
print(f"TCP connections accepted on {ok} of {M} networks; failures: {bad[:5]}", flush=True)
for i in range(1, M):
    dt, _ = call("POST", f"/networks/st031-n{i}/disconnect", {"Container": "st031-svc", "Force": False})
    times["disconnect"].append(dt); series["disconnect"].append((i, dt))
subprocess.run(["docker", "rm", "-f", "st031-svc", "st031-cli"], stdout=subprocess.DEVNULL)
for i in range(N):
    dt, _ = call("DELETE", f"/networks/st031-n{i}")
    times["remove"].append(dt); series["remove"].append((i, dt))
summary = [stats(k, v) for k, v in times.items()]
for k, s in series.items():  # growth: median of the first and the last tenth
    xs = [d for _, d in s]; t = max(1, len(xs) // 10)
    for row in summary:
        if row["op"] == k:
            row["first_tenth_median"] = round(statistics.median(xs[:t]), 4); row["last_tenth_median"] = round(statistics.median(xs[-t:]), 4)
print("SUMMARY " + json.dumps(summary))
print("ALL_UNDER_0.5s", all(r["max"] < 0.5 for r in summary))
json.dump(series, open("/results/series.json", "w"))
