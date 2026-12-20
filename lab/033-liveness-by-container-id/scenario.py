# Runs inside the stand-in host. Phase 1: three runs ended three ways (docker kill, docker stop,
# docker rm -f); detection latency per method. Phase 2: the service is re-created (rm + run, as compose
# re-creates it) while one of three runs ends; the new service takes back only the two still running,
# and their held connections come back.
import json, subprocess, sys, time
POLL_S = sys.argv[1] if len(sys.argv) > 1 else "2"
def sh(*a, check=True):
    return subprocess.run(a, capture_output=True, text=True, check=check).stdout.strip()
gid = sh("stat", "-c", "%g", "/var/run/docker.sock")
sh("sh", "-c", "rm -rf /state && mkdir -m 777 /state")
sh("docker", "network", "create", "--internal", "-o", "com.docker.network.bridge.gateway_mode_ipv4=isolated", "st033-run")
def start_service():
    sh("docker", "run", "-d", "--name", "svc", "--network", "st033-run", "--user", "1000", "--group-add", gid, "--cap-drop", "ALL",
       "-e", f"POLL_S={POLL_S}", "-v", "/var/run/docker.sock:/var/run/docker.sock", "-v", "/state:/state", "-v", "/x:/x:ro",
       "py", "python3", "/x/service.py")
def svc_log():
    return sh("docker", "logs", "svc")
def wait_for(pred, timeout=30):
    t = time.time()
    while time.time() - t < timeout:
        if pred():
            return True
        time.sleep(0.1)
    return False
def start_run(name):
    cid = sh("docker", "run", "-d", "--name", name, "--network", "st033-run", "--user", "1000", "--cap-drop", "ALL",
             "-v", "/x:/x:ro", "py", "python3", "/x/runner.py")
    with open("/state/new", "a") as f:
        f.write(f"{cid} {name}\n")
    return cid
def events(log):
    out = []
    for line in log.splitlines():
        p = line.split()
        if len(p) >= 2:
            out.append((float(p[0]), p[1:]))
    return out
start_service(); wait_for(lambda: "READY" in svc_log())
print("== phase 1: POLL_S =", POLL_S, "s")
ids = {n: start_run(n) for n in ("r-kill", "r-stop", "r-rmf")}
wait_for(lambda: svc_log().count("HELD") >= 3)
time.sleep(1)
acts = {}
for name, cmd in (("r-kill", ["docker", "kill", "r-kill"]), ("r-stop", ["docker", "stop", "-t", "2", "r-stop"]), ("r-rmf", ["docker", "rm", "-f", "r-rmf"])):
    acts[name] = time.time(); sh(*cmd); done = time.time()
    print(f"{name}: '{' '.join(cmd)}' at {acts[name]:.3f}, command returned after {done - acts[name]:.2f} s")
    time.sleep(0.2)
wait_for(lambda: svc_log().count("ENDED") >= 6, 30)
time.sleep(1)
print("  service's raw log:"); print("   " + svc_log().replace("\n", "\n   "))
print("  HELD lines per run (1 = no reconnect):", {n: svc_log().count(f"HELD {n} ") for n in ids})
for t, ev in events(svc_log()):
    if ev[0] == "ENDED":
        how, name = ev[1], ev[2]
        print(f"  {name:7s} {how:4s} detected {t - acts[name]:6.2f} s after the command ({' '.join(ev[4:])})")
print("== phase 2: the service is re-created while r-gone ends; r-a and r-b keep running")
ids2 = {n: start_run(n) for n in ("r-a", "r-b", "r-gone")}
wait_for(lambda: svc_log().count("HELD") >= 6)
sh("docker", "rm", "-f", "svc")
sh("docker", "kill", "r-gone")
time.sleep(1)
start_service(); wait_for(lambda: "READY" in svc_log())
wait_for(lambda: svc_log().count("HELD") >= 2, 10)
print("  new service's log:"); print("   " + svc_log().replace("\n", "\n   "))
print("  state after take-back:", {v: k[:12] for k, v in json.load(open("/state/runs.json")).items()})
print("  containers:", sh("docker", "ps", "-a", "--format", "{{.Names}}={{.State}}").replace("\n", " "))
