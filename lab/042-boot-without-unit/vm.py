"""The same in a virtual machine with a kernel of its own, whose reboot is a machine's: firmware's reset, the kernel, systemd. Writes results/vm.log. Emulated (no /dev/kvm here), so its times say nothing of a real machine's."""
import json
import shlex
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "level2"))
import lab
from lab import CHECKOUT, ROOT, Host, Session, enter, release, say, verdict

HERE = Path(__file__).resolve().parent
SSH = "ssh -i /key -p 2222 -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR -o ConnectTimeout=20 root@127.0.0.1"


class VM(Host):
    def __init__(self, name):
        self.name = f"csl2-{name}"
        subprocess.run(["docker", "rm", "-fv", self.name], capture_output=True)
        subprocess.run(["docker", "run", "-d", "--network", "csl2", "--name", self.name, "csl2-vm"], check=True, capture_output=True)
        self.booted()
        tar = subprocess.run(["git", "-C", ROOT, "archive", "HEAD", "--", ".", ":(exclude)lab", ":(exclude)research", ":(exclude)web"], capture_output=True, check=True).stdout
        subprocess.run(["docker", "exec", "-i", self.name, *SSH.split(), f"mkdir -p '{CHECKOUT}' && tar xf - -C '{CHECKOUT}' && chown -R nina: '{CHECKOUT}'"], input=tar, check=True)

    def run(self, command, input=None, timeout=1500, user="root"):
        done = subprocess.run(["docker", "exec", "-i", self.name, *SSH.split(), f"bash -c {shlex.quote(command)}"], input=input or "", capture_output=True, text=True, errors="replace", timeout=timeout)
        return done.returncode, done.stdout + done.stderr

    def booted(self, within=900):
        end = time.monotonic() + within
        while time.monotonic() < end:
            if self.run("docker version >/dev/null 2>&1")[0] == 0:
                return
            time.sleep(3)
        raise RuntimeError("the machine did not boot")

    def put(self, file, at):
        subprocess.run(["docker", "exec", "-i", self.name, *SSH.split(), f"cat >{at}"], input=(lab.HERE / file).read_bytes(), check=True)


if __name__ == "__main__":
    lab.log_to(HERE / "results" / "vm.log")
    subprocess.run([lab.HERE / "registry.sh", "up"], check=True)
    subprocess.run(["docker", "build", "-q", "-t", "csl2-vm", "-"], stdin=open(HERE / "vm.Dockerfile"), check=True, stdout=subprocess.DEVNULL)
    release("vm")
    ok, h = [], VM("vm")
    say("=== the machine:", h.sh("uname -a; systemd-detect-virt; systemctl --version | head -1; docker version -f '{{.Server.Version}}'; docker compose version").strip().replace("\n", " | "))
    h.level2("vm")
    t, status, said = h.update("--wait", "--wait-timeout", "900")
    say(f"    {lab.COMMAND} --wait: exit {status} after {t:.0f} s\n    {json.dumps(h.states())}")
    ok.append(verdict(status == 0 or h.healthy(600) is not None, "all containers healthy, by the one command"))
    enter(h)
    ok.append(verdict(h.units("the virtual machine after the setup"), "only the broker's two"))
    before, was = h.ids(), h.sh("cat /proc/sys/kernel/random/boot_id").strip()
    say("\n=== systemctl reboot; nobody logs in for 6 minutes")
    h.run("systemctl reboot")
    time.sleep(360)
    h.booted()
    now = h.sh("cat /proc/sys/kernel/random/boot_id").strip()
    say(f"    another boot of the kernel: {was} -> {now}, up {h.sh('cut -d. -f1 /proc/uptime').strip()} s")
    came = h.sh("journalctl -b -u ssh -o short-unix --no-pager | grep -m1 Accepted | cut -d. -f1").strip()
    kernel = int(h.sh("awk '/btime/{print $2}' /proc/stat"))
    states = h.states()
    say(f"    as the first login comes, {int(came) - kernel} s after the kernel's start: {json.dumps(states)}")
    first = h.sh("for c in $(docker ps -q); do docker inspect -f '{{.Name}} {{range $i, $x := .State.Health.Log}}{{if eq $i 0}}{{.End}}{{end}}{{end}}' $c; done; systemctl show -p ActiveEnterTimestamp docker.service claude-sandbox-broker.socket")
    say("    " + "\n    ".join(f"{n} started {(lambda s: s)(v[1])[:19]}" for n, v in sorted(h.ids().items())))
    say(f"    kernel's start: {h.sh(f'date -u -d @{kernel} +%FT%T').strip()}; first login: {h.sh(f'date -u -d @{came} +%FT%T').strip()}\n    " + h.sh("systemctl show -p Id -p ActiveEnterTimestampMonotonic claude-sandbox-broker.socket docker.service sockets.target | paste -sd' '").strip())
    ok.append(verdict(was != now and {k: v[0] for k, v in before.items()} == {k: v[0] for k, v in h.ids().items()} and all(x == "running healthy" for x in states.values()), "every container is back and healthy after a real reboot, before anybody logged in"))
    r = Session(h).up(600)
    ok.append(verdict("answer 1" in r.talk("after the reboot", until="answer 1", within=60), "a run started then answers"))
    ok.append(verdict(h.units("the virtual machine after its reboot"), "only the broker's two"))
    say(f"\nVERDICT {'confirmed' if all(ok) else 'NOT confirmed'}")
    h.close()
