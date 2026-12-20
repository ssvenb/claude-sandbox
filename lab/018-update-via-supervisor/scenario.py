"""ASM-13/ASM-18 scenario (copied from lab/013), run inside the host-side container (docker exec), speaking to the real sandbox
daemon as the driver does (the service interface's wire: one JSON line a request, hello first).
    scenario.py setup RUN | check RUN [callback] | list | services        (LAB and HOME from the environment)"""
import base64
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

LAB, HOME = Path(os.environ["LAB"]), Path(os.environ["HOME"])
SOCK = HOME / ".local/state/claude-sandbox/sessions/daemon.sock"
ENV = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(HOME), "LAB": str(LAB)}


def call(op, args=None):
    c = socket.socket(socket.AF_UNIX)
    c.settimeout(30)
    c.connect(str(SOCK))
    f = c.makefile("rb")
    for o, a in (("hello", {}), (op, args or {})):
        c.sendall((json.dumps({"v": 1, "op": o, "args": a}) + "\n").encode())
        said = json.loads(f.readline())
    c.close()
    return said


def answers():
    try:
        return call("ping").get("ok") == "pong"
    except OSError:
        return False


def until(test, within=20):
    end = time.monotonic() + within
    while time.monotonic() < end:
        if test():
            return True
        time.sleep(0.2)
    return test()


def procs():
    rows = {}
    for st in Path("/proc").glob("[0-9]*/stat"):
        try:
            f = st.read_text().rsplit(")", 1)[1].split()
            cmd = (st.parent / "cmdline").read_bytes().replace(b"\0", b" ").decode().strip()
            rows[int(st.parent.name)] = (int(f[1]), int(f[2]), int(f[3]), f[19], cmd)
        except (OSError, ValueError, IndexError):
            pass
    return rows


def show(title):
    print(title)
    for pid, (ppid, pgid, sid, _, cmd) in sorted(procs().items()):
        if "scenario.py" in cmd or "ctl.py" in cmd or cmd == "sleep 1":
            continue
        for long in (str(Path(__file__).resolve().parents[2]), str(HOME / ".local/state/claude-sandbox")):
            cmd = cmd.replace(long, "…")
        print(f"    pid={pid:<5} ppid={ppid:<5} pgid={pgid:<5} sid={sid:<5} {cmd[:100]}")


def setup(run_id):
    assert until(answers), "the sandbox daemon does not answer"
    s = call("start", {"argv": ["sh", "-c", f"i=0; while :; do i=$((i+1)); echo {run_id} tick $i; sleep 1; done"],
                       "cwd": "/", "env": ENV, "ui": "terminal", "size": [24, 80], "title": run_id})
    session = s["ok"]["session"]
    print(f"    start (a terminal session, run {run_id}) ->", {k: session[k] for k in ("id", "ui", "status", "exit")})
    run = subprocess.Popen(["sleep", "1000"], start_new_session=True)  # the run's process, in a session of its own
    o = call("open_run", {"run": run_id, "pid": run.pid, "env": ENV, "job": ["python3", "-I", str(LAB / "job.py")]})
    print("    open_run (job: job.py) ->", o)
    assert until(lambda: (LAB / run_id / "job.pid").exists(), 10), "no job started"
    time.sleep(2)
    rows = procs()
    [holder] = [p for p, r in rows.items() if "holder.py" in r[4] and f"/{session['id']}" in r[4]]
    [tick] = [p for p, r in rows.items() if r[0] == holder]
    job = int((LAB / run_id / "job.pid").read_text().split()[0])
    keep = {"session": session["id"], "holder": [holder, rows[holder][3]], "process": [tick, rows[tick][3]],
            "job": [job, rows[job][3]], "run": [run.pid, rows[run.pid][3]],
            "offset": call("snapshot", {"id": session["id"]})["ok"]["offset"]}
    (LAB / run_id / "keep.json").write_text(json.dumps(keep))
    print(f"    holder pid={holder}, its process pid={tick}, the run's job pid={job}, the run's process pid={run.pid}, "
          f"printed {keep['offset']} bytes")
    show("  processes:")


def check(run_id, callback=False):
    keep = json.loads((LAB / run_id / "keep.json").read_text())
    print(f"  run {run_id}:")
    for what in ("holder", "process", "job", "run"):
        pid, start = keep[what]
        row = procs().get(pid)
        same = row is not None and row[3] == start
        print(f"    {what:<7} pid={pid:<4} the same process alive: {same}" + (f"; its parent: {row[0]}" if same else ""))
    print("    the daemon answers:", until(answers))
    time.sleep(2)
    got = call("snapshot", {"id": keep["session"]})
    if "ok" in got:
        snap = got["ok"]
        tail = base64.b64decode(snap["printed"]).decode().split()[-3:]
        print(f"    snapshot -> printed {snap['offset']} bytes (was {keep['offset']}), last: {' '.join(tail)}; "
              f"exit={snap['session']['exit']} lost={snap['session']['lost']} status={snap['session']['status']}")
    else:
        print("    snapshot ->", got)
    print("    stage(run, wait 1) ->", call("stage", {"run": run_id, "wait": 1}))
    if callback:
        (LAB / run_id / "job.go").touch()
        print("    the job calls the daemon back (staged, its token) ->",
              until(lambda: (LAB / run_id / "job.said").exists(), 10) and (LAB / run_id / "job.said").read_text())
        print("    stage(run, wait 10) ->", call("stage", {"run": run_id, "wait": 10}))


def services():
    """Each service daemon answers on its socket (hello): its name."""
    for d in ("sessions", "credentials", "plugin-data", "agent", "poll", "credproxy"):
        sock = HOME / ".local/state/claude-sandbox" / d / "daemon.sock"
        c = socket.socket(socket.AF_UNIX)
        c.settimeout(10)
        try:
            c.connect(str(sock))
            c.sendall(b'{"v": 1, "op": "hello", "args": {}}\n')
            print(f"    {d:<12} hello -> {json.loads(c.makefile('rb').readline())['ok']['service']}")
        except OSError as e:
            print(f"    {d:<12} hello -> {e}")
        finally:
            c.close()


if sys.argv[1] == "setup":
    setup(sys.argv[2])
elif sys.argv[1] == "check":
    check(sys.argv[2], callback=sys.argv[3:] == ["callback"])
elif sys.argv[1] == "services":
    until(answers)
    services()
else:
    assert until(answers)
    print("    list ->", [{k: x[k] for k in ("id", "title", "status", "exit", "lost")} for x in call("list")["ok"]])
    show("  processes:")
