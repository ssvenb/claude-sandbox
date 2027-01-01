"""The virtualization plugin's KVM broker on the services' stack (stack_host.py, stack_runs.py: a real Docker under a real systemd, runs started as every driver starts them), for test_stack_kvm.py and test_stack_kvm_runs.py, where no VM boots, and test_stack_kvm_vm.py and test_stack_kvm_waits.py, whose VMs do.

    made(kvm)               the host, installed, with its agent's image, its image server and its projects: `kvm` whether its /dev/kvm is this machine's own. Without: a device by that name that opens and is no KVM (/dev/null's), so that all goes its way up to QEMU, which ends at once;
                            an image that is streamed slowly (SLOW) keeps a VM coming up for as long as a test wants
    settings(host, **its)   the plugin's settings of this machine; the default ones (MACHINE) without
    project(host, name, …)  a project with `kvm` on, and these settings of the plugin's
    device(host, how)       /dev/kvm as "opens" or "denied": to whoever is not root
    Rules                   what a runc in front of Docker's changes of a container that Docker makes: `forwards` (the VM's container forwards packets, as an earlier Docker broker made it), `exits` and `silent` (the KVM broker's program is another, that ends or serves nobody)
    kvm(host, s, "up …")    a command in the agent's container, once its agent stage ran: a Done; background(…) the same that goes on: `.status()` None as long as it does, `.said()`, `.kill()`
    broker(host, s)         the name of the KVM broker's container; vms(host, s) the VM's containers there are, as Docker has them (of any run without `s`); volume(host, s) the files in the run's volume of the plugin's
    status(host, s)         what `kvm status` prints, its form checked (VIRT-29); state(host, s) of the VM: "up", "coming up" or None; why(host, s) why the last one ended
    url(host, how, name)    where the image server hands out the image: "image" as it is, "slow" half of it at once and the rest once released(host, …), "stall" half and then nothing, "cut" half and the end; asked(host) who asked for what

Pinned: the command is the plugin's bin/kvm; the broker is the one process of the plugin's (SBX-38), whose container's name says so; the VM's container is the one that has /dev/kvm."""
from __future__ import annotations

import json
import re
import secrets
import shlex

from acceptance import stack_host
from acceptance.stack_host import NAME, SETTINGS, Done
from real.acceptance.stack import stack_runs
from real.acceptance.stack.stack_runs import RECIPE, Runs, container, lay_out, names

