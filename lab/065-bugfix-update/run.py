"""ASM-100: 0.1.0 to 0.1.4 under the moved tag 0.1, by the one command, with a run open."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "level2"))
import lab
from versions import OF, Held, Terminal, asked, begun, last_lines, release, runs, say, step

OWNER, held = "t065", Held()
lab.log_to(Path(__file__).with_name("results") / "run.log")
h, _ = begun("065", OWNER)
t = Terminal(h, "0.1.0")
assert t.until("tick 3"), t.read()[-2000:]
say(f"    $ {lab.COMMAND}   (with no more words, each time below)")
step(h, held, "nothing new", "nothing new", h.command, (), t, 1)
for n, image in enumerate(("services", "drivers", "runs", "web-server"), 1):
    release(OWNER, f"0.1.{n}", {image: f"0.1.{n}"})
    step(h, held, "a bugfix", f"0.1.{n} is out, {image} another image", h.command, OF[image], t, n + 1)
step(h, held, "nothing new", "the command once more", h.command, (), t, 6)

say("\n=== the registry away (cut off on this machine by the firewall), 0.1.5 being out")
release(OWNER, "0.1.5", {"services": "0.1.5"})
at = h.sh("getent hosts registry.lab").split()[0]
before, own = h.ids(), runs(h)
h.sh(f"iptables -I OUTPUT -p tcp -d {at} -j REJECT --reject-with tcp-reset")
s, status, said = h.command()
say(f"    exit {status} after {s:.0f} s\n{last_lines(said, 1)}")
held("no registry", status != 0 and "registry.lab" in said and before == h.ids() and own == runs(h), "the command fails, names the registry and touches nothing")
s, status, said = h.command("--pull", "missing")
held("no registry", status == 0 and before == h.ids(), f"with --pull missing it does without: exit {status}, nothing touched")
h.sh(f"iptables -D OUTPUT -p tcp -d {at} -j REJECT --reject-with tcp-reset")

for what in ("systemctl restart docker", "a boot"):
    before, was, requests = h.ids(), h.images(), asked(OWNER)
    if what == "a boot":
        h.reboot()
        h.booted()
    else:
        h.sh("systemctl reset-failed docker; systemctl restart docker")
    done, after = h.healthy(), h.ids()
    held("restart, boot", done is not None and {k: v[0] for k, v in before.items()} == {k: v[0] for k, v in after.items()} and was == h.images() and requests == asked(OWNER),
         f"{what}, 0.1.5 in the registry: all healthy after {done} s, the same 12 containers of the same images; requests to the registry: {requests} before, {asked(OWNER)} after")
    held("units", h.units(what), "no unit of ours but the broker's two")
say(f"    the run's containers after these (Docker's restart ends them, as today): { {k: v[2] for k, v in runs(h).items()} }")
step(h, held, "a bugfix", "the next command brings 0.1.5", h.command, OF["services"])
held.end(h)
