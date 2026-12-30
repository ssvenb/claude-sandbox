"""The lab's harness for the level-2 experiments (040 to 049): a stand-in host with the stack on it. The standard library alone; nothing of the product is imported.

    Host(name)            a stand-in host (Dockerfile), booted, with the checkout's files of HEAD in nina's home (nobody lingers, nobody logs in)
      .level2(**options)  patch_product.py on that copy, its install-host.sh for real, then host_part.py (options: its JSON); no container is started
      .update(*more)      THE command: sudo docker compose -f /etc/claude-sandbox/compose.yml up -d, with no terminal
      .sh(cmd) .run(cmd)  a shell command as root: its output (an error stops the experiment); (exit status, output)
      .ids() .states()    {service: container's id and start}; {service: "running healthy" …}
      .healthy(within)    seconds until every container of the project's runs and is healthy (one without a check: runs), else fails, saying which
      .units(when)        units.py there: (whether only the broker's two are there, its report)
      .reboot()           a clean shutdown by systemd and a new PID 1, /run and /tmp empty
    enter(h)              a project `p` for runs, by the product's own import in the sweep's container
    Session(h)            a run of `p` on a terminal, started as a driver starts it: .type(text) .read() .check(…)
    say(…)                into the log, results/<name>.log, and on the screen"""
from __future__ import annotations

import base64
import json
import re
import secrets
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
UID, GID = 1234, 1235
COMMAND = "sudo docker compose -f /etc/claude-sandbox/compose.yml up -d"
REF = "registry.lab/ssvenb/claude-sandbox-stack"
CHECKOUT = "/home/nina/sandbox checkout"
OUT = None


def log_to(path):
    global OUT
    Path(path).parent.mkdir(exist_ok=True)
    OUT = open(path, "w", buffering=1)


def say(*words):
    text = " ".join(map(str, words))
    print(text, flush=True)
    if OUT:
        print(text, file=OUT)


def verdict(ok, text):
    say(f"{'PASS' if ok else 'FAIL'}  {text}")
    return bool(ok)


def release(tag, *change, edit=()):
    """release.py's: the artifact's digest."""
    done = subprocess.run([sys.executable, HERE / "release.py", tag, *(x for c in change for x in ("--change", c)), *(x for e in edit for x in ("--edit", e))], capture_output=True, text=True)
    if done.returncode:
        raise RuntimeError(done.stdout + done.stderr)
    return done.stdout.split()[-1]