PORT = 9779  # the image server's
GROUP_ID = 4321  # the device's, where the test makes it
MACHINE = {"hostVms": 2, "cpus": 2, "memoryGb": 2, "idleMinutes": 5}
SLOW = "slow"
AGENTS = RECIPE.replace("\nENTRYPOINT", """
RUN apk add --no-cache jq openssh-client openssh-keygen rsync qemu-img && ln -s /opt/plugins/virtualization/bin/kvm /usr/local/bin/kvm
COPY agents /opt/agents
COPY plugins /opt/plugins
COPY src /usr/local/lib/sandbox
ENTRYPOINT""", 1)
MARK = "of-the-agents-image-" + secrets.token_hex(8)  # in each image's first half
TOOLS = "FROM debian:trixie-slim\nRUN apt-get update && apt-get install -y --no-install-recommends qemu-utils\n"
# good: blank but for its marks, boots nothing. The others each have the one thing of SEC-154 or SEC-153 that is refused.
IMAGES = f"""set -e
cd /w
yes {MARK} | head -c 6000000 >raw.img || true
head -c 6000000 /dev/urandom >>raw.img
truncate -s 1G raw.img
qemu-img convert -O qcow2 raw.img good.qcow2
qemu-img create -q -f qcow2 -b good.qcow2 -F qcow2 backing.qcow2
qemu-img create -q -f qcow2 -o data_file=data.raw,data_file_raw=on data-file.qcow2 64M
cp good.qcow2 snapshot.qcow2 && qemu-img snapshot -c one snapshot.qcow2
qemu-img create -q -f qcow2 virtual.qcow2 3G
head -c 100000 raw.img >no-qcow2.img
qemu-img create -q -f qcow2 blank.qcow2 1G
cp good.qcow2 large.qcow2 && truncate -s 1100M large.qcow2
rm raw.img
sha256sum *.qcow2 no-qcow2.img
"""
SERVER = r'''
import http.server, json, os, sys, threading, time
address, port = sys.argv[1], int(sys.argv[2])
asked, released = [], set()

class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        how, _, rest = self.path.strip("/").partition("/")
        if how == "asked":
            return self.said(json.dumps(asked).encode())
        if how == "release":
            released.add(rest)
            return self.said(b"{}")
        asked.append({"from": self.client_address[0], "path": self.path})
        token, _, name = rest.partition("/")
        path = os.path.join("/root/images", os.path.basename(name))
        if how not in ("image", "slow", "stall", "cut") or not os.path.isfile(path):
            return self.send_error(404)
        size = os.path.getsize(path)
        self.send_response(200)
        self.send_header("Content-Length", str(size))
        self.end_headers()
        with open(path, "rb") as f:
            left = size if how == "image" else size // 2
            while left and (part := f.read(min(left, 1 << 20))):
                self.wfile.write(part)
                left -= len(part)
            self.wfile.flush()
            if how == "stall":
                time.sleep(600)
            while how == "slow" and token not in released:
                self.wfile.write(f.read(64))
                self.wfile.flush()
                time.sleep(1)
            if how == "slow":
                while part := f.read(1 << 20):
                    self.wfile.write(part)

    def said(self, data):
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

http.server.ThreadingHTTPServer((address, port), Handler).serve_forever()
'''
RUNC = r'''#!/usr/bin/python3 -I
import json, os, sys
REAL, RULES = "/usr/local/bin/runc.real", "/run/runc-rules.json"
if "create" in sys.argv and os.path.exists(RULES):
    rule = json.load(open(RULES))
    where = os.path.join(sys.argv[sys.argv.index("--bundle") + 1], "config.json")
    its = json.load(open(where))
    vm = any(d["path"] == "/dev/kvm" for d in its["linux"].get("devices") or [])
    if vm and rule == "forwards":
        its["linux"].setdefault("sysctl", {})["net.ipv4.ip_forward"] = "1"
    if not vm and rule in ("exits", "silent") and any("plugins/virtualization/" in a for a in its["process"]["args"]):
        end = "exit 7" if rule == "exits" else "sleep 600"
        its["process"]["args"] = ["/bin/sh", "-c", "for n in $(seq 30); do echo \"line <$n> of the broker\"; done; " + end]
    with open(where, "w") as f:
        json.dump(its, f)
os.execv(REAL, [REAL, *sys.argv[1:]])
'''
OPENS = "import os, sys\nos.setgroups([]); os.setgid(int(sys.argv[1])); os.setuid(1234)\nos.close(os.open('/dev/kvm', os.O_RDWR))"
# KVM_GET_API_VERSION, as root: whether it is KVM, and answers.
IS_KVM = "import fcntl, os\nprint(fcntl.ioctl(os.open('/dev/kvm', os.O_RDWR), 0xAE00, 0))"


class WithADevice(stack_host.Host):
    """One whose /dev/kvm opens and is no KVM."""
    more = ("--volume", "/dev/null:/dev/kvm")


def real_kvm(host) -> str:
    """Why this machine's /dev/kvm is no use in the test's host; "" where it is."""
    done = host.run(f"python3 -I -c {shlex.quote(IS_KVM)}")
    return "" if done.status == 0 and done.said.strip() == "12" else f"/dev/kvm does not answer to root on the test's host: {done.said.strip().splitlines()[-1:]}"


