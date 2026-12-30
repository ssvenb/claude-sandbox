import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "level2"))
import lab
from lab import Host, Session, enter, release, say, verdict

lab.log_to(Path(__file__).with_name("results") / "run.log")
release("main")
BOOTS = 5


def answers(h):
    """That the sandbox service reaches the broker by the socket there is now, and that the services answer a driver."""
    sock = h.run("docker exec claude-sandbox-sandbox-1 python3 -c \"import socket; s=socket.socket(socket.AF_UNIX); s.connect('/run/claude-sandbox/broker.sock'); print('connected')\"")[1].strip()
    return sock


def level2():
    h = Host("042")
    h.level2()
    t, status, said = h.update("--wait")
    assert status == 0, said
    enter(h)
    time.sleep(11)  # Docker takes a restart policy up once a container ran 10 s
    return h


def staged():
    """The alternative: one container of the same restart policy whose mount lies under /run, as today's."""
    h = Host("042-staged")
    h.sh("mkdir -p /run/staged && echo k >/run/staged/key && docker run -d --name staged --restart unless-stopped --mount type=bind,src=/run/staged/key,dst=/k,ro busybox sleep 1000 >/dev/null; sleep 11")
    h.reboot()
    h.booted()
    time.sleep(10)
    return h, h.sh("docker ps -a --format '{{.Names}}: {{.Status}}'; docker inspect -f '{{.State.Error}}' staged")


with ThreadPoolExecutor(2) as pool:
    a, b = pool.submit(level2), pool.submit(staged)
    h, (s, alternative) = a.result(), b.result()
ok = []
say(f"=== 1. {BOOTS} boots, each a clean shutdown by systemd and a new PID 1 with an empty /run; the third as by a power cut (killed)")
for n in range(1, BOOTS + 1):
    before = h.ids()
    if n == 3:
        lab.subprocess.run(["docker", "kill", h.name], check=True, capture_output=True)
        lab.subprocess.run(["docker", "start", h.name], check=True, capture_output=True)
        h.t0 = time.monotonic()
    else:
        h.reboot()
    h.booted()
    done = h.healthy(120, before)
    after = h.ids()
    took = round(time.monotonic() - h.t0, 1)
    who = h.sh("loginctl list-sessions --no-legend; loginctl list-users --no-legend; ls /var/lib/systemd/linger 2>/dev/null; true").strip()
    same = {k: v[0] for k, v in before.items()} == {k: v[0] for k, v in after.items()}
    order = h.sh("systemctl show -p ActiveEnterTimestampMonotonic claude-sandbox-broker.socket docker.service | grep -o '[0-9]*'").split()
    say(f"    boot {n}: all healthy {took} s after it; the same containers: {same}; logged in or lingering: {who or 'nobody'}; the broker's socket was up {(int(order[1]) - int(order[0])) / 1e6:.2f} s before Docker; from the sandbox's container: {answers(h)}")
    ok.append(done is not None and took <= 120 and same and not who and answers(h) == "connected")
    time.sleep(8)
verdict(all(ok), "every container is back after each boot, with no command")
ok = [all(ok)]
r = Session(h).up()
ok.append(verdict("answer 1" in r.talk("after the boot", until="answer 1"), "a run started after the last boot answers"))

say("\n=== 2. systemctl restart docker, with that run open")
own, before = r.containers(), h.ids()
time.sleep(5)
h.sh("systemctl restart docker")
t = time.monotonic()
done = h.healthy(120, before)
say(f"    all healthy after {done} s; the same containers: {all(before[k][0] == v[0] for k, v in h.ids().items())}; {answers(h)}")
ok.append(verdict(done is not None, "every container is back after Docker's restart"))
say("    the open run (as today, Docker's restart ends what it runs without live-restore):", h.run(f"docker ps -a --filter name={r.run} --format '{{{{.Names}}}} {{{{.Status}}}}'")[1].strip() or "its agent's container is gone")
r2 = Session(h).up()
ok.append(verdict("answer 1" in r2.talk("x", until="answer 1"), "a new run answers"))
ok.append(verdict(h.units("after the boots and Docker's restart"), "only the broker's two units"))

say("\n=== 3. the alternative: a container with a mount staged under /run, after a boot")
say("    " + alternative.strip().replace("\n", "\n    "))
ok.append(verdict("Exited" in alternative, "it stays down: what is staged in /run needs somebody to stage it again, today claude-sandbox-stack.service"))
say(f"\nVERDICT {'confirmed' if all(ok) else 'NOT confirmed'}")
h.close(), s.close()