class Host:
    def __init__(self, name, image="csl2-host", args=()):
        self.name, self.t0 = f"csl2-{name}", time.monotonic()
        subprocess.run(["docker", "rm", "-fv", self.name], capture_output=True)
        subprocess.run(["docker", "run", "-d", "--privileged", "--cgroupns", "private", "--network", "csl2", "--name", self.name, "--hostname", "box", "--tmpfs", "/run", "--tmpfs", "/run/lock", "--tmpfs", "/tmp:exec",
                        "--volume", "/var/lib/docker", *args, image], check=True, capture_output=True)
        self.booted()
        tar = subprocess.run(["git", "-C", ROOT, "archive", "HEAD", "--", ".", ":(exclude)lab", ":(exclude)research", ":(exclude)web"], capture_output=True, check=True).stdout
        subprocess.run(["docker", "exec", "-i", "-u", "nina", self.name, "sh", "-c", f"mkdir -p '{CHECKOUT}' && tar xf - -C '{CHECKOUT}'"], input=tar, check=True)

    def run(self, command, input=None, timeout=600, user="root"):
        done = subprocess.run(["docker", "exec", *(["-i"] if input is not None else []), "-u", user, self.name, "bash", "-c", command], input=input, capture_output=True, text=True, errors="replace", timeout=timeout)
        return done.returncode, done.stdout + done.stderr

    def sh(self, command, **more):
        status, said = self.run(command, **more)
        if status:
            raise RuntimeError(f"{command[:300]}: exit {status}\n{said[-3000:]}")
        return said

    def booted(self, within=120):
        end = time.monotonic() + within
        while time.monotonic() < end:
            if self.run("docker version >/dev/null 2>&1")[0] == 0:
                return
            time.sleep(0.3)
        raise RuntimeError("the host did not boot")

    def put(self, file, at):
        subprocess.run(["docker", "cp", "-q", HERE / file, f"{self.name}:{at}"], check=True)

    def install_host(self):
        self.said = self.sh(f"cd / && '{CHECKOUT}/install-host.sh' --user nina")

    def host_part(self, tag="main", **options):
        self.put("host_part.py", "/root/host_part.py")
        o = {"uid": UID, "gid": GID, "range": "10.213.0.0/16", "ref": f"{REF}:{tag}" if not tag.startswith("sha256") else f"{REF}@{tag}", "web": {"address": "127.0.0.1", "port": 8787}, **options}
        return self.sh("python3 -I /root/host_part.py \"$(cat)\"", input=json.dumps(o))

    def level2(self, tag="main", **options):
        self.put("patch_product.py", "/root/patch_product.py")
        self.sh(f"python3 -I /root/patch_product.py '{CHECKOUT}'")
        self.install_host()
        return self.host_part(tag, **options)

    def update(self, *more):
        """(seconds, exit status, what it said)"""
        t = time.monotonic()
        status, said = self.run(" ".join([COMMAND, *more]) + " </dev/null")
        return time.monotonic() - t, status, said

    def containers(self):
        ids = self.sh("docker ps -aq --no-trunc --filter label=com.docker.compose.project=claude-sandbox").split()
        return {c["Config"]["Labels"]["com.docker.compose.service"]: c for c in (json.loads(self.sh("docker inspect " + " ".join(ids))) if ids else [])}

    def ids(self):
        return {n: (c["Id"][:12], c["State"]["StartedAt"]) for n, c in self.containers().items()}

    def states(self):
        return {n: c["State"]["Status"] + " " + (c["State"].get("Health") or {"Status": "(no check)"})["Status"] for n, c in sorted(self.containers().items())}

    def healthy(self, within=120, wanted=None):
        t = time.monotonic()
        its = {}
        while time.monotonic() - t < within:
            code, _ = self.run("docker info >/dev/null 2>&1")
            its = self.states() if code == 0 else {}
            if its and all(s in ("running healthy", "running (no check)") for s in its.values()) and (not wanted or set(its) >= set(wanted)):
                return round(time.monotonic() - t, 1)
            time.sleep(0.5)
        say("NOT all healthy:", its)
        return None

    def units(self, when):
        self.put("units.py", "/root/units.py")
        status, said = self.run(f"python3 -I /root/units.py {when!r}")
        say(said.rstrip())
        return status == 0

    def reboot(self, meanwhile=None):
        subprocess.run(["docker", "stop", "-t", "60", self.name], check=True, capture_output=True)
        subprocess.run(["docker", "start", self.name], check=True, capture_output=True)
        self.t0 = time.monotonic()
        if meanwhile:
            meanwhile()

    def close(self):
        subprocess.run(["docker", "rm", "-fv", self.name], capture_output=True)


def enter(h):
    what = {"settings": {"groups": ["g"], "agents": {"claude": {"profiles": [{"name": "main", "auth": "tok", "agentVersion": "1.2.3"}]}}}, "roles": {}, "groups": {"g": {"agentProfile": "main"}},
            "projects": {"p": {"group": "g", "repo": "https://github.com/o/widget.git"}}, "authentications": {"tok": {"type": "claude-token", "token": "of-the-lab"}}, "authentication-files": {}}
    said = json.loads(h.sh("docker exec -i claude-sandbox-sweep-1 /opt/venv/bin/python /opt/claude-sandbox/src/interfaces/driver/host/importing.py", input=json.dumps(what)))
    if "ok" not in said:
        raise RuntimeError(str(said))


DRIVER = r'''
import base64, json, os, sys, threading, time
sys.path.insert(0, "/opt/claude-sandbox/src")
from interfaces.driver.host import sessions
a = json.loads(sys.argv[1])
held = sessions.connect()
if a["what"] == "start":
    said = held.terminal(["--project", "p", "--run-id", a["run"]], project="p", run_id=a["run"], kind="run", size=[24, 200])["session"]
elif a["what"] == "talk":  # all that was printed from byte `since` on, `text` typed, until `until` was printed or `within` is over
    stream = held.attach(a["id"], since=a["since"])
    first = next(iter(stream))["ok"]
    got, end = [base64.b64decode(first["printed"])], time.time() + a["within"]
    if a.get("text"):
        stream.send({"in": base64.b64encode((a["text"] + "\r").encode()).decode()})
    threading.Timer(a["within"], stream.close).start()
    try:
        for m in stream:
            if "o" in m:
                got.append(base64.b64decode(m["o"]))
            if a.get("until") and a["until"].encode() in b"".join(got) or "end" in m or time.time() > end:
                break
    except Exception as e:
        pass
    said = {"printed": base64.b64encode(b"".join(got)).decode()}
else:
    said = getattr(held, a["what"])(a["id"])
print(json.dumps(said))
os._exit(0) if sys.stdout.flush() is None else 0
'''


