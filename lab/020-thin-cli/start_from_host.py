"""ASM-20 (d), on the host: a run started from the host as run.sh starts one today: the real driver code
(interfaces/driver/host/sessions.py, `terminal()`), which hands the daemon argv = runs.command() =
[sys.executable, …/__main__.py, …], cwd = os.getcwd() and env = os.environ, all the host's.
    start_from_host.py CHECKOUT RUN_ID        (its cwd: this process's)"""
import base64
import os
import sys
import time

sys.path.insert(0, f"{sys.argv[1]}/src")
from interfaces.driver.host import runs, sessions  # noqa: E402  the system under test

print(f"    runs.command() -> {runs.command()}, cwd {os.getcwd()}")
held = sessions.connect()
try:
    got = held.terminal(["--project", "lab020", "--run-id", sys.argv[2]], project="lab020", run_id=sys.argv[2], size=(24, 80))
except Exception as e:  # noqa: BLE001
    print(f"    held.terminal() refused: {type(e).__name__}: {e}")
    sys.exit(0)
sid = got["session"]["id"]
time.sleep(3)
s = held.get(sid)
print(f"    session {sid}: exit={s['exit']} status={s['status']}")
printed = base64.b64decode(held.snapshot(sid).get("printed", "")).decode(errors="replace").strip()
print("    what it printed:", printed[:300] or "(nothing)")
