"""ASM-94: 0.1.1 to 0.2.0 by the new archive's install-host.sh, with a run open, and what comes after it."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "level2"))
import lab
from versions import ALL, OF, Held, Terminal, archive, begun, edit, last_lines, release, say, step

OWNER, held = "t066", Held()
lab.log_to(Path(__file__).with_name("results") / "run.log")
h, tree = begun("066", OWNER)
t = Terminal(h, "0.1.0")
assert t.until("tick 3"), t.read()[-2000:]
release(OWNER, "0.1.1", {"services": "0.1.1"})
step(h, held, "the bugfix before it", "0.1.1 by the command", h.command, OF["services"], t, 1)

# the next minor: the file has a variable more for `jobs`, one image is another
edit(tree, {"src/broker/compose.yml": [('    environment: &asks {HOME: /home/sandbox, ', '    environment: &asks {HOME: /home/sandbox, LAB_NEW_IN_0_2: "yes", ')]})
release(OWNER, "0.2.0", {"services": "0.2.0"}, after="0.1")
h.unpack(archive(tree, "0.2.0"))
said = step(h, held, "a minor", "0.2.0: sudo claude-sandbox-0.2.0/install-host.sh --user nina, alone", lambda: h.root("0.2.0"), ALL, t, 2)
say("    its last lines:\n" + last_lines(said, 12))
held("a minor", "yes" in h.sh("docker exec claude-sandbox-jobs-1 printenv LAB_NEW_IN_0_2"), "the new file is in effect: `jobs` has the variable that 0.2 brings")
held("a minor", "8787" in h.sh("docker port claude-sandbox-web-server-1"), "install.sh's options hold on: the web UI is published where it was")
step(h, held, "a minor", "the same install-host.sh again", lambda: h.root("0.2.0"), (), t, 3)
step(h, held, "a minor", "./install.sh of 0.2.0, for run.sh", lambda: h.user("0.2.0"), (), t, 4)

release(OWNER, "0.1.2", {i: "0.1.2" for i in OF})
step(h, held, "0.1 no longer reaches it", "0.1.2 is out, all four images others, and the command", h.command, (), t, 5)
release(OWNER, "0.2.1", {"drivers": "0.2.1"})
step(h, held, "0.2 does", "0.2.1 is out and the command", h.command, OF["drivers"], t, 6)
step(h, held, "back to the older minor", "back: install-host.sh of the 0.1.0 archive", lambda: h.root("0.1.0"), ALL, t, 7)
say("    the images then:", set(h.images().values()))
held.end(h)
