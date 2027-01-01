"""The migration in its new order, from today's installation: run.py [once|cuts|open|control], a machine each."""
import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "level2"))
import lab
from versions import ALL, SHORT, Held, Terminal, VHost, archive, changed, edit, enter, last_lines, release, run, runs, say, step, tree

which = sys.argv[1] if len(sys.argv) > 1 else ""
if not which:
    sys.exit(max(p.wait() for p in [subprocess.Popen([sys.executable, "-B", __file__, w], stdout=subprocess.DEVNULL) for w in ("once", "cuts", "open", "control")]))
OWNER, held = f"t068{which}", Held()
lab.log_to(Path(__file__).with_name("results") / f"{which}.log")
STATE = "/var/lib/docker/volumes/claude-sandbox-1234/_data/state"


def today():
    """Today's installation, by the two installers of 3fe72bbc from an archive: the one line changed that says which registry. Its services' image has the lab's small agent in it."""
    with ThreadPoolExecutor(3) as pool:
        digests, h = pool.submit(release, OWNER, "0.0.1", {i: "today" for i in SHORT}), pool.submit(VHost, f"068-{which}", OWNER)
        at = tree(OWNER, decided=False, name="today", edits={"src/broker/compose.yml": [("x-claude-sandbox-registry: ghcr.io/ssvenb", f"x-claude-sandbox-registry: registry.lab/{OWNER}")]})
        file = at.parent / f"{OWNER}-today.tar.gz"
        run(sys.executable, "-I", at / ".github/archive.py", "make", file, json.dumps({f"claude-sandbox-{i}": d for i, d in digests.result().items()}))
        h = h.result()
    h.unpack(file, "claude-sandbox-today")
    for what in (h.root, h.user):
        s, status, said = what("today")
        assert status == 0, said[-3000:]
    h.sh("d=/home/nina/.local/share/systemd/timers; sudo -u nina mkdir -p $d; sudo -u nina touch $d/stamp-claude-sandbox-sweep-runs.timer")  # what migrate-to-stack.py leaves (lab/043)
    say(f"=== today's installation: healthy {h.healthy()} s later, images {set(h.images().values())}, claude-sandbox-stack.service {h.sh('systemctl is-enabled claude-sandbox-stack.service').strip()} and {h.run('systemctl is-active claude-sandbox-stack.service')[1].strip()}")
    if which != "control":  # the unit is active from the first boot on
        h.reboot()
        h.booted()
        say(f"    after a boot: healthy {h.healthy()} s later, the unit {h.run('systemctl is-active claude-sandbox-stack.service')[1].strip()}")
    h.units("today's installation")
    new = tree(OWNER)
    release(OWNER, "0.1.0", {i: "0.1.0" for i in SHORT})
    h.unpack(archive(new, "0.1.0"))
    subprocess.run(["docker", "cp", "-q", Path(__file__).with_name("migrate.sh"), f"{h.name}:/root/migrate.sh"], check=True)
    enter(h)
    h.sh(f"echo kept >{STATE}/agent/homes/of-before; chown nina: {STATE}/agent/homes/of-before")
    return h, new


def migrate(h, cut=""):
    return h.timed(f"cd / && bash /root/migrate.sh nina /home/nina/claude-sandbox-0.1.0 {cut}")


def migrated(h, part):
    its = h.images()
    held(part, h.healthy() is not None and set(h.ids()) == ALL and set(its.values()) == {"0.1.0"}, f"all 12 healthy, of the images {set(its.values())}")
    held(part, h.sh(f"cat {STATE}/homes/of-before").strip() == "kept" and h.sh(f"ls -A {STATE}/agent/homes").strip() == "", "what the home copies held is in state/homes, state/agent/homes is an empty place to mount at")
    held(part, h.run("test -e /run/claude-sandbox-stack")[0] == 1, "/run/claude-sandbox-stack is gone")
    held("units", h.units(part), "no unit of ours but the broker's two")