def made(kvm: bool, skip=None) -> stack_host.Host:
    """`skip(why)` is called where the real device is wanted and there is none, before anything is installed."""
    h = stack_host.Host() if kvm else WithADevice()
    try:
        if kvm and (why := real_kvm(h)):
            skip(why)
        prepared = h.install_host()
        assert prepared.status == 0, prepared.said
        h.address = h.sh("hostname -I").split()[0]
        lay_out(h)
        h.sh(f"cat >{shlex.quote(h.checkout)}/Dockerfile", user=NAME, input=AGENTS)
        h.committed("an agent's image with an ssh client, qemu-img and the plugins")
        h.sh("mkdir -p /root/images && docker build --quiet --tag claude-sandbox-test-tools - && docker run --rm -i -v /root/images:/w claude-sandbox-test-tools true", input=TOOLS, timeout=600)
        sums = h.sh("docker run --rm -i -v /root/images:/w claude-sandbox-test-tools bash", input=IMAGES, timeout=300)
        h.sums = {name: digest for digest, name in (line.split() for line in sums.splitlines())}
        h.sh("cat >/root/server.py", input=SERVER)
        h.sh(f"systemd-run --quiet --unit cs-test-images python3 -I /root/server.py {h.address} {PORT}")
        assert h.until(lambda: h.run(f"curl -sf http://{h.address}:{PORT}/asked").status == 0, 30), h.run("journalctl --no-pager -u cs-test-images").said
        h.sh("mv /usr/local/bin/runc /usr/local/bin/runc.real && cat >/usr/local/bin/runc && chmod 755 /usr/local/bin/runc", input=RUNC)
        h.installed = h.install()
        h.runs = Runs(h)
        return h
    except BaseException:
        h.close()
        raise


# --- the host's --------------------------------------------------------------------------------------------------------------

def device(host, how: str) -> str:
    """"" once /dev/kvm is so, or why it cannot be made so: in a sandbox under Sysbox nobody makes a device, but there the machine's own is one that nobody may open, on top of the test's."""
    mode = {"opens": "660", "denied": "600"}[how]
    if getattr(host, "makes", None) is None:
        host.makes = host.run("mknod /dev/cs-test c 1 3 && rm /dev/cs-test").status == 0
    if host.makes:
        host.sh(f"while umount /dev/kvm 2>/dev/null; do :; done; rm -f /dev/kvm; mknod -m {mode} /dev/kvm c 1 3 && chgrp {GROUP_ID} /dev/kvm && chmod {mode} /dev/kvm")
    elif how == "opens" and host.sh("stat -c %t:%T /dev/kvm").strip() != "1:3":
        host.sh("umount /dev/kvm && [ \"$(stat -c %t:%T /dev/kvm)\" = 1:3 ]")
    opened = host.run(f"python3 -I -c {shlex.quote(OPENS)} {device_group(host)}").status == 0
    return "" if opened == (how == "opens") else f"the test's host cannot have a /dev/kvm that {how}"


def device_group(host) -> int:
    return int(host.sh("stat -c %g /dev/kvm"))


class Rules:
    """`with Rules(host, "forwards"):` for the containers that are made meanwhile."""

    def __init__(self, host, rule: str):
        self.host, self.rule = host, rule

    def __enter__(self):
        self.host.sh("cat >/run/runc-rules.json", input=json.dumps(self.rule))

    def __exit__(self, *_):
        self.host.sh("rm -f /run/runc-rules.json")


def settings(host, **its) -> None:
    kept = json.dumps({"virtualization": {**MACHINE, **its}})
    host.sh(f"jq --argjson its {shlex.quote(kept)} '.plugins = $its' {SETTINGS}/settings.json >/tmp/settings.new && cat /tmp/settings.new >{SETTINGS}/settings.json", user=NAME)
    host.enter()


def project(host, name: str, **its) -> None:
    stack_runs.project(host, name, {"virtualization": {"kvm": True, **its}})


def small(host) -> dict:
    """The settings of a project whose image is the test's own, which boots nothing, with bounds that the test's images break."""
    return {"image": url(host, "image", "good.qcow2"), "imageSha256": host.sums["good.qcow2"], "diskGb": 2, "imageGb": 1}


