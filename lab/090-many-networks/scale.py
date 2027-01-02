#!/usr/bin/env python3
"""Sessions come and go beside a running gateway: how long each step takes, what it costs the gateway, and whether anybody's open connection notices."""
import json, os, statistics as st, subprocess, sys, threading, time
from concurrent.futures import ThreadPoolExecutor
from generate import config
P, NET, IMG, WORK = (os.environ[k] for k in ("P", "NET", "IMG", "WORK")); ISO = os.environ["ISO"].split(); KINDS = ("executor", "agent", "demo"); took = {}
def sh(*a, check=True): r = subprocess.run(a, capture_output=True, text=True); assert not check or r.returncode == 0, (a, r.stderr[-300:]); return r.stdout.strip() or r.stderr.strip()
def timed(what, *a): t = time.time(); sh(*a); took.setdefault(what, []).append(time.time() - t)
state = json.load(open(f"{WORK}/state.json"))
def write(): s = json.dumps(config(state), indent=1); open(f"{WORK}/c/.new", "w").write(s); os.chmod(f"{WORK}/c/.new", 0o644); os.rename(f"{WORK}/c/.new", f"{WORK}/c/config.yaml"); return s
def container(run, i, kind):
    o = 20 + 3 * run + i; n, a = f"{P}-{kind}-r{run}", f"{NET}.{o}"
    timed("network create", "docker", "network", "create", "--subnet", f"{a}.0/24", *ISO, n)
    timed("container create and start", "docker", "run", "-d", "--init", "--name", n, "--network", n, "--ip", f"{a}.10", "--user", "1000:1000", "--cap-drop", "ALL", "-v", f"{os.path.dirname(os.path.abspath(__file__))}:/x:ro", IMG, *(("python3", "/opt/svc.py", n, "8000") if kind == "demo" else ("sleep", "infinity")))
    timed("gateway connect", "docker", "network", "connect", "--ip", f"{a}.2", "--alias", "gateway", "--alias", "sandbox", n, f"{P}-gw")
    return {"address": f"{a}.10", "kind": kind, "run": f"r{run}"}
ask = lambda run, r: sh("docker", "exec", f"{P}-executor-r{run}", "curl", "-s", "-m", "1", "-o", "/dev/null", "-w", "%{http_code}", "-d", "x", f"http://sandbox/runs/r{r}/token", check=False)
def start(run, pool=None):
    t = time.time(); made = list((pool.map if pool else map)(lambda k: container(run, *k), enumerate(KINDS))); t1 = time.time()
    state["containers"] += made; write()
    while ask(run, run) != "200": time.sleep(.02)
    return t1 - t, time.time() - t1
def end(run):
    state["containers"] = [c for c in state["containers"] if c["run"] != f"r{run}"]; write()
    for k in KINDS: timed("gateway disconnect", "docker", "network", "disconnect", f"{P}-{k}-r{run}", f"{P}-gw")
    sh("docker", "rm", "-f", *[f"{P}-{k}-r{run}" for k in KINDS]); sh("docker", "network", "rm", *[f"{P}-{k}-r{run}" for k in KINDS])
memory = lambda: sh("docker", "stats", "--no-stream", "--format", "{{.MemUsage}}", f"{P}-gw").split(" /")[0]
nets = lambda: len(json.loads(sh("docker", "inspect", f"{P}-gw"))[0]["NetworkSettings"]["Networks"])
def latency(run): return sh("docker", "exec", f"{P}-executor-r{run}", "python3", "-c", f"""
import http.client,time
c=http.client.HTTPConnection('sandbox',80); t=[]
for _ in range(300): a=time.time(); c.request('GET','/runs/r{run}/token'); c.getresponse().read(); t.append(time.time()-a)
t.sort(); print(f'{{1000*t[150]:.2f}} ms median, {{1000*t[285]:.2f}} at 95 %')""")
def say(*a): print(*a, flush=True)
say(f"the gateway alone with the services and the driver: {nets()} networks, {memory()}")
with ThreadPoolExecutor(3) as pool:
    a = start(0); say(f"session 1, its three containers one after another: networks, containers, connects {a[0]:.2f} s, then the rule {a[1]:.2f} s"); first = {k: st.mean(v) for k, v in took.items()}; say("  each: " + ", ".join(f"{k} {v:.2f} s" for k, v in first.items()))
    a = start(1, pool); say(f"session 2, its three side by side: {a[0]:.2f} s, then the rule {a[1]:.2f} s")
    say("op latency with 2 sessions:", latency(0))
    watch = subprocess.Popen(["docker", "exec", f"{P}-driver", "python3", "/x/hold.py", "events", "/events"], stdout=subprocess.PIPE, text=True)
    watch2 = subprocess.Popen(["docker", "exec", f"{P}-agent-r0", "python3", "/x/hold.py", "tunnel", "/runs/r0/tunnel"], stdout=subprocess.PIPE, text=True); time.sleep(.5)
    t = time.time()
    for r in range(2, 19): start(r, pool)
    say(f"sessions 3 to 19 in {time.time() - t:.1f} s"); took.clear(); a = start(19); say(f"session 20, one after another: {a[0]:.2f} s, then the rule {a[1]:.2f} s; each: " + ", ".join(f"{k} {st.mean(v):.2f} s" for k, v in took.items()))
    text = write(); say(f"at 20 sessions: {nets()} networks, gateway {memory()}, config {len(text)} bytes, {text.count(chr(10))} lines as JSON, {len(json.loads(text)['routes'])} routes, {len(state['containers'])} callers; op latency {latency(0)}")
    say("session 5's executor at its own run, at another's:", ask(5, 5), ask(5, 6), "| its demo, another's:", *(sh("docker", "exec", f"{P}-executor-r5", "curl", "-s", "-m", "2", "-o", "/dev/null", "-w", "%{http_code}", "-H", f"Host: demo.r{r}:8000", "http://gateway/", check=False) for r in (5, 6)))
    t = time.time(); [end(r) for r in range(10, 20)]; say(f"ten sessions ended in {time.time() - t:.1f} s; gateway disconnect {st.mean(took['gateway disconnect']):.2f} s each; now {nets()} networks, {memory()}")
    a = start(10); say(f"a session in the place of one that ended: {a[0]:.2f} s, the rule {a[1]:.2f} s")
say("the gateway was restarted", sh("docker", "inspect", "-f", "{{.RestartCount}}", f"{P}-gw"), "times, its process is the one of before:", sh("docker", "inspect", "-f", "{{.State.StartedAt}}", f"{P}-gw") == os.environ["STARTED"])
sh("docker", "exec", f"{P}-driver", "touch", "/tmp/stop"); sh("docker", "exec", f"{P}-agent-r0", "touch", "/tmp/stop"); say("open all the while:", watch.communicate()[0].strip(), "|", watch2.communicate()[0].strip())
# how far it goes: networks alone, without containers, to 150 on the gateway
took.clear(); more = [(f"{P}-more-{i}", f"10.190.{i}.0/24") for i in range(150 - nets())]
with ThreadPoolExecutor(6) as pool: list(pool.map(lambda m: sh("docker", "network", "create", "--subnet", m[1], *ISO, m[0]), more))
for n, _ in more: timed("connect", "docker", "network", "connect", n, f"{P}-gw")
say(f"and further: {nets()} networks on the gateway, nothing refused; connect, the first ten {st.mean(took['connect'][:10]):.2f} s, the last ten {st.mean(took['connect'][-10:]):.2f} s; gateway {memory()}; ops still answered: {ask(0, 0)}")
