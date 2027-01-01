"""ASM-102: the host's part and run.sh of 0935e14b, first with its own images (0.1.0), then with those of 3fe72bbc (0.1.1), a run open."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "level2"))
import lab
from release import IMAGES, run
from versions import ALL, SHORT, Held, Terminal, begun, release, runs, say, step

OWNER, OLD, held = "t070", "0935e14b", Held()
lab.log_to(Path(__file__).with_name("results") / "run.log")
# The images that the tag `main` was at when 0935e14b was the newest commit: CI pushes an image anew where its inputs have changed alone, so the web server's is of an earlier commit.
BEFORE = {"services": "sha256:f2221b2be3a1c73adc80b844fcdd50ecfa9f42a64aa52b96ac851bf52fdabe9d", "drivers": "sha256:7a37684183fa4d7a126dc3e432171ef55dc52ccb71781ce82192c386e3f974d1",
          "runs": "sha256:1e15e0218c73bf937a640f39e5e6797ed1a77679f9351e9279e2837d6a009a50", "web-server": "sha256:758b8f13a0c030a851651be9fe9bb996814c8adc3a2517dc752d8fdb96c32b8d"}
root = Path(__file__).resolve().parents[2]
names = run("git", "-C", root, "diff", "--name-only", OLD, "3fe72bbc").split()
listed = [n for n in names if not {"tests", "spec"} & set(n.split("/")[:-1]) and not n.endswith("README.md") and (n == "install-host.sh" or n.startswith(("src/broker/", "src/services/interface/")) or n in ("src/common/__init__.py", "src/common/host/__init__.py", "src/orchestration/host/image.py", "src/orchestration/host/configure-build-cache.sh") or n.endswith(("driver.json", "service.json", "host/contract.py")))]
say(f"=== {OLD} to 3fe72bbc: {len(names)} files, of the list of page 10: {listed or 'none'}, so by the rule a bugfix")
h, _ = begun("070", OWNER, commit=OLD, base=BEFORE)
version = lambda: {s: h.sh(f"docker logs claude-sandbox-{s}-1 2>&1 | grep -o 'version [0-9a-f]*' | tail -1").strip() for s in ("sandbox", "agent")}  # noqa: E731
say("    the services say:", version())
t = Terminal(h, "0.1.0")
assert t.until("tick 3"), t.read()[-2000:]
release(OWNER, "0.1.1", {i: "0.1.1" for i in SHORT})  # of IMAGES, 3fe72bbc's
step(h, held, "the exchange", "the images of 3fe72bbc on the host's part of 0935e14b", h.command, ALL, t, 1)
say("    the services say:", version())
new = Terminal(h, "0.1.0")
held("run.sh", new.until("tick 3"), "run.sh of the older folder starts another run")
new.type("hello")
held("run.sh", new.until("answer 1 to 'hello'", 20), "and its prompt is answered")
# what run.sh asks the services besides
for words in ("--sweep-runs", "--export exported.json", "--import exported.json"):
    status = h.run(f"export HOME=/home/nina USER=nina; cd; claude-sandbox-0.1.0/run.sh {words} </dev/null >/dev/null", user="nina")
    held("run.sh", status[0] == 0, f"run.sh {words}: exit {status[0]} {status[1].strip()[-300:]}")
run_id = next(n for n in runs(h) if n.startswith("sandbox-")).removeprefix("sandbox-")
errors = h.sh("journalctl -o cat --no-pager -t claude-sandbox-sandbox -t claude-sandbox-agent -t claude-sandbox-jobs -t claude-sandbox-web -t claude-sandbox-orchestrator -t claude-sandbox-sweep -u claude-sandbox-broker.service | grep -iE 'no op|unknown op|there is no|Traceback| ERROR ' | sort | uniq -c | head -20 || true")
held("errors", not errors.strip(), "lines of errors in the journal of the services, the drivers and the broker: " + (errors.strip() or "none"))
held.end(h)
