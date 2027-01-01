"""What the probes of 056 to 064 share on the host that has the sandbox installed: a run of the lab's, opened on its services as a driver opens one, and its plugin's calls.
Run as the sandbox's user, who may use sudo (root alone reads the stack's service key) and Docker. Nothing of the product is imported.

    Run(n)                      a run open and held; .plugin the Wire of its plugin `virtualization`; .register(name, args, **spec) → the container; .out(name) its output so far;
                                .ended(name, within) its output once it ended; .end() the run's session ended (close_run); .drop() its connection gone, as when a run's process dies
    broker(op, **args)          the Docker broker, which the sandbox service itself asks: a network of the lab's (058)
    image()                     `claude-sandbox-kvmlab` built through the runtime port from the image `kvmlab-base` of ../kvm-host/image
    SLOW                        how many times slower this machine is than one with KVM (LAB_SLOW; 1): it multiplies how long is waited, and is no part of what is measured"""
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

from cs import Error, Wire, token

UID, GID = os.getuid(), os.getgid()
SLOW = float(os.environ.get("LAB_SLOW", "1"))
IMAGE = "claude-sandbox-kvmlab"
KEY = subprocess.run(["sudo", "cat", f"/var/lib/claude-sandbox/{UID}/service.key"], capture_output=True, check=True).stdout
clock = time.monotonic
bad = []
STATE = Path(f"/tmp/kvmlab-{UID}")  # what the lab has made, noted before it is made, and its SSH keys: clean() goes by this alone
STATE.mkdir(mode=0o700, exist_ok=True)
if STATE.is_symlink() or STATE.stat().st_uid != UID:
    sys.exit(f"{STATE} is not yours")


def note(what, name):
    with open(STATE / what, "a") as f:
        f.write(name + "\n")


def say(*words):
    print(*words, flush=True)


def verdict(ok, text):
    say("PASS " if ok else "FAIL ", text)
    if not ok:
        bad.append(text)
    return ok


def done():
    say(f"exit {int(bool(bad))}: {len(bad)} failed")
    sys.exit(bool(bad))


def sh(*argv, input=None, timeout=600):
    p = subprocess.run(argv, capture_output=True, text=True, input=input, timeout=timeout)
    return p.returncode, (p.stdout + p.stderr).strip()


def docker(*argv):
    return sh("sudo", "docker", *argv)


def there(name):
    """Whether Docker has the container, running or not: asked of Docker itself, not of what is tested."""
    return bool(docker("ps", "-aq", "--filter", f"name=^{name}$")[1])


def until(what, within, every=0.1):
    t = clock()
    while clock() - t < within:
        if found := what():
            return found
        time.sleep(every)
    return None


def broker(op, **args):
    with socket.socket(socket.AF_UNIX) as s:
        s.connect("/run/claude-sandbox/broker.sock")
        s.sendall(json.dumps({"v": 1, "op": op, "args": args}).encode() + b"\n")
        said = json.loads(s.makefile("rb").readline())
    if "result" not in said:
        raise RuntimeError(f"{op}: {said}")
    return said["result"]


class Run:
    def __init__(self, n):
        self.id = f"{0xab0000 + n:06x}-{os.getpid():08x}"
        note("runs", self.id)
        self.driver = Wire("sandbox", token("driver", KEY))
        self.driver.call("open_run", run=self.id, env={"RUN_ID": self.id[:6], "PATH": os.environ["PATH"]}, agent="lab", plugins=[{"name": "virtualization", "sibling": False}])
        self.held = Wire("sandbox", token("driver", KEY))
        self.held.call("hold_run", run=self.id)
        self.plugin = Wire("sandbox", token(f"plugin:virtualization@{self.id}", KEY))

    def port(self, op, **args):
        return self.plugin.call("runtime", op=op, args=args)

    def register(self, name, args, **spec):
        return self.plugin.call("register_container", spec={"name": name, "image": IMAGE, "command": args[0], "args": list(args[1:]), "unprivileged": True, **spec})

    def out(self, name):
        return self.port("workload.log", name=name)

    def ended(self, name, within):
        if not until(lambda: self.port("workload.inspect", name=name)["state"] == "ended", within, 0.5):
            say(f"{name} did not end within {within} s")
        return self.out(name)

    def end(self):
        self.driver.call("close_run", run=self.id)

    def drop(self):
        self.held.sock.shutdown(socket.SHUT_RDWR)
        self.held.close()

    def forget(self):
        for op in ("close_run", "forget_run"):
            try:
                self.driver.call(op, run=self.id)
            except Error as e:
                say(f"{op}: {e}")


def clean():
    """Whatever the lab's probes have left, however they ended: the runs, containers, volumes and networks that note() has, by their exact names, and the SSH keys. Nothing else is looked for."""
    noted = lambda what: list(dict.fromkeys((STATE / what).read_text().split())) if (STATE / what).exists() else []  # noqa: E731
    left, driver = [], Wire("sandbox", token("driver", KEY)) if noted("runs") else None
    for run in noted("runs"):
        for op in ("close_run", "forget_run"):
            try:
                driver.call(op, run=run)  # its containers go with it, then its volumes
            except Error:
                pass  # it is closed, or gone, already
        mine = lambda: docker("ps", "-aq", "--no-trunc", "--filter", f"label=claude-sandbox.run={run}")[1].split()  # noqa: B023, E731
        if not until(lambda: not mine(), 30):
            docker("rm", "-f", *mine())
        left += mine()
    networks = {n["name"] for n in broker("network.list")} if noted("networks") else set()
    for name in noted("networks"):
        if name in networks:
            try:
                broker("network.remove", network=name)
            except RuntimeError as e:
                left.append(str(e))
    if left:
        say("clean: STILL THERE:", left)
        return False
    shutil.rmtree(STATE)
    say("clean: nothing of the lab's runs is left")
    return True


def image(run):
    built = run.port("image.build", name=IMAGE, recipe=f"FROM kvmlab-base\nRUN echo lab:x:{UID}:{GID}::/tmp:/bin/sh >> /etc/passwd\n")  # ssh refuses a uid without an entry
    if built["exit"]:
        raise RuntimeError(built["output"])


def kvm_gid(run):
    return run.port("runtime.info")["kvm"]


def environment():
    for argv in (["uname", "-r"], ["systemd-detect-virt"], ["sh", "-c", "grep -m1 'model name' /proc/cpuinfo"], ["ls", "-ln", "/dev/kvm"], ["sudo", "docker", "version", "-f", "Docker {{.Server.Version}}"],
                 ["sudo", "docker", "info", "-f", "{{json .SecurityOptions}} {{range $k, $v := .Runtimes}}{{$k}} {{end}}"], ["sh", "-c", "sysbox-runc --version | sed -n 2,3p"]):
        say("#", " ".join(sh(*argv)[1].split()))