def url(host, how: str, name: str, token: str = "") -> str:
    return f"http://{host.address}:{PORT}/{how}/{token or secrets.token_hex(4)}/{name}"


def released(host, where: str) -> None:
    """The rest of a slow image."""
    host.sh(f"curl -sf http://{host.address}:{PORT}/release/{where.split('/')[4]}")


def asked(host) -> list[dict]:
    return json.loads(host.sh(f"curl -sf http://{host.address}:{PORT}/asked"))


# --- a run's -------------------------------------------------------------------------------------------------------------------

LIB = "/usr/local/lib/sandbox"
STAGE = (f'umask 022; export SANDBOX_LIB={LIB} AGENT_PROMPT_FILE=/tmp/prompt PLUGIN_DIR=/opt/plugins/virtualization; . {LIB}/interfaces/plugin/container/plugins.sh; . {LIB}/interfaces/agent/container/agents.sh; '
         '[ -e /tmp/staged ] || { . /opt/plugins/virtualization/agent-init.sh >/dev/null && touch /tmp/staged; }')


def agent(host, s, command: str, input: str | None = None, timeout: int = 400) -> Done:
    """A shell command in the agent's container, whose agent stage of the plugin has run."""
    return host.run(shlex.join(["docker", "exec", *(["-i"] if input is not None else []), s.agent, "sh", "-c", f"{STAGE}\n{command}"]), input=input, timeout=timeout)


def kvm(host, s, command: str, timeout: int = 400) -> Done:
    return agent(host, s, f"kvm {command}", timeout=timeout)


class Background:
    def __init__(self, host, s, command: str):
        self.host, self.s, self.at = host, s, f"/tmp/kvm-{secrets.token_hex(4)}"
        script = f"{STAGE}\n(kvm {command}; echo $? >{self.at}.new; mv {self.at}.new {self.at}.status) >{self.at}.out 2>&1 </dev/null &\n"
        host.sh(shlex.join(["docker", "exec", "--detach", s.agent, "sh", "-c", f"{script}wait"]))

    def said(self) -> str:
        return self.host.run(f"docker exec {self.s.agent} cat {self.at}.out").said

    def status(self) -> int | None:
        done = self.host.run(f"docker exec {self.s.agent} cat {self.at}.status 2>/dev/null")
        return int(done.said) if done.status == 0 else None

    def ends(self, within: float = 60) -> int:
        assert self.host.until(lambda: self.status() is not None, within), f"kvm goes on after {within} s: {self.said()}"
        return self.status()

    def kill(self) -> None:
        """The command killed, as the shell of an agent's that ends."""
        self.host.sh(shlex.join(["docker", "exec", self.s.agent, "pkill", "-9", "-f", "bin/kvm up"]))


def background(host, s, command: str) -> Background:
    return Background(host, s, command)


def broker(host, s) -> str:
    found = [n for n in names(host) if n.startswith(f"claude-sandbox-plugin-{s.id}-virtualization-")]
    assert len(found) == 1, f"VIRT-12, SBX-38: the run has not one KVM broker in a container of its own: there are {names(host)}"
    return found[0]


def vms(host, s=None) -> list[dict]:
    listed = host.docker("ps", "--quiet", "--no-trunc").split()
    found = json.loads(host.run(f"docker inspect --type container {' '.join(listed)} 2>/dev/null").said or "[]") if listed else []
    return [c for c in found if any(d["PathOnHost"] == "/dev/kvm" for d in c["HostConfig"]["Devices"] or []) and (s is None or str(c["Config"]["Labels"].get("claude-sandbox.run", "")).startswith(s.run))]


def vm(host, s, within: float = 60) -> dict:
    assert host.until(lambda: vms(host, s), within), f"VIRT-12: no container of the run's has /dev/kvm: there are {names(host)}"
    [its] = vms(host, s)
    return its


