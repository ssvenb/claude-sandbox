import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "level2"))
import lab
from lab import CHECKOUT, ROOT, Host, Session, enter, release, say, verdict

# Two machines side by side, a log each: fresh.log, existing.log
which = sys.argv[1] if len(sys.argv) > 1 else ""
if not which:
    release("units"), release("units-next", "services")
    done = [subprocess.Popen([sys.executable, "-B", __file__, w]) for w in ("fresh", "existing")]
    sys.exit(max([p.wait() for p in done]))
lab.log_to(Path(__file__).with_name("results") / f"{which}.log")
ok = []


def look(h, when, only=True):
    its = h.units(when)
    if only:
        ok.append(verdict(its, f"{when}: only claude-sandbox-broker.socket and claude-sandbox-broker.service"))
    return its


def life(h):
    """After an update, Docker's restart and a boot, the stack at work each time."""
    enter(h)
    names = set(h.ids())
    # the start of a run, looked at all the while: the broker stages a run's mounts, which systemd shows as mount units for as long as they are there
    h.sh("nohup sh -c 'for i in $(seq 80); do systemctl list-units --all --plain --no-legend --full | grep -i \"claude.*sandbox\" | grep -v \"claude-sandbox-broker.s\" ; sleep 0.1; done' >/root/seen 2>/dev/null &")
    r = Session(h).up()
    assert "answer 1" in r.talk("hello", until="answer 1")
    look(h, "while a run is open")
    say("    units of our names seen for moments while that run started:", h.sh("sort -u /root/seen | cut -c1-200").strip() or "none")
    h.sh("sed -i 's/stack:units\"/stack:units-next\"/' /etc/claude-sandbox/compose.yml")
    t, status, said = h.update()
    ok.append(verdict(status == 0 and h.healthy(120, names) is not None and "answer 2" in r.talk("again", until="answer 2"), "an update by the one command, the run goes on"))
    look(h, "after an update")
    r.stop()
    time.sleep(11)
    h.sh("systemctl restart docker")
    ok.append(verdict(h.healthy(120, names) is not None, "Docker restarted, all healthy"))
    look(h, "after Docker's restart")
    h.reboot()
    h.booted()
    ok.append(verdict(h.healthy(120, names) is not None, f"booted, all healthy {time.monotonic() - h.t0:.0f} s after"))
    look(h, "after a boot")


def fresh():
    h = Host("043-fresh")
    h.level2("units")
    look(h, "after the host part, before the first `up`")
    ok.append(verdict(h.update("--wait")[1] == 0, "the one command"))
    look(h, "after the setup")
    life(h)
    return h


BEFORE = "4aba9d06efb2cc1c0b965d5d6a5262fe61cdf2b8"  # the version that migrate-to-stack.py is from


