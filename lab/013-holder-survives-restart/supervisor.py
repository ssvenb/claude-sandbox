"""A light supervisor for the host-side container (A' of research/docker-stack/options.md), throwaway.

    supervisor.py CONFIG CONTROL_SOCKET LOG_DIR

CONFIG: {"programs": {NAME: {"argv": [...], "env": {...}}}}. Each program is started in a session
and process group of its own (start_new_session), its output in LOG_DIR/NAME.log, and started again
1 s after it exits unasked (systemd's Restart=). The control socket takes one JSON line a connection:
  {"op": "status"}                                  {NAME: pid}
  {"op": "restart", "name": NAME, "mode": M}        {"name", "old", "new"}
M "group": SIGTERM to the program's process group only, SIGKILL to it 10 s on (what A' proposes);
M "tree": SIGTERM to the program and every descendant of it, as a control-group kill would (the
alternative expected to lose: it reaches the holders and jobs the program started).
The answer is written before a program that is the caller itself is killed (a self-restart)."""
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

config, control, logs = json.loads(Path(sys.argv[1]).read_text()), sys.argv[2], Path(sys.argv[3])
logs.mkdir(parents=True, exist_ok=True)
procs, asked, lock = {}, set(), threading.RLock()


def say(text):
    print(f"supervisor: {text}", flush=True)


def start(name):
    spec = config["programs"][name]
    with open(logs / f"{name}.log", "ab") as log:
        p = subprocess.Popen(spec["argv"], env={**os.environ, **spec.get("env", {})}, stdin=subprocess.DEVNULL,
                             stdout=log, stderr=log, start_new_session=True, cwd="/")
    procs[name] = p
    say(f"started {name} pid={p.pid}")
    threading.Thread(target=watch, args=(name, p), daemon=True).start()
    return p.pid


def watch(name, p):
    code = p.wait()
    with lock:
        if p.pid in asked or procs.get(name) is not p:
            return
    say(f"{name} pid={p.pid} exited {code} unasked: started again in 1 s")
    time.sleep(1)
    with lock:
        if procs.get(name) is p:
            start(name)


def table():
    out = []
    for st in Path("/proc").glob("[0-9]*/stat"):
        try:
            f = st.read_text().rsplit(")", 1)[1].split()
            out.append((int(st.parent.name), int(f[1])))
        except (OSError, ValueError, IndexError):
            pass
    return out


def descendants(pid):
    found, grew, t = {pid}, True, table()
    while grew:
        grew = False
        for p, parent in t:
            if parent in found and p not in found:
                found.add(p)
                grew = True
    return found


def signal_all(p, mode, sig):
    if mode == "group":
        try:
            os.killpg(p.pid, sig)
        except ProcessLookupError:
            pass
    else:
        for q in descendants(p.pid):
            try:
                os.kill(q, sig)
            except ProcessLookupError:
                pass


def restart(name, mode, conn):
    with lock:
        p = procs[name]
        asked.add(p.pid)
    self_restart = name == conn_owner(conn)
    if self_restart:  # the caller is the program restarted: it hears first, then goes
        reply(conn, {"name": name, "old": p.pid, "new": "after this answer"})
    signal_all(p, mode, signal.SIGTERM)
    try:
        p.wait(10)
    except subprocess.TimeoutExpired:
        signal_all(p, mode, signal.SIGKILL)
        p.wait()
    with lock:
        new = start(name)
    say(f"restarted {name} ({mode}): {p.pid} -> {new}")
    if not self_restart:
        reply(conn, {"name": name, "old": p.pid, "new": new})


def conn_owner(conn):
    """Which program the caller belongs to: its peer's process group is a program's."""
    import struct
    pid = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[0]
    try:
        pgid = os.getpgid(pid)
    except ProcessLookupError:
        return None
    return next((n for n, p in procs.items() if p.pid == pgid), None)


def reply(conn, value):
    try:
        conn.sendall((json.dumps(value) + "\n").encode())
    except OSError:
        pass


def serve(conn):
    with conn:
        req = json.loads(conn.makefile("rb").readline())
        if req["op"] == "status":
            with lock:
                reply(conn, {n: p.pid for n, p in procs.items()})
        elif req["op"] == "restart":
            restart(req["name"], req.get("mode", "group"), conn)


for program in config["programs"]:
    start(program)
try:
    os.unlink(control)
except FileNotFoundError:
    pass
server = socket.socket(socket.AF_UNIX)
server.bind(control)
os.chmod(control, 0o600)
server.listen(8)
say(f"pid={os.getpid()} pgid={os.getpgid(0)} control={control}")
signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
while True:
    c, _ = server.accept()
    threading.Thread(target=serve, args=(c,), daemon=True).start()
