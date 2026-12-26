"""A run's VS Code for the web UI server's acceptance tests (REQUIREMENTS.md › Web UI › VS Code): a session
of a run that runs, started on HOME's sandbox service as a driver starts one, its run open there as the
run's process opens it (so that a plugin's page server may register a container tied to it, SBX-13), its
host stages run by its job, so that its page servers may mount what their hooks were handed (SBX-42), its
mirror there; and a stand-in docker for the run's VS Code container.

    running(home, env, …)    a Running: `.id` the session's, `.mirror`; `.stop()`; `.remove()`, its run's last, as
                             another driver deletes it (SVC-53); `.service_run` the run's id on the services; `.root` the checkout
                             whose plugins it runs: `root`, else a copy of this one of its own
    listed(ask_json, id)     whether the web UI server lists the session (`ended`: as an ended one)
    DOCKER, engine(docker)   the stand-in, a program at the path `docker`, and Docker's API for it: its DOCKER_HOST. The VS Code container, the one whose program is told `--serve`, serves on the
                             WEB_SOCKET it was made with once it is started, answering each request with its head, until it is
                             removed; each call's argv in <docker>.log, its definition in <docker>.create, each time it is removed its name in <docker>.rm. Everything else, the runs' own containers
                             among it (SBX-32), is the tests' stand-in Docker's (tests/stubs/fake_docker.py), whose state is in <docker>.others
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

from support.harness import REPO, fake_engine

from acceptance.checkout import checkout
from acceptance.services import started_in, AGENT, SANDBOX, STATE, ask, close_run, executor_command, let_go, open_run, service_daemon, until
from interfaces.driver.host import records, sessions

RUN = "0a1b2c"
STILL = "still"  # the runs' agent: claude's but for its host side, which does nothing

DOCKER = r"""#!/usr/bin/env python3
import json, os, signal, socket, subprocess, sys, time
me, args = os.path.realpath(__file__), sys.argv[1:]
with open(me + ".log", "a") as f:
    f.write(json.dumps(args) + "\n")
OTHERS = [sys.executable, "%(stub)s"]
env = {**os.environ, "FAKE_DOCKER": me + ".others"}
os.makedirs(me + ".others", exist_ok=True)

def there(ref):  # the container made last, unless it was removed since
    try:
        made = json.load(open(me + ".create"))
        gone = os.stat(me + ".gone").st_mtime_ns if os.path.exists(me + ".gone") else 0
        return made if ref in ("c" * 64, made["name"]) and os.stat(me + ".create").st_mtime_ns > gone else None
    except FileNotFoundError:
        return None

def runs(pid):  # said before `start` is over, and in one step: an inspect right after it finds the container running
    with open(me + ".pid.new", "w") as f:
        f.write(str(pid))
    os.replace(me + ".pid.new", me + ".pid")

def serve(made):
    env = dict(e.split("=", 1) for e in made["Env"])
    # Where the container's directory of its socket is on the host; a socket's address has room for 107 bytes.
    place, name = os.path.split(env["WEB_SOCKET"])
    place = next((b.split(":")[0] for b in (made.get("HostConfig") or {}).get("Binds") or () if b.split(":")[1] == place), place)
    s = socket.socket(socket.AF_UNIX)
    s.bind("/proc/self/fd/%d/%s.n" % (os.open(place, os.O_RDONLY | os.O_DIRECTORY), name))
    s.listen()
    os.rename(os.path.join(place, name + ".n"), os.path.join(place, name))  # there once it listens: who waits for it connects at once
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

def ours(ref):
    if ref == "c" * 64:
        return True
    try:
        return json.load(open(me + ".create"))["name"] == ref
    except FileNotFoundError:
        return False

if args[0] == "ps":
    made, wanted = there("c" * 64), [args[i + 1].split("=", 1)[1].split("=", 1) for i, a in enumerate(args) if a == "--filter"]
    if made and all(made["Labels"].get(w[0]) == w[-1] for w in wanted):
        print("c" * 64)
    sys.exit(subprocess.run([*OTHERS, *args], env=env).returncode)
if args[0] == "inspect" and "c" * 64 in args[:-1] or not (args[0] in ("inspect", "rm", "start", "exec", "logs", "stop", "kill") and ours(args[-1])):
    rest = [a for a in args if args[0] != "inspect" or not ours(a)]
    if len(rest) == len(args) or there("c" * 64) is None:
        os.execve(sys.executable, [*OTHERS, *args], env)
    done = subprocess.run([*OTHERS, *rest], env=env, stdout=subprocess.PIPE)
    if done.returncode:
        sys.exit(done.returncode)
    print(json.dumps([described(there("c" * 64)), *json.loads(done.stdout)]))
else:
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
        runs(os.getpid())
        serve(made)
    elif args[0] == "start":
        if pid := os.fork():
            runs(pid)
            sys.exit()
        os.setsid()
        null = os.open(os.devnull, os.O_RDWR)
        for fd in (0, 1, 2):
            os.dup2(null, fd)
        serve(made)
""".replace("%(stub)s", str(REPO / "tests/stubs/fake_docker.py"))


def engine(docker) -> str:
    """Docker's API for the stand-in at the path `docker`."""
    me = os.path.realpath(docker)
    os.makedirs(f"{me}.others", exist_ok=True)

    def create(name, body):
        if (body.get("Cmd") or [""])[-1] != "--serve":
            return fake_engine.fake_docker_create(f"{me}.others", name, body)
        assert any(e.startswith("WEB_SOCKET=") for e in body["Env"])
        with open(f"{me}.create", "w") as f:
            json.dump({**body, "name": name}, f)
        return "c" * 64
    return fake_engine.serve(create, f"{me}.others")


