import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "level2"))
import lab
from lab import say, verdict
from tags import ALL, TagHost, last_lines, move, move_all

lab.log_to(Path(__file__).with_name("results") / "run.log")
VPN, WEB = "10.99.99.9", "web-server"
COMES, GOES = f"ip addr add {VPN}/32 dev lo", f"ip addr del {VPN}/32 dev lo"
ok = {}
move_all("t051")
h = TagHost("051", "t051", web={"address": VPN, "port": 8787})
say(h.sh("grep -n -A2 '^  web-server:' /etc/claude-sandbox/stack.yml"))


def others():
    return {k: v for k, v in h.ids().items() if k != WEB}


def rest_healthy(within=90):
    """Seconds until all but the web server run and are healthy; None where they do not."""
    t = time.monotonic()
    while time.monotonic() - t < within:
        its = h.states()
        if len(its) == 12 and all(v == "running healthy" for k, v in its.items() if k != WEB):
            return round(time.monotonic() - t, 1)
        time.sleep(0.5)
    say("    NOT healthy:", h.states())


def without(part, what):
    """The command while the address is away."""
    t, status, said = h.command()
    done = rest_healthy()
    its = h.states()
    say(f"\n=== {what}, the address away: exit {status} after {t:.0f} s; it ends with\n{last_lines(said, 1)}\n    the other 11 healthy {done} s later; the web server: {its.get(WEB)}")
    ok[part] = ok.get(part, True) & verdict(status != 0 and done is not None and not its[WEB].startswith("running"), "the web server's container alone is down")
    ok["units"] = ok.get("units", True) & h.units(what)


def with_it(part, what):
    """The address comes; then the command."""
    h.sh(COMES)
    time.sleep(3)
    before, was = others(), h.states()[WEB]
    t, status, said = h.command()
    done = h.healthy()
    code = h.run(f"curl -s -m 5 -o /dev/null -w %{{http_code}} http://{VPN}:8787/")[1]
    say(f"\n=== {what}: the address is there (web server: {was}), the command again: exit {status} after {t:.0f} s, all 12 healthy {done} s later, the web UI answers {code}")
    ok[part] = ok.get(part, True) & verdict(status == 0 and done is not None and code == "200" and before == others(), "it brings up the web server's container and touches no other")
    ok["units"] &= h.units(what)


without("first start", "1. a first start")
with_it("first start", "1. a first start")

for n in (1, 2, 3):  # an order that only happens to hold would show
    h.sh(GOES)
    for image in ("services", WEB):
        move("t051", image, f"release {n}")
    without("update", f"2.{n} an update of `services` and `web-server`")
    if n == 1:
        before = h.ids()
        t, status, said = h.command()
        same = {k: v[0] for k, v in before.items()} == {k: v[0] for k, v in h.ids().items()} and {k: v for k, v in before.items() if k != WEB} == others()
        ok["update"] &= verdict(status != 0 and same, f"the command once more, the address still away: exit {status}, no container is touched")
    with_it("update", f"2.{n} an update")

h.sh(GOES)
move("t051", "drivers", "release 4")
was = h.ids()[WEB]
t, status, said = h.command()
say(f"\n=== 3. the address goes while the web server runs, and an update that does not change its image: exit {status}, all healthy {h.healthy()} s later")
ok["update"] &= verdict(status == 0 and h.ids()[WEB] == was, "the web server's container goes on, neither made anew nor restarted, though it depends on what was")

h.reboot()
h.booted()
done = rest_healthy()
time.sleep(5)
say(f"\n=== 4. a boot, the address late: the other 11 healthy after {done} s; the web server: {h.states()[WEB]}, {h.containers()[WEB]['State']['Error'][-120:]}")
ok["boot"] = verdict(done is not None and not h.states()[WEB].startswith("running"), "the web server's container alone is down")
ok["units"] &= h.units("4. a boot, the address late")
before = others()
t, status, said = h.command()
ok["boot"] &= verdict(status != 0 and before == others(), f"the command while it is still away: exit {status}, no other container is touched")
h.sh(COMES)
time.sleep(25)
say(f"    25 s after the address came, without a command: {h.states()[WEB]}")
h.sh(GOES)
with_it("boot", "4. after the boot")

say("\n=== 5. the port taken by another program: the same place, another error")
move("t051", "services", "release 5")
move("t051", WEB, "release 5")
h.sh("docker rm -f claude-sandbox-web-server-1; nohup setsid python3 -m http.server 8787 --bind " + VPN + " >/dev/null 2>&1 & sleep 1")
t, status, said = h.command()
say(f"    exit {status}\n{last_lines(said, 1)}\n    the other 11 healthy {rest_healthy()} s later; the web server: {h.states().get(WEB)}")
h.sh("pkill -f 'http.server 878[7]'")

say("\n=== 6. a driver left out by --skip: may the dependency list name its container all the same (`required: false`)?")
h.sh(f"printf 'services: {{orchestrator: !reset null}}\\n' >/etc/claude-sandbox/left-out.yml; printf 'name: claude-sandbox\\ninclude:\\n  - path: [./stack.yml, ./host.yml, ./left-out.yml]\\n' >/etc/claude-sandbox/compose.yml")
status, said = h.run("docker compose -f /etc/claude-sandbox/compose.yml config -q")
say(f"    left out as today, `!reset null` (with_options): exit {status}\n{last_lines(said, 1)}")
h.host_part(web={"address": VPN, "port": 8787}, without=["orchestrator"])
h.sh("printf 'name: claude-sandbox\\ninclude:\\n  - path: [./stack.yml, ./host.yml]\\n' >/etc/claude-sandbox/compose.yml; docker rm -f claude-sandbox-orchestrator-1 claude-sandbox-web-server-1")
t, status, said = h.command()
its = h.states()
say(f"    left out by a profile that is not asked for: exit {status}, healthy {h.healthy()} s later; containers: {sorted(its)}")
ok["skip by a profile"] = verdict(status == 0 and its[WEB].startswith("running") and "orchestrator" not in its, "the web server starts, and the container that was left out does not")
say(f"\nVERDICTS " + ", ".join(f"{k}: {'confirmed' if v else 'NOT confirmed'}" for k, v in ok.items()))
h.close()
