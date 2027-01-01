import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "level2"))
import lab
from lab import Host, release, say, verdict

lab.log_to(Path(__file__).with_name("results") / "run.log")
release("main")
VPN = "10.99.99.9"
UP, WEB = f"ip addr add {VPN}/32 dev lo", "claude-sandbox-web-server-1"
h, ok = Host("046"), []
h.level2(web={"address": VPN, "port": 8787})


def web():
    return h.sh(f"docker inspect -f '{{{{.State.Status}}}} {{{{.State.Error}}}}' {WEB}").strip()


def others():
    return {k: v for k, v in h.ids().items() if k != "web-server"}


def comes(what):
    """The address comes: until the web server runs, and what else was touched."""
    before, t = others(), time.monotonic()
    h.sh(UP)
    while time.monotonic() - t < 70 and not web().startswith("running"):
        time.sleep(0.5)
    took, after = time.monotonic() - t, others()
    say(f"    the address is there: the web server is `{web()[:20]}` after {took:.0f} s, answers {h.run(f'sleep 1; curl -s -o /dev/null -w %{{http_code}} http://{VPN}:8787/')[1]}; other containers with another ID or start: {[k for k in before if before[k] != after[k]] or 'none'}")
    ok.append(verdict(web().startswith("running") and took <= 60 and before == after, what))


h.sh(UP)
assert h.update("--wait")[1] == 0
time.sleep(11)

say("\n=== 1. a boot at which the address is not there")
h.reboot()
h.booted()
time.sleep(25)
say(f"    25 s after Docker is up: {web()[:330]}\n    the others: {others() and {k: v for k, v in h.states().items() if k != 'web-server'}}")
ok.append(verdict(web().startswith("exited"), "Docker by itself leaves it down"))
def web_driver():
    return h.sh("docker inspect -f '{{.RestartCount}} restarts, started {{.State.StartedAt}}' claude-sandbox-web-1").strip()


say(f"    the container `web`, whose server is away: {web_driver()}; 15 s later: {time.sleep(15) or web_driver()}\n    it says: " + h.sh("journalctl -t claude-sandbox-web -o cat --no-pager | tail -2").strip()[-400:])
comes("after a boot the broker's loop starts it")
time.sleep(11)

say("\n=== 2. somebody stops it by hand: the loop leaves it alone")
h.sh(f"docker stop {WEB}")
time.sleep(25)
ok.append(verdict(web().startswith("exited"), f"after 25 s it is `{web()}`"))
ok.append(verdict(h.units("with a late address"), "no unit or timer for it"))
say("    the broker's log:\n" + h.sh("journalctl -u claude-sandbox-broker --no-pager -o cat | grep -i address | cut -c1-200"))
say("\n=== 3. beside the assumption: an update while the address is away")
h.sh(f"docker start {WEB} >/dev/null; ip addr del {VPN}/32 dev lo")
release("late", "services", "web-server")
h.sh("sed -i 's/stack:main\"/stack:late\"/' /etc/claude-sandbox/compose.yml")
t, status, said = h.update()
say(f"    exit {status}: {said.strip().splitlines()[-1][:260]}\n    {h.states()}")
down = [k for k, v in h.states().items() if not v.startswith("running")]
say(f"    down after it: {down}")
time.sleep(45)
say(f"    45 s later, still down: {[k for k, v in h.states().items() if not v.startswith('running')]}")
h.sh(UP)
time.sleep(45)
say(f"    45 s after the address came: {[k for k, v in h.states().items() if not v.startswith('running')] or 'none is'} down")

say("\n=== 4. the simpler alternative: net.ipv4.ip_nonlocal_bind=1, one line in /etc/sysctl.d, and no loop at all (the broker stopped)")
h.sh(f"ip addr del {VPN}/32 dev lo; echo net.ipv4.ip_nonlocal_bind=1 >/etc/sysctl.d/60-lab.conf; sysctl -q --system 2>/dev/null; true")
release("late", "services", "web-server", "drivers")
t, status, said = h.update()
say(f"    an update while the address is away: exit {status}; healthy {h.healthy(120)} s later; {web()}")
simple = [status == 0 and web().startswith("running")]
time.sleep(11)
h.reboot()
h.booted()
healthy = h.healthy(120)
h.sh("systemctl stop claude-sandbox-broker.socket claude-sandbox-broker.service")  # so that no loop of its takes part
say(f"    a boot without the address: sysctl {h.sh('cat /proc/sys/net/ipv4/ip_nonlocal_bind').strip()}, all healthy {healthy} s after Docker's start, the web server {web()}")
h.sh(UP)
code = h.run(f"sleep 1; curl -s -m 5 -o /dev/null -w %{{http_code}} http://{VPN}:8787/")[1]
simple.append(healthy is not None and code == "200")
say(f"    the address comes, 1 s later the web UI answers there: {code}")
say(f"    {'WORKS' if all(simple) else 'DOES NOT WORK'}")
say(f"\nVERDICT {'confirmed' if all(ok) else 'NOT confirmed'}")
h.close()
