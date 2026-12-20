"""The REAL web UI server (drivers/web/main.py: FastAPI under uvicorn, its real POST /api/server/sync
route) under the lab supervisor, with one change: domain.system.sync is replaced by lab_sync below,
a lab copy of it with the supervisor branch A' needs (findings 7.1). Everything before the restart
is the real function's (git pull --ff-only origin main, then install.sh --yes, in the checkout);
where the real one gives up outside systemd (no INVOCATION_ID), the copy asks the supervisor's
control socket to restart each other program, in order, and then, detached and a moment late (as
the real one does with `systemctl restart` of its own unit, so its answer gets out first, WEB-280),
its own program.

    web_real.py MAIN_ARGS...    env: LAB_CHECKOUT (the update's checkout), LAB_CONTROL (the
                                supervisor's socket), LAB_REPO (the checkout the server runs from)"""
import json
import os
import runpy
import socket
import subprocess
import sys
from pathlib import Path

repo = Path(os.environ["LAB_REPO"])
sys.path[:0] = [str(repo / "drivers/web"), str(repo / "src")]
from domain import system  # noqa: E402  the real module; only its sync is replaced

CONTROL = os.environ["LAB_CONTROL"]
CTL = str(Path(__file__).with_name("ctl.py"))


def supervisor(request):
    c = socket.socket(socket.AF_UNIX)
    c.connect(CONTROL)
    c.sendall((json.dumps(request) + "\n").encode())
    line = c.makefile().readline()
    return json.loads(line) if line else None


def lab_sync(bind="127.0.0.1"):
    root = Path(os.environ["LAB_CHECKOUT"])  # the update's checkout: a lab clone (its install.sh a stand-in)
    install = [str(root / "install.sh"), "--yes"] + ([] if bind in ("127.0.0.1", "::1", "localhost") else ["--bind", bind])
    for step in (["git", "-C", str(root), "pull", "--ff-only", "origin", "main"], install):
        done = subprocess.run(step, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        if done.returncode:
            raise ValueError(f"{' '.join(step[:4])} failed:\n" + (done.stderr or done.stdout)[-2000:])
    # --- the supervisor branch (A'): in place of `systemctl --user restart` of each unit ---
    programs = supervisor({"op": "status"})
    failed = []
    for name in programs:
        if name == "web":
            continue
        said = supervisor({"op": "restart", "name": name, "mode": "group"})
        if not (said and isinstance(said.get("new"), int)):
            failed.append({"unit": name, "message": json.dumps(said)})
    # Its own restart: detached (its own session), a second late, as system.later() does for systemctl.
    subprocess.Popen(system.later(sys.executable, "-I", CTL, CONTROL, "restart", "web", "group"),
                     start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return {"restarting": True, "failed": failed}


system.sync = lab_sync
print(f"web (real drivers/web/main.py, lab sync) pid={os.getpid()}", flush=True)
sys.argv = [str(repo / "drivers/web/main.py"), *sys.argv[1:]]
runpy.run_path(sys.argv[0], run_name="__main__")