def mirror_of(home: Path, project="proj", run_id=RUN) -> Path:
    mirror = Path(home) / f".agent-workspaces/{project}-20261112-{run_id}"
    mirror.mkdir(parents=True, exist_ok=True)
    return mirror


def service_run(run_id: str, project: str) -> str:
    """The run's id on the services, as the driver interface names it: its RUN_ID and a digest of its project."""
    return f"{run_id}-{hashlib.sha256(project.encode()).hexdigest()[:8]}"


# Its host stage, the last of them (AGT-76): the run's others are done, it says (in HOME, by the run's id).
STAGED = """import os

def register(api):
    api.on_start(lambda run: open(os.path.join(run.env["HOME"], f"staged-{run.env['RUN_ID']}"), "w").close())
"""


def still(root: Path) -> None:
    """The agent STILL among those of the checkout `root`."""
    target = root / "agents" / STILL
    if not target.exists():
        shutil.copytree(REPO / "agents/claude", target, ignore=shutil.ignore_patterns("agent.py", "tests", "__pycache__"))
        (target / "agent.py").write_text(STAGED)


class Running:
    """A session of run `run_id` of `project` that runs, in HOME `home` (see the module's docstring), with the plugins vs-code, `pages` where its
    checkout has one, and `plugins`. Without `mirror` the run has none, its host stages not run."""

    def __init__(self, home, env: dict, project="proj", run_id=RUN, wait=lambda sid: True, root=None, mirror=True,
                 plugins=()):
        self.home, self.service_run = Path(home), service_run(run_id, project)
        self.run_id, self.project, self.env = run_id, project, {**os.environ, **env, "HOME": str(home)}
        self.mirror = mirror_of(home, project, run_id) if mirror else None
        kept = self.home / STATE / "runs"
        kept.mkdir(parents=True, exist_ok=True)
        (kept / f"{run_id}.json").write_text(json.dumps(
            {"agent": "claude", "profile": "", "created": "20261112", "branch": f"claude-code/20261112-{run_id}",
             "project": project, "group": "", "works_on": f"claude-code/20261112-{run_id}", "role": "", "parent": "",
             "services": [self.service_run]}))
        self.held = sessions.connect(env=self.env)
        pid = self.home / f"session-{run_id}.pid"
        pid.unlink(missing_ok=True)
        argv = [sys.executable, "-c", f"import os, time; open({str(pid)!r}, 'w').write(str(os.getpid())); time.sleep(600)"]
        got = self.held.start(argv=argv, **started_in(self.home, self.home), ui="chat", run_id=run_id, key=f"{project}:{run_id}",
                              meta={"project": project, "kind": "resume", "role": "", "branch": "", "cwd": str(self.home)})
        self.id = got["session"]["id"]
        assert until(lambda: pid.exists() and pid.read_text(), 20), "the session's process never started"
        self.pid = int(pid.read_text())
        # The run open as its process opens it, with its executor (JOB-02), of the checkout `root`, whose plugins its page
        # commands and servers are (SBX-22, SBX-23); its job loads its agent and plugins and waits for a `go`.
        self.root = Path(root) if root is not None else checkout(self.home / f"checkout-{run_id}").root
        still(self.root)
        enabled = [*plugins, "vs-code", "pages"]
        env = {**env, "RUN_ID": run_id, "RUN_DATE": "20261112", "AGENT": STILL, "ENABLED_PLUGINS": " ".join(enabled), "RESUME": "0",
               "REPO_URL": f"https://github.com/o/{project}.git", "WORKSPACE_MIRRORS": f"{self.home}/.agent-workspaces",
               "PROJECT_CONFIG_JSON": json.dumps({"plugins": {name: {"enabled": True} for name in enabled}})}
        if mirror:  # the agent service, which the host stages tell what the agent's home hook handed
            service_daemon(self.home, AGENT, env)
            assert "ok" in (said := open_run(self.home, self.service_run, env, AGENT[1])), f"open_run: {said}"
        said = open_run(self.home, self.service_run, env, SANDBOX[1], agent=STILL, session=self.id, executor=executor_command(self.root),
                        plugins=[{"name": name, "sibling": False} for name in enabled])
        assert "ok" in said, f"open_run: {said}"
        if mirror:  # its host stages (vs-code's hook asks for the mirror, MIR-08), done once the agent's, the last, has said so
            staged = self.home / f"staged-{run_id}"
            staged.unlink(missing_ok=True)
            assert "ok" in (said := ask(self.home, "go", {"run": self.service_run}, None, SANDBOX[1])), f"go: {said}"
            assert until(staged.exists, 60, 0.05), "the run's host stages were not run"
        assert until(lambda: wait(self.id), 20), "the web UI server never listed the session"

    def let_go(self) -> None:
        """The run's process gone: its hold on the run ended."""
        let_go(self.home, self.service_run, SANDBOX[1])

    def stop(self) -> None:
        self.held.stop(self.id)
        assert until(lambda: self.held.get(self.id)["exit"] is not None, 20), "the session did not end"
        assert "ok" in close_run(self.home, self.service_run, SANDBOX[1])  # as the run's process does as it ends

    def remove(self) -> None:
        self.held.remove(self.id)
        failed = records.delete_run(self.env, self.run_id, self.project)
        assert failed == [], f"SVC-53: the run was not deleted for good: {failed}"


def listed(ask_json, sid: str, ended=False) -> bool:
    """Whether the web UI server's state (`ask_json("/api/state")`) has the session, ended or not."""
    found = [s for s in ask_json("/api/state")["sessions"] if s["id"] == sid]
    return bool(found) and (not ended or found[0]["exit"] is not None)

