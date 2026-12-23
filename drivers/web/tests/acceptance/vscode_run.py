"""A run's VS Code for the web UI server's acceptance tests (REQUIREMENTS.md › Web UI › VS Code): a session
of a run that runs, started on HOME's sandbox service as a driver starts one, its run open there as the
run's process opens it (so that a plugin's page server may register a container tied to it, SBX-13), its
mirror there; and a stand-in docker for the run's VS Code container.

    running(home, env, …)    a Running: `.id` the session's, `.mirror`; `.stop()`, `.remove()` it as another
                             driver does; `.service_run` the run's id on the services
    listed(ask_json, id)     whether the web UI server lists the session (`ended`: as an ended one)
    DOCKER                   the stand-in: started attached or detached, the container serves on the
                             WEB_SOCKET it was made with, answering each request with its head, until it is
                             removed; each call's argv in <docker>.log, each name removed in <docker>.rm
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

from acceptance.services import SANDBOX, STATE, ask, until
from interfaces.driver.host import sessions

RUN = "0a1b2c"

DOCKER = r"""#!/usr/bin/env python3
import json, os, signal, socket, sys, time
me, args = os.path.realpath(__file__), sys.argv[1:]
with open(me + ".log", "a") as f:
    f.write(json.dumps(args) + "\n")

def there(ref):  # the container made last, unless it was removed since
    try:
        made = json.load(open(me + ".create"))
        gone = os.stat(me + ".gone").st_mtime_ns if os.path.exists(me + ".gone") else 0
        return made if ref in ("c" * 64, made["name"]) and os.stat(me + ".create").st_mtime_ns > gone else None
    except FileNotFoundError:
        return None

def serve(made):
    env = dict(e.split("=", 1) for e in made["Env"])
    open(me + ".pid", "w").write(str(os.getpid()))
    s = socket.socket(socket.AF_UNIX)
    s.bind(env["WEB_SOCKET"])
    s.listen()
    while True:
        c, _ = s.accept()
        head = b""
        while b"\r\n\r\n" not in head:
            head += c.recv(65536)
        c.sendall(b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n" + head)
        c.shutdown(socket.SHUT_WR)
        while c.recv(65536):
            pass
        c.close()

def alive():
    try:
        os.kill(int(open(me + ".pid").read()), 0)
        return True
    except (OSError, ValueError):
        return False

def described(made):
    return {"Id": "c" * 64, "Name": "/" + made["name"], "Image": made["Image"], "Config": {"Tty": False, "Labels": made["Labels"]},
            "State": {"Status": "running" if alive() else "exited", "Running": alive()}, "NetworkSettings": {"Ports": {}}, "Mounts": []}

if args[0] == "info":
    print(json.dumps({"Runtimes": {"runc": {}}, "ServerVersion": "27.0"}))
elif args[0] == "build":
    sys.stdin.buffer.read()
elif args[0] == "ps":
    print("c" * 64 if there("c" * 64) else "")
elif args[0] in ("inspect", "rm", "start", "exec", "logs", "stop"):
    made = there(args[-1])
    if made is None:
        sys.exit("Error response from daemon: No such container: " + args[-1])
    if args[0] == "inspect":
        print(json.dumps([described(made)]))
    elif args[0] == "rm":
        with open(me + ".rm", "a") as f:
            f.write(made["name"] + "\n")
        time.sleep(0.01)
        open(me + ".gone", "w").close()
        try:
            os.kill(int(open(me + ".pid").read()), signal.SIGKILL)
        except (OSError, ValueError):
            pass
    elif args[0] == "start" and "--attach" in args:
        serve(made)
    elif args[0] == "start" and os.fork() == 0:
        os.setsid()
        null = os.open(os.devnull, os.O_RDWR)
        for fd in (0, 1, 2):
            os.dup2(null, fd)
        serve(made)
"""


def mirror_of(home: Path, project="proj", run_id=RUN) -> Path:
    mirror = Path(home) / f".agent-workspaces/{project}-20261112-{run_id}"
    mirror.mkdir(parents=True, exist_ok=True)
    return mirror


def service_run(run_id: str, project: str) -> str:
    """The run's id on the services, as the driver interface names it: its RUN_ID and a digest of its project."""
    return f"{run_id}-{hashlib.sha256(project.encode()).hexdigest()[:8]}"


class Running:
    """A session of run `run_id` of `project` that runs, in HOME `home` (see the module's docstring)."""

    def __init__(self, home, env: dict, project="proj", run_id=RUN, wait=lambda sid: True):
        self.home, self.mirror, self.service_run = Path(home), mirror_of(home, project, run_id), service_run(run_id, project)
        records = self.home / STATE / "runs"
        records.mkdir(parents=True, exist_ok=True)
        (records / f"{run_id}.json").write_text(json.dumps(
            {"agent": "claude", "profile": "", "created": "20261112", "branch": f"claude-code/20261112-{run_id}",
             "project": project, "group": "", "works_on": f"claude-code/20261112-{run_id}", "role": "", "parent": "",
             "services": [self.service_run]}))
        self.held = sessions.connect(self.home / STATE / SANDBOX[1])
        pid = self.home / f"session-{run_id}.pid"
        pid.unlink(missing_ok=True)
        argv = [sys.executable, "-c", f"import os, time; open({str(pid)!r}, 'w').write(str(os.getpid())); time.sleep(600)"]
        got = self.held.start(argv=argv, cwd=str(self.home), ui="chat", run_id=run_id, key=f"{project}:{run_id}",
                              meta={"project": project, "kind": "resume", "role": "", "branch": "", "cwd": str(self.home)})
        self.id = got["session"]["id"]
        assert until(lambda: pid.exists() and pid.read_text(), 20), "the session's process never started"
        self.pid = int(pid.read_text())
        said = ask(self.home, "open_run", {"run": self.service_run, "pid": self.pid, "env": env, "agent": "claude",
                                           "plugins": [{"name": "vs-code", "sibling": False}, {"name": "pages", "sibling": False}]},
                   name=SANDBOX[1])
        assert "ok" in said, f"open_run: {said}"
        assert until(lambda: wait(self.id), 20), "the web UI server never listed the session"

    def stop(self) -> None:
        self.held.stop(self.id)
        assert until(lambda: self.held.get(self.id)["exit"] is not None, 20), "the session did not end"

    def remove(self) -> None:
        self.held.remove(self.id)


def listed(ask_json, sid: str, ended=False) -> bool:
    """Whether the web UI server's state (`ask_json("/api/state")`) has the session, ended or not."""
    found = [s for s in ask_json("/api/state")["sessions"] if s["id"] == sid]
    return bool(found) and (not ended or found[0]["exit"] is not None)

