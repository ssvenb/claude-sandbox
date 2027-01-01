import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "level2"))
import lab
from lab import COMMAND, Host, release, say, verdict

lab.log_to(Path(__file__).with_name("results") / "run.log")
DEB, SHA = "https://github.com/nestybox/sysbox/releases/download/v0.7.1/sysbox-ce_0.7.1.linux_amd64.deb", "9d6d5484f980d0a17f86c492c1262015c2afb66280bdb97215b79fde6a0261c5"
C = COMMAND.removesuffix(" up -d")
release("sysbox")
h, ok = Host("047"), []
h.level2("sysbox")
assert h.update("--wait")[1] == 0
# no Sysbox there: neither the lab's stand-in for it nor the runtime in Docker
h.sh("rm /usr/local/bin/sysbox-runc; jq 'del(.runtimes)' /etc/docker/daemon.json >/x && mv /x /etc/docker/daemon.json; systemctl restart docker")
assert h.healthy(120)
h.sh(f"curl -fsSLo /root/sysbox.deb {DEB} && echo '{SHA}  /root/sysbox.deb' | sha256sum -c --quiet")

say("=== 1. the package beside the stack's running containers")
status, said = h.run("DEBIAN_FRONTEND=noninteractive dpkg -i /root/sysbox.deb")
say(f"    exit {status}: {' '.join(said.split())[-260:]}")
ok.append(verdict(status != 0, "it refuses, so the containers have to go for it"))
h.run("dpkg --purge --force-all sysbox-ce; dpkg --configure -a")
h.sh("systemctl reset-failed docker; systemctl start docker")
h.healthy(120)

say("\n=== 2. a snapshot, the containers removed, the package, and back from the snapshot, the registry out of reach")
h.sh(f"umask 077; {C} config >/etc/claude-sandbox/snapshot.yml")
say(f"    $ {C} config >snapshot.yml: {h.sh('wc -l </etc/claude-sandbox/snapshot.yml').strip()} lines\n    $ {C} rm --stop --force")
h.sh(f"{C} rm --stop --force")
status, said = h.run("DEBIAN_FRONTEND=noninteractive dpkg -i /root/sysbox.deb || apt-get install -y -f")
say(f"    dpkg -i: exit {status}; Docker's runtimes: {h.sh('docker info --format {{json\\ .Runtimes}} | jq -c keys').strip()}")
ok.append(verdict(status == 0 and "sysbox-runc" in h.sh("docker info"), "Sysbox 0.7.1 installs"))
h.sh("cp /etc/hosts /h; echo 127.0.0.9 registry.lab >>/etc/hosts")
t = time.monotonic()
status, said = h.run("COMPOSE_PROFILES=$(sed -n s/^COMPOSE_PROFILES=//p /etc/claude-sandbox/.env) docker compose -p claude-sandbox -f /etc/claude-sandbox/snapshot.yml up -d --wait </dev/null")
ok.append(verdict(status == 0 and len(h.ids()) == 12, f"up from the snapshot: exit {status}, {time.monotonic() - t:.0f} s, {sum('healthy' in v for v in h.states().values())} healthy"))
h.sh("cat /h >/etc/hosts")
before = h.ids()
_, status, said = h.update()
ok.append(verdict(status == 0 and h.ids() == before, "the usual command afterwards makes none anew"))

say("\n=== 3. the simpler way: no snapshot, the usual command brings them back (and the newest release with it; it needs the registry)")
h.sh(f"{C} rm --stop --force; systemctl reset-failed docker; systemctl restart docker")
t, status, said = h.update("--wait")
say(f"    exit {status}, {t:.0f} s, {sum('healthy' in v for v in h.states().values())} healthy")
say("\n=== 4. cut short in between (removed, then a boot): do they come back by themselves?")
h.sh(f"{C} rm --stop --force")
h.reboot()
h.booted()
time.sleep(10)
say(f"    after a boot there are {len(h.ids())} containers of the stack; then the usual command: exit {h.update('--wait')[1]}, {len(h.ids())}")
ok.append(verdict(h.units("with Sysbox installed"), "no unit of ours beside the broker's (Sysbox's own three are its package's)"))
say(f"\nVERDICT {'confirmed' if all(ok) else 'NOT confirmed'}")
h.close()