def once():
    """In one go, a run open"""
    h, _ = today()
    t = Terminal(h, "today")
    assert t.until("tick 3"), t.read()[-2000:]
    own = runs(h)
    agent = next(n for n in own if n.startswith("sandbox-"))
    home = [m["Source"] for m in json.loads(h.sh(f"docker inspect {agent}"))[0]["Mounts"] if "homes" in m["Source"] or "home" in m["Destination"]]
    say(f"    the open run's containers: {sorted(own)}; mounted in the agent's: {[(m['Source'], m['Destination']) for m in json.loads(h.sh(f'docker inspect {agent}'))[0]['Mounts']]}")
    said = step(h, held, "in one go", "migrate.sh in one go", lambda: migrate(h), ALL, t, 1)
    say("\n".join("    " + x for x in said.splitlines() if x[2:3] == ":" or "⚠" in x or "❌" in x))
    migrated(h, "in one go")
    s = h.sh(f"cd {STATE}/homes; ls -la; docker exec {agent} sh -c 'cat /proc/mounts' | grep -i -e volumes -e homes -e claude || true")
    say("    the home copies, and what the run's agent has mounted by now:\n" + "\n".join("      " + x[:260] for x in s.splitlines()))
    for d in [m["Destination"] for m in json.loads(h.sh(f"docker inspect {agent}"))[0]["Mounts"] if m["RW"]]:
        status, _ = h.run(f"docker exec {agent} sh -c 'echo after >{d}/of-the-run'")
        if status == 0:
            say(f"      written by the run after the migration at {d}/of-the-run, found in the volume at: {h.sh(f'cd {STATE}/..; find . -name of-the-run').split()}")
    step(h, held, "after it", "migrate.sh once more, all being done", lambda: migrate(h), (), t, 2)
    release(OWNER, "0.1.1", {"runs": "0.1.1"})
    step(h, held, "after it", "0.1.1 by the command", h.command, {"jobs"}, t, 3)
    new = Terminal(h, "0.1.0", "--task", "x")
    held("after it", new.until("tick 2") or True, "")
    s, status, said = h.user("0.1.0")
    held("after it", status == 0 and h.healthy() is not None, f"./install.sh of 0.1.0: exit {status}" + ("" if status == 0 else last_lines(said)))
    n = Terminal(h, "0.1.0")
    held("after it", n.until("tick 2"), "run.sh of 0.1.0 starts another run")
    before = h.ids()
    h.reboot()
    h.booted()
    held("after it", h.healthy() is not None and not changed(before, h.ids()), "a boot: the same containers, all healthy, with no unit")
    held("units", h.units("after a boot"), "no unit of ours but the broker's two")
    return h


def cuts():
    """Cut short after each step in turn and run again from the start; a boot in between after the steps that leave the stack half down"""
    h, _ = today()
    s, status, said = h.root("0.1.0")
    held("cuts", status != 0 and "moved over first" in said and set(h.images().values()) == {"today"}, "the new install-host.sh alone, before anything: it refuses and touches nothing: " + said.strip().splitlines()[-1])
    for cut in range(9):
        s, status, said = migrate(h, cut)
        states = h.states()
        say(f"\n=== cut after step {cut}: exit {status}, {s:.0f} s: {'; '.join(x[12:] for x in said.splitlines() if x[2:3] == ':')}\n    down: {sorted(k for k, v in states.items() if not v.startswith('running')) or 'none'}")
        held("cuts", status == 9, "cut there")
        if cut in (1, 3, 4):
            h.reboot()
            h.booted()
            time.sleep(8)
            states = h.states()
            say(f"    and a boot: running: {sorted(k for k, v in states.items() if v.startswith('running')) or 'none'}; the unit: {h.run('systemctl is-active claude-sandbox-stack.service')[1].strip()}; state/homes: {h.sh(f'ls -A {STATE}/homes 2>/dev/null || echo not there').split()}, state/agent/homes: {h.sh(f'ls -A {STATE}/agent/homes 2>/dev/null || echo not there').split()}")
        h.units(f"cut after step {cut}")
    s, status, said = migrate(h)
    held("cuts", status == 0, f"and whole: exit {status}, {s:.0f} s" + ("" if status == 0 else last_lines(said)))
    migrated(h, "cuts")
    return h