def existing():
    h = Host("043-existing")
    nina = "export HOME=/home/nina USER=nina XDG_RUNTIME_DIR=/run/user/1234 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1234/bus; "
    say("=== A. the version before the stack (4aba9d06), by its own two installers, with lingering, as it asks for")
    tar = subprocess.run(["git", "-C", ROOT, "archive", BEFORE, "--", ".", ":(exclude)lab", ":(exclude)research", ":(exclude)web"], capture_output=True, check=True).stdout
    subprocess.run(["docker", "exec", "-i", "-u", "nina", h.name, "bash", "-c", f"rm -rf '{CHECKOUT}' && mkdir '{CHECKOUT}' && tar xf - -C '{CHECKOUT}'"], input=tar, check=True)
    h.sh("loginctl enable-linger nina; for i in $(seq 50); do systemctl is-active -q user@1234 && break; sleep 0.2; done")
    h.sh(f"cd / && '{CHECKOUT}/install-host.sh' --user nina")
    h.sh(f"{nina}'{CHECKOUT}/install.sh' --yes --no-launchers --skip web", user="nina", timeout=900)
    # the web UI's unit, whose pages would take a build: the same names, another program
    h.sh(f"{nina}cd ~/.config/systemd/user && mkdir -p claude-sandbox-web.service.d && printf '[Unit]\\nDescription=claude-sandbox web UI\\n[Service]\\nExecStart=/bin/sleep infinity\\n[Install]\\nWantedBy=default.target\\n' >claude-sandbox-web.service && printf '[Service]\\nRestart=always\\n' >claude-sandbox-web.service.d/bind.conf && systemctl --user daemon-reload && systemctl --user enable --now claude-sandbox-web.service", user="nina")
    look(h, "A. the version before the stack", only=False)
    say("\n=== B. today's three commands: migrate-to-stack.py, install-host.sh, install.sh of the base branch, unchanged")
    subprocess.run(["docker", "exec", "-i", h.name, "bash", "-c", "mkdir /root/base && tar xf - -C /root/base"], input=subprocess.run(["git", "-C", ROOT, "archive", "HEAD", "--", "src", "migrate-to-stack.py", "install-host.sh", "drivers", "plugins", "agents"], capture_output=True, check=True).stdout, check=True)
    say(h.sh("cd / && /root/base/migrate-to-stack.py --user nina"))
    look(h, "B. after migrate-to-stack.py", only=False)
    lab.today(h)
    look(h, "B. today's installation", only=False)
    h.sh("f=/var/lib/docker/volumes/claude-sandbox-1234/_data/state/agent/homes/of-before; echo kept >$f; chown nina: $f")
    h.reboot()
    h.booted()
    ok.append(verdict(h.healthy(180, {"sandbox", "agent"}) is not None, "today's stack after a boot, by its unit: " + h.sh("systemctl is-active claude-sandbox-stack.service || true").strip()))
    say("\n=== C. to level 2, step by step")
    h.put("patch_product.py", "/root/patch_product.py")
    h.sh(f"python3 -I /root/patch_product.py '{CHECKOUT}'")

    def step(what, command):
        say(f"--- {what}\n    $ {command}")
        status, said = h.run(command)
        say(f"    exit {status}" + (": " + said.strip()[-700:].replace("\n", "\n    ") if said.strip() else ""))
        return status == 0
    step("1. the new host part: the broker's new code, no stack unit written any more", f"cd / && '{CHECKOUT}/install-host.sh' --user nina >/dev/null")
    step("2. the containers that write to the home copies stopped", "docker stop claude-sandbox-agent-1 claude-sandbox-sandbox-1 >/dev/null")
    say("    root's files, and state/agent/homes to state/homes:", h.host_part("units").strip())
    t, status, said = h.update("--wait")
    ok.append(verdict(status == 0, f"3. the one command: exit {status} after {t:.0f} s"))
    look(h, "C3. the stack runs the level-2 way, nothing removed yet", only=False)
    step("4. the unit: only its file removed, to see what is left then", "cp /etc/systemd/system/claude-sandbox-stack.service /root/; rm /etc/systemd/system/claude-sandbox-stack.service; systemctl daemon-reload")
    look(h, "C4. the unit's file alone removed", only=False)
    step("5. put back, and as it has to be: disabled and stopped, then the file, then systemd told", "cp /root/claude-sandbox-stack.service /etc/systemd/system/ && systemctl daemon-reload && systemctl disable --now claude-sandbox-stack.service && rm /etc/systemd/system/claude-sandbox-stack.service && systemctl daemon-reload && { systemctl reset-failed claude-sandbox-stack.service 2>/dev/null || true; }")
    say("    the containers after the unit's stop:", json.dumps(h.states()))
    look(h, "C5. the unit gone, the staged mounts still there", only=False)
    step("6. what was staged: unmounted first, then the directory", "for m in $(findmnt -rno TARGET | grep '^/run/claude-sandbox-stack/' | sort -r); do umount $m || exit 1; done; ! findmnt -rno TARGET | grep '^/run/claude-sandbox-stack/' && rm -r --one-file-system /run/claude-sandbox-stack")
    step("7. lingering, which migrate-to-stack.py left on and only names: ours to switch off only where nothing else of NAME's needs it", "loginctl disable-linger nina; for i in $(seq 100); do systemctl is-active -q user@1234 || break; sleep 0.1; done; systemctl is-active user@1234 || true")
    look(h, "C7. so far", only=False)
    step("8. what migrate-to-stack.py leaves of the version before: the stamp of its timer", "rm -f /home/nina/.local/share/systemd/timers/stamp-claude-sandbox-sweep-runs.timer; rmdir --ignore-fail-on-non-empty /home/nina/.local/share/systemd/timers")
    look(h, "C8. migrated")
    ok.append(verdict("kept" in h.sh("cat /var/lib/docker/volumes/claude-sandbox-1234/_data/state/homes/of-before") and h.healthy(60) is not None, "what the volume held is there, all healthy"))
    say("\n=== D. and on from there")
    life(h)
    return h


h = fresh() if which == "fresh" else existing()
say(f"\nVERDICT {'confirmed' if all(ok) else 'NOT confirmed'} ({which})")
h.close()
sys.exit(not all(ok))
