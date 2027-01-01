import json
import random
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "level2"))
import lab
from lab import Host, Session, enter, release, say, verdict

if not sys.argv[1:]:
    lab.log_to(Path(__file__).with_name("results") / "run.log")
release("main")
MEMBERS = ["agent", "credentials", "plugin-data", "credproxy", "delegation", "poll", "sandbox"]  # those that a run's networks have
HOSTS, EACH = 3, 17


def tries(n):
    rnd, h, said = random.Random(n), Host(f"048-{n}"), []
    h.level2()
    assert h.update("--wait")[1] == 0
    enter(h)
    for i in range(EACH):
        x, offset = MEMBERS[(i + n) % 7], round(rnd.uniform(-2.5, 1.5), 2)
        r = Session(h).up()
        c = f"claude-sandbox-{x}-1"
        ends = threading.Thread(target=lambda: (time.sleep(max(0, offset)), h.run(f"docker stop -t 1 {r.agent}")))
        ends.start()
        time.sleep(max(0, -offset))
        h.run(f"docker stop -t 1 {c}")
        ends.join()
        gone = lambda: not h.run(f"docker network ls -q --filter label=claude-sandbox.session={r.id}")[1].strip()  # noqa: B023,E731
        end = time.monotonic() + (3 if x == "sandbox" else 12)  # without the sandbox service nobody clears a run away
        while time.monotonic() < end and not gone():
            time.sleep(0.4)
        was_gone = gone()
        kept = [k for k in json.loads(h.sh("docker inspect -f '{{json .NetworkSettings.Networks}}' " + c)) if k.startswith("cs-")]
        _, status, out = h.update()
        runs = h.run("docker inspect -f '{{.State.Running}}' " + c)[1].strip() == "true"
        ok = status == 0 and runs
        said.append((ok, f"{'ok  ' if ok else 'FAIL'} host {n} try {i + 1:2}: {x:11} stopped, the run's end {offset:+.2f} s from it; its networks were {'gone' if was_gone else 'still there'}, the stopped container still names {len(kept)}; up: exit {status}{'' if ok else ' ' + out.strip().splitlines()[-1][-200:]}"))
        print(said[-1][1], flush=True)
        if not ok:
            h.run(f"{lab.COMMAND} --force-recreate {x} </dev/null")
        h.healthy(60)
    h.close()
    return said


def long(x):
    """With x down until the run's networks are gone, 150 s at most: those of the tries above in which they were still there."""
    h = Host(f"048-long-{x}")
    h.level2()
    assert h.update("--wait")[1] == 0
    enter(h)
    r = Session(h).up()
    h.sh(f"docker stop -t 1 claude-sandbox-{x}-1")
    h.run(f"docker stop -t 1 {r.agent}")
    t = time.monotonic()
    left = "?"
    while left and time.monotonic() - t < 150:
        time.sleep(1)
        left = h.run(f"docker network ls -q --filter label=claude-sandbox.session={r.id}")[1].split()
    took = time.monotonic() - t
    names = [k for k in json.loads(h.sh(f"docker inspect -f '{{{{json .NetworkSettings.Networks}}}}' claude-sandbox-{x}-1")) if k.startswith("cs-")]
    _, status, out = h.update()
    ok = status == 0 and h.healthy(60) is not None
    line = f"{'ok  ' if ok else 'FAIL'} {x} down until the networks {'went, ' + str(round(took)) + ' s' if not left else 'had not gone within 150 s'}; it names {len(names)} of them; up: exit {status}{'' if ok else ' ' + out.strip().splitlines()[-1][-200:]}"
    h.close()
    return ok, line


if sys.argv[1:] == ["long"]:
    lab.log_to(Path(__file__).with_name("results") / "long.log")
    with ThreadPoolExecutor(4) as pool:
        every = list(pool.map(long, ["agent", "plugin-data", "credproxy", "credentials"]))
    for _, line in every:
        say(line)
    sys.exit(not all(x[0] for x in every))
with ThreadPoolExecutor(HOSTS) as pool:
    every = [x for its in pool.map(tries, range(HOSTS)) for x in its]
for _, line in every:
    say(line)
bad = [x for x in every if not x[0]]
say(f"\n{len(every)} tries, {len(bad)} failed")
say(f"VERDICT {'confirmed' if not bad else 'refuted'}")