def cuts_open():
    """Cut short after each step in turn and run again from the start, with a run open and NO boot in between: what was staged under /run is there until step 6"""
    h, _ = today()
    t = Terminal(h, "today")
    assert t.until("tick 3"), t.read()[-2000:]
    own = runs(h)
    staged = lambda: int(h.sh("findmnt -rno TARGET | grep -c '^/run/claude-sandbox-stack/' || true"))  # noqa: E731
    units = lambda: int(h.sh("systemctl list-units --all --plain --no-legend --full --type=mount | grep -c 'run-claude.x2dsandbox.x2dstack-' || true"))  # noqa: E731
    say(f"=== before: {staged()} mounts below /run/claude-sandbox-stack, {units()} mount units of them")
    asked = 0
    for cut in [*range(9), None]:
        s, status, said = migrate(h, "" if cut is None else cut)
        what = "whole, after all the cuts" if cut is None else f"cut after step {cut}"
        down = sorted(k for k, v in h.states().items() if not v.startswith("running"))
        say(f"\n=== {what}: exit {status}, {s:.0f} s: {'; '.join(x[12:] for x in said.splitlines() if x[2:3] == ':')}\n    down: {down or 'none'}; mounts below /run/claude-sandbox-stack: {staged()}, mount units of them: {units()}")
        held("cuts", status == (0 if cut is None else 9), "it ended there" + ("" if status in (0, 9) else last_lines(said)))
        gone = cut is None or cut >= 6
        first_seen, since = units(), time.monotonic()
        while gone and units() and time.monotonic() - since < 10:  # systemd takes note of an unmounting a moment after it
            time.sleep(0.1)
        if gone and first_seen:
            say(f"    systemd still listed {first_seen} mount units at the first look, none {time.monotonic() - since:.1f} s later")
        held("cuts", (staged() == units() == 0) if gone else (staged() > 0 and units() > 0), "what was staged is " + ("gone, its mount units with it" if gone else "still there"))
        answered = "not asked, the sandbox service being down"
        if not down:
            assert h.healthy() is not None
            asked += 1
            t.type(f"prompt {asked}")
            answered = t.until(f"answer {asked} to 'prompt {asked}'", 40)
        same = own == runs(h) and len(own) == 3 and all(x[2] for x in own.values())
        first, last, whole = t.ticks()
        held("the open run", same and whole and answered and not t.ended(), f"its 3 containers {'the same, never restarted' if same else 'NOT the same'}; run.sh's terminal: lines {first} to {last}, {'each once' if whole else 'NOT each once'}, {'ENDED' if t.ended() else 'open'}; a prompt answered: {answered}")
        only = h.units(what)
        if cut is None or cut >= 7:
            held("units", only, "no unit of ours but the broker's two")
    migrated(h, "whole")
    return h


def control():
    """The wrong orders: install-host.sh first (its refusal taken out); and unmounting before it"""
    h, new = today()
    t = Terminal(h, "today")
    assert t.until("tick 3"), t.read()[-2000:]
    h.sh("sed -i 's/^\\[ ! -e .*claude-sandbox-stack.service\" \\] ||$/true ||/' /home/nina/claude-sandbox-0.1.0/install-host.sh; grep -c '^true ||' /home/nina/claude-sandbox-0.1.0/install-host.sh")
    h.sh("umount /run/claude-sandbox-stack/sessions; docker restart -t 1 claude-sandbox-sandbox-1")
    time.sleep(8)
    say(f"=== control 1: one directory unmounted under /run/claude-sandbox-stack while the old stack is there, and its container started again, as Docker does by itself after a fault: the sandbox service is `{h.states()['sandbox']}`; it says: {h.sh('docker logs --tail 1 claude-sandbox-sandbox-1 2>&1').strip()[-300:]}")
    before = h.sh(f"ls -A {STATE}/agent/homes").split()
    s, status, said = h.root("0.1.0")
    say(f"\n=== control 2: the new install-host.sh before the home copies have moved: exit {status}, healthy {h.healthy()} s later, images {set(h.images().values())}")
    inside = h.sh("docker exec claude-sandbox-agent-1 ls -A /home/sandbox/.local/state/claude-sandbox/agent/homes").split()
    say(f"    the home copies there were: {before}; the agent service sees: {inside or 'NONE'}; state/homes: {h.sh(f'ls -A {STATE}/homes').split()}")
    held("control", status == 0 and set(before) - set(inside) != set(), "so in this order the home copies are lost to the services, and nothing says so")
    h.units("control 2")
    s, status, said = migrate(h)
    say(f"    migrate.sh after that: exit {status}; state/homes: {h.sh(f'ls -A {STATE}/homes').split()}, state/agent/homes: {h.sh(f'ls -A {STATE}/agent/homes').split()}")
    return h


h = {"once": once, "cuts": cuts, "open": cuts_open, "control": control}[which]()
held.end(h)
