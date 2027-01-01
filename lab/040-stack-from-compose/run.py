import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "level2"))
import lab
from lab import Host, Session, enter, release, say, verdict

lab.log_to(Path(__file__).with_name("results") / "run.log")
digest = release("main")
say("=== the release:", lab.REF + ":main", digest)


def level2():
    h = Host("040-new")
    h.level2()
    return h


def base():
    h = Host("040-today")
    lab.today(h)
    return h


def signed_in():
    h = Host("040-signin")
    h.level2(web=None, sign_in={"host": "box.example.com", "port": 4180})
    return h, h.update("--wait")


def shown(h):
    """What each container is, by Docker's word, less what is another each time."""
    found = {}
    for name, c in h.containers().items():
        host, config = c["HostConfig"], c["Config"]
        its = {k: host[k] for k in ("CapAdd", "CapDrop", "SecurityOpt", "ReadonlyRootfs", "Privileged", "PidMode", "IpcMode", "UTSMode", "UsernsMode", "CgroupnsMode", "Devices", "Sysctls", "Tmpfs", "DnsOptions", "ExtraHosts", "RestartPolicy", "PortBindings", "Init")}
        its |= {k: config[k] for k in ("User", "Cmd", "Entrypoint", "Env")} | {"Networks": sorted(c["NetworkSettings"]["Networks"])}
        its["mounts"] = sorted((m["Destination"], "rw" if m["RW"] else "ro") for m in c["Mounts"])
        its["labels"] = {k: v for k, v in config["Labels"].items() if k.startswith("claude-sandbox.") and k not in ("claude-sandbox.mounted", "claude-sandbox.inputs")}
        found[name] = its
    return found


with ThreadPoolExecutor(3) as pool:
    new, now, other = pool.submit(level2), pool.submit(base), pool.submit(signed_in)
    h, b, (s, signed) = new.result(), now.result(), other.result()
say("\n=== 1. root's files, and THE command on a machine without any container")
say(h.sh("ls -la /etc/claude-sandbox; cat /etc/claude-sandbox/compose.yml; sed 's/^/    /' /etc/claude-sandbox/.env; ls -la /var/lib/claude-sandbox/1234; ls /root/.docker 2>&1 || true"))
t, status, said = h.update("--wait")
say(f"$ {lab.COMMAND} --wait\n    exit {status} after {t:.1f} s, on a machine that had no image yet")
states = h.states()
say(json.dumps(states, indent=1))
ok = [verdict(status == 0 and len(states) == 12 and all(x == "running healthy" for x in states.values()), "all 12 containers of the stack are healthy after the one command")]
say("    stack.py ran:", "no" if not h.run("ls /run/claude-sandbox-stack")[0] == 0 else "yes", "(there is no /run/claude-sandbox-stack)")

say("\n=== 2. where each mount comes from")
sources = {}
for name, c in h.containers().items():
    for m in c["Mounts"]:
        at = m["Source"] if m["Type"] == "bind" else "volume " + m["Name"]
        spec = next((x for x in c["HostConfig"]["Mounts"] or [] if x["Target"] == m["Destination"]), {})
        sources.setdefault(at + ("/" + spec["VolumeOptions"]["Subpath"] if m["Type"] == "volume" else ""), []).append(name)
for source, names in sorted(sources.items()):
    say(f"    {source}: {', '.join(sorted(names))}")
ok.append(verdict([x for x in sources if x.startswith("/run")] == ["/run/claude-sandbox"], "the one source under /run is the directory of the broker's socket"))

say("\n=== 3. against today's stack, which install-host.sh and install.sh of the base branch brought up")
a, z = shown(h), shown(b)
say(f"    containers: today {sorted(z)}\n                level 2 {sorted(a)}")
more = []
for name in sorted(set(a) & set(z)):
    for k in a[name]:
        if a[name][k] != z[name][k]:
            say(f"    {name}.{k}:\n        today   {json.dumps(z[name][k])}\n        level 2 {json.dumps(a[name][k])}")
            more.append((name, k))
unlike = [x for x in more if x not in (("agent", "mounts"), ("web", "Cmd"))]
ok.append(verdict(set(a) == set(z) and not unlike, f"no container differs but the agent service's, which has the home copies as a mount of their own now (others: {unlike})"))

say("\n=== 4. a run")
enter(h)
t = time.time()
r = Session(h).up()
said = r.talk("hello", until="answer 1", within=20)
say(f"    the run {r.run} is up after {time.time() - t:.1f} s; its containers: {list(r.containers())}")
say("    " + "\n    ".join(said.splitlines()[-4:]))
said2 = r.talk("and again", until="answer 2", within=20)
say("    " + "\n    ".join(said2.splitlines()[-2:]))
ok.append(verdict("answer 1 to 'hello'" in said and "answer 2 to 'and again', after ['hello']" in said2, "the run built its agent's image, started and answers"))
runs = h.sh("docker inspect -f '{{.Config.Image}} {{.Image}}' " + r.own[0]).split()
say(f"    the run's own container is of {runs[1][:19]}, the jobs container of {h.containers()['jobs']['Image'][:19]}")
say("    the web UI at its port:", h.sh("curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8787/"))
r.stop()

say("\n=== 4b. which of the broker's operations of the stack (stack.py) still work with root's small file, unchanged")
ASK = "import json,socket,sys\ns=socket.socket(socket.AF_UNIX); s.settimeout(60); s.connect('/run/claude-sandbox-host/stack.sock'); s.sendall(json.dumps({'v':1,'op':sys.argv[1],'args':json.loads(sys.argv[2])}).encode()+b'\\n'); x=json.loads(s.makefile().readline()); print('works' if 'result' in x else 'does not: '+x['error'][:150])"
for op, args in (("stack.token", {}), ("stack.status", {}), ("stack.export", {}), ("stack.up", {}), ("stack.restart", {"container": "poll"})):
    say(f"    {op}: " + h.sh(f"python3 -I - {op} '{json.dumps(args)}'", input=ASK, user="nina").strip())

say("\n=== 5. with the Google sign-in in place of the published port")
say(f"    exit {signed[1]} after {signed[0]:.1f} s; {json.dumps(s.states())}")
code = s.sh("for i in 1 2 3 4 5 6 7 8 9 10; do c=$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:4180/ping); [ $c = 200 ] && break; sleep 1; done; echo $c").strip()
ok.append(verdict(signed[1] == 0 and len(s.states()) == 13 and code == "200", f"13 containers, the sign-in answers at its port ({code})"))

say("\n=== 6. the alternative: today's rendered file, by Compose alone")
b.sh("docker rm -f $(docker ps -aq) >/dev/null; umount /run/claude-sandbox-stack/* ; rm -rf /run/claude-sandbox-stack")
status, said = b.run("sudo docker compose -f /etc/claude-sandbox/compose.yml up -d </dev/null 2>&1")
say(f"    exit {status}: {said.strip().splitlines()[-1]}")
ok.append(verdict(status != 0, "it does not come up, since nothing is under /run/claude-sandbox-stack"))
say(f"\nVERDICT {'confirmed' if all(ok) else 'NOT confirmed'}")
for x in (h, b, s):
    x.close()
