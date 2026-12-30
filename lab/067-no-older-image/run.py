"""ASM-95: a changed option by install.sh of the newer and of the older folder, and a new run, after a bugfix and after a minor."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "level2"))
import lab
from lab import Session
from versions import Held, archive, asked, begun, edit, last_lines, release, say

OWNER, held = "t067", Held()
lab.log_to(Path(__file__).with_name("results") / "run.log")
h, tree = begun("067", OWNER)
port = iter(range(8788, 8800))


def looked(part, folders, wanted):
    """`wanted`: the images' label that all is to have, a newer one being in the registry"""
    file = h.sh("sha256sum /etc/claude-sandbox/stack.yml")
    for folder in folders:
        requests, p = asked(OWNER), next(port)
        s, status, said = h.user(folder, "--port", str(p))
        its = h.images()
        reached = h.run(f"curl -s -o /dev/null -w '%{{http_code}}' http://127.0.0.1:{p}/")[1]
        held(part, status == 0 and h.healthy() is not None and set(its.values()) == {wanted} and requests == asked(OWNER) and file == h.sh("sha256sum /etc/claude-sandbox/stack.yml") and reached == "200",
             f"install.sh --port {p} of the folder {folder}: exit {status}, {s:.0f} s; the web UI there: {reached}; images: {sorted(set(its.values()))}; requests to the registry: {asked(OWNER) - requests}; root's file: {'as before' if file == h.sh('sha256sum /etc/claude-sandbox/stack.yml') else 'ANOTHER'}" + ("" if status == 0 else "\n" + last_lines(said)))
    r, requests = Session(h, via="orchestrator").up(), asked(OWNER)
    labels = {c: h.label(c) for c in r.own[:2]}
    held(part, set(labels.values()) == {wanted} and requests == asked(OWNER), f"a new run: its containers' images: {labels}")
    r.stop()
    held("units", h.units(part), "no unit of ours but the broker's two")


every = lambda v: {i: v for i in ("services", "drivers", "runs", "web-server")}  # noqa: E731
release(OWNER, "0.1.1", every("0.1.1"))
h.unpack(archive(tree, "0.1.1"))
s, status, said = h.command()
say(f"=== after a bugfix: 0.1.1 by the command: exit {status}, healthy {h.healthy()} s later, images {set(h.images().values())}; then 0.1.2 is out and not fetched")
release(OWNER, "0.1.2", every("0.1.2"))
looked("after a bugfix", ("0.1.1", "0.1.0"), "0.1.1")

release(OWNER, "0.2.0", every("0.2.0"))
edit(tree, {"src/broker/compose.yml": [('    environment: &asks {HOME: /home/sandbox, ', '    environment: &asks {HOME: /home/sandbox, LAB_NEW_IN_0_2: "yes", ')]})
h.unpack(archive(tree, "0.2.0"))
s, status, said = h.root("0.2.0")
say(f"\n=== after a minor: install-host.sh of 0.2.0: exit {status}, healthy {h.healthy()} s later, images {set(h.images().values())}; then 0.2.1 is out and not fetched")
release(OWNER, "0.2.1", every("0.2.1"))
looked("after a minor", ("0.2.0", "0.1.1"), "0.2.0")

say("\n=== a driver left out, which the web server's container waits for otherwise (lab/051)")
s, status, said = h.user("0.2.0", "--skip", "orchestrator")
held("--skip", status == 0 and h.healthy() is not None and "orchestrator" not in h.ids() and len(h.ids()) == 11, f"install.sh --skip orchestrator: exit {status}; {len(h.ids())} containers" + ("" if status == 0 else "\n" + last_lines(said)))
before = h.ids()
s, status, said = h.command("--pull", "missing")
held("--skip", status == 0 and before == h.ids(), f"the command then: exit {status}, nothing touched, none brought back")
s, status, said = h.user("0.2.0")
held("--skip", status == 0 and h.healthy() is not None and len(h.ids()) == 12, "and without the flag it is there again")

say("\n=== a minor that counts the template's version up (STK-09), and install.sh of the older folder")
edit(tree, {"src/broker/compose.yml": [("x-claude-sandbox-version: 12", "x-claude-sandbox-version: 13")]})
release(OWNER, "0.3.0", every("0.3.0"))
h.unpack(archive(tree, "0.3.0"))
h.root("0.3.0")
h.healthy()
before = h.ids()
s, status, said = h.user("0.1.1", "--port", "8799")
say(f"    exit {status}\n{last_lines(said, 3)}")
held("the version counted up", status != 0 and before == h.ids() and set(h.images().values()) == {"0.3.0"}, "it refuses and touches nothing; what it advises is the OLDER folder's install-host.sh")
held.end(h)
