"""ASM-97: an installation from a clone, by the decided form of the product: the images are built on the machine."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "level2"))
import lab
from lab import enter
from versions import HOME, OF, Held, Terminal, VHost, edit, last_lines, run, runs, say, step, tree
import subprocess

OWNER, held = "t069", Held()
lab.log_to(Path(__file__).with_name("results") / "run.log")
at, h = tree(OWNER), VHost("069", OWNER)


def pushed():
    """The lab's repository, in its newest state, on the host as the origin of nina's clone"""
    run("git", "-C", at, "bundle", "create", "/tmp/t069.bundle", "main")
    subprocess.run(["docker", "cp", "-q", "/tmp/t069.bundle", f"{h.name}:/home/origin.bundle"], check=True)
    h.sh("chmod 644 /home/origin.bundle")


# the agent's image that a run builds is the lab's small one here too: it lies in the repository
from release import AGENT  # noqa: E402
(at / "Dockerfile").write_text(AGENT)
edit(at, {})
pushed()
h.sh("cd && git clone -q -b main /home/origin.bundle claude-sandbox-clone", user="nina")
s, status, said = h.root("clone")
say(f"=== a clone, install-host.sh: exit {status}, {s:.0f} s; containers: {len(h.ids())}\n" + h.sh("grep -n 'image: \\|pull_policy' /etc/claude-sandbox/stack.yml"))
names = h.sh("sed -n 's/^ *image: \"\\?\\([^\"]*\\)\"\\?$/\\1/p' /etc/claude-sandbox/stack.yml | grep -v @ | sort -u").split()
held("the file", status == 0 and names == ["claude-sandbox-drivers", "claude-sandbox-runs", "claude-sandbox-services", "claude-sandbox-web-server"], f"it names {names}, never to be pulled")
held("units", h.units("a clone's install-host.sh"), "no unit of ours but the broker's two")
h.sh("nohup docker events --filter type=image --format '{{.Action}} {{.Actor.ID}}' >/root/images.log 2>/dev/null & sleep 0.3")
s, status, said = h.user("clone")
say(f"    install.sh: exit {status}, {s:.0f} s\n" + "\n".join("      " + x for x in said.splitlines() if "Building" in x or "(built)" in x or "ready" in x or "❌" in x))
held("install.sh", status == 0 and len(h.ids()) == 12 and h.healthy() is not None, "it builds the four images and brings the stack up healthy" + ("" if status == 0 else "\n" + last_lines(said, 15)))
if status:
    held.end(h)
enter(h)
t = Terminal(h, "clone")
assert t.until("tick 3", 120), t.read()[-2000:]


def updated():
    pushed()
    status, said = h.run("cd ~/claude-sandbox-clone && git pull -q --ff-only", user="nina")
    assert not status, said
    return h.user("clone")


def names_no_label(self):
    return {s: c["Image"][7:19] for s, c in sorted(self.containers().items())}


VHost.images = names_no_label  # built here, they have no label of the lab's
edit(at, {"drivers/orchestrator/main.py": [('if __name__ == "__main__":\n', '# another drivers\' image\nif __name__ == "__main__":\n')]})
step(h, held, "git pull and install.sh", "git pull (the drivers' image has other code) and ./install.sh", updated, OF["drivers"], t, 1)
step(h, held, "git pull and install.sh", "./install.sh again", lambda: h.user("clone"), (), t, 2)
step(h, held, "the plain command", "docker compose up -d", h.command, (), t, 3)
step(h, held, "install-host.sh again", "sudo ./install-host.sh", lambda: h.root("clone"), (), t, 4)
h.sh("iptables -I OUTPUT ! -o lo -j REJECT; iptables -I OUTPUT -d 172.16.0.0/12 -o docker0 -j ACCEPT; ! timeout 3 bash -c '</dev/tcp/registry.lab/443' 2>/dev/null")
s, status, said = h.command()
held("the plain command", status == 0 and h.healthy() is not None, f"with no way out of the machine at all: exit {status}, {s:.1f} s" + ("" if status == 0 else last_lines(said)))
h.sh("docker rm -f claude-sandbox-poll-1 >/dev/null")
s, status, said = h.command()
held("the plain command", status == 0 and h.healthy() is not None and len(h.ids()) == 12, f"and with a container missing, still none: exit {status}, it is back" + ("" if status == 0 else last_lines(said)))
h.sh("iptables -D OUTPUT ! -o lo -j REJECT")
h.sh("docker pull -q alpine:3.22")  # the control: that such a list shows a pull
time.sleep(1)
pulls = h.sh("grep '^pull' /root/images.log | sort | uniq -c || true").strip()
held("no registry asked", "claude-sandbox-" not in pulls and "alpine" in pulls, "images that Docker pulled since install.sh began, a last one of alpine by the lab as the control: " + (pulls or "none"))
held.end(h)