class Session:
    """A run on a terminal, its agent the lab's (release.py, AGENT)."""

    def __init__(self, h, via="sweep"):
        self.h, self.via, self.run = h, via, secrets.token_hex(3)
        self.printed = b""
        self.id = self.ask("start", run=self.run)["id"]
        self.agent = f"sandbox-{self.run}"
        self.own = [f"claude-sandbox-run-{self.id}", f"claude-sandbox-executor-{self.id}", self.agent]

    def ask(self, what, **more):
        status, said = self.h.run(f"docker exec -i claude-sandbox-{self.via}-1 /opt/venv/bin/python - '{json.dumps({'what': what, **more})}'", input=DRIVER)
        if status:
            raise RuntimeError(said[-2500:])
        return json.loads(said.splitlines()[-1])

    def talk(self, text=None, until=None, within=20):
        """What was printed since the last look, `text` typed meanwhile."""
        said = base64.b64decode(self.ask("talk", id=self.id, since=len(self.printed), text=text, until=until, within=within)["printed"])
        self.printed += said
        return said.decode(errors="replace")

    def up(self, within=120):
        end = time.monotonic() + within
        while time.monotonic() < end:
            if self.h.run(f"docker inspect -f '{{{{.State.Running}}}}' {self.agent}")[1].strip() == "true":
                return self
            if self.ask("get", id=self.id)["exit"] is not None:
                break
            time.sleep(0.5)
        raise RuntimeError("the run did not come up: " + self.talk(within=2)[-3000:])

    def containers(self):
        """{its container: (id, start)}: the run's own, the executor's and the agent's."""
        return {n.rsplit("-", 1)[0] if n != self.agent else "agent": tuple(self.h.sh(f"docker inspect -f '{{{{.Id}}}} {{{{.State.StartedAt}}}} {{{{.State.Running}}}}' {n}").split()) for n in self.own}

    def ticks(self):
        """The numbers of the lines printed so far, and whether none is missing or twice."""
        n = [int(x) for x in re.findall(r"tick (\d+)", self.printed.decode(errors="replace"))]
        return (n[0], n[-1], n == list(range(n[0], n[-1] + 1))) if n else (0, 0, False)

    def stop(self, wait=True):
        self.ask("stop", id=self.id)
        while wait and self.ask("get", id=self.id)["exit"] is None:
            time.sleep(0.3)


UV = "curl -LsSf https://astral.sh/uv/install.sh | sh"


def today(h, *flags):
    """The base branch's own installation on `h`, by its two installers, unchanged: from an archive as the release has it (.github/archive.py make), whose images come from ghcr.io by digest. claude-sandbox-stack.service with it."""
    import tempfile
    sys.path.insert(0, str(HERE))
    from release import IMAGES
    with tempfile.TemporaryDirectory() as d:
        subprocess.run([sys.executable, "-I", ROOT / ".github/archive.py", "make", f"{d}/a.tar.gz", json.dumps(IMAGES)], check=True, capture_output=True)
        with open(f"{d}/a.tar.gz", "rb") as f:
            subprocess.run(["docker", "exec", "-i", "-u", "nina", h.name, "bash", "-c", f"rm -rf '{CHECKOUT}' && mkdir '{CHECKOUT}' && tar xzf - --strip-components=1 -C '{CHECKOUT}'"], stdin=f, check=True)
    h.said = h.sh(f"cd / && '{CHECKOUT}/install-host.sh' --user nina")
    h.said += h.sh(f"export HOME=/home/nina USER=nina; '{CHECKOUT}/install.sh' --yes --no-launchers {' '.join(flags)}", user="nina", timeout=900)