def coming_up(host, s, name: str = "good.qcow2"):
    """`kvm up` with an image that is streamed slowly, once its first half is in the VM's container: the command, the VM's container and where the rest of the image waits."""
    where = url(host, SLOW, name)
    up = background(host, s, f"up --image {where}")
    its = vm(host, s)
    assert host.until(lambda: up.status() is not None or volume(host, s), 60) and up.status() is None, f"VIRT-21: `kvm up` ended with {up.status()}: {up.said()}"
    return up, its, where


def mounts(c: dict) -> list[dict]:
    return [m for m in c["Mounts"] if m["Type"] != "tmpfs" and not stack_host.of_itself(m["Destination"])]


def volume(host, s, least: int = 1 << 20) -> list[str]:
    """The files of `least` bytes and more in the plugin's volumes of the run (SBX-37), at their place in the stack's volume, which is there without the container too: its VM's disk and image."""
    return host.run(f"find {stack_host.kept(stack_host.DATA)}/plugins/virtualization/{s.run} -type f -size +{least - 1}c 2>/dev/null").said.split()


def addresses(c: dict) -> dict:
    return {name: n["IPAddress"] for name, n in c["NetworkSettings"]["Networks"].items()}


def shared(host, c: dict, s) -> str:
    """The network that the VM's container shares with the KVM broker's."""
    both = set(addresses(c)) & set(addresses(container(host, broker(host, s))))
    assert len(both) == 1, f"NET-03: the VM's container and the broker's share {both}"
    return both.pop()


OF_A_VM = {"coming up": {"seconds"}, "up": {"image", "cpus", "memoryGb", "diskGb", "connections", "idleSeconds"}}


def status(host, s) -> dict:
    """What `kvm status` prints on its standard output, held to VIRT-29's form."""
    done = host.run(shlex.join(["docker", "exec", s.agent, "sh", "-c", "kvm status 2>/tmp/status-error || { echo \"exit $?\"; cat /tmp/status-error; }"]))
    try:
        its = json.loads(done.said)
    except ValueError:
        raise AssertionError(f"VIRT-29: `kvm status` prints no JSON object and exits 0: {done.said}") from None
    assert isinstance(its, dict) and {"vm", "last", "host"} <= set(its), f"VIRT-29: {its}"
    if (one := its["vm"]) is not None:
        assert one.get("state") in OF_A_VM and OF_A_VM[one["state"]] <= set(one), f"VIRT-29: {its}"
        numbers = [one[k] for k in OF_A_VM[one["state"]] - {"image"}]
        assert all(isinstance(n, int | float) and not isinstance(n, bool) and n >= 0 for n in numbers), f"VIRT-29: {its}"
    if (last := its["last"]) is not None:
        assert last.get("ended") and last.get("why"), f"VIRT-29: {its}"
    assert all(type(its["host"].get(k)) is int for k in ("vms", "hostVms")), f"VIRT-29: {its}"
    return its


def state(host, s) -> str | None:
    """Of the run's VM: "up", "coming up", or None where there is none."""
    return (status(host, s)["vm"] or {}).get("state")


def why(host, s) -> str:
    """Why the run's last VM ended, as `kvm status` has it."""
    last = status(host, s)["last"]
    assert last, "VIRT-29: `kvm status` says nothing of the VM that ended"
    return last["why"] if isinstance(last["why"], str) else json.dumps(last["why"])


LINE = re.compile(r"\d{4}-\d\d-\d\dT\S+ (?:ERROR|WARNING|INFO|DEBUG) [\w-]+: ")  # LOG-10's form, which tells a log's lines from whatever else names the run


def logged(host, s) -> list[str]:
    """The lines of the run's in the KVM broker's log, each once: of its container's output, and of the plugin's entries of the run."""
    entries = host.run(f"grep -rha -e {s.run} {stack_host.kept(stack_host.STATE)}/plugin-data").said
    said = [*host.run(f"docker logs {broker(host, s)}").said.splitlines(), *entries.splitlines()]
    return [line for line in dict.fromkeys(said) if LINE.match(line) and s.run in line]
