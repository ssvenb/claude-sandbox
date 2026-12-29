"""A run whose plugins have page servers, for the web UI server's acceptance tests: a session
of a run that runs, started on HOME's sandbox service as a driver starts one, its run open there as the
run's process opens it (so that a plugin's page server may register a container tied to it, SBX-13), its
host stages run by its job, so that its page servers may mount what their hooks were handed (SBX-42), its
mirror there; and a stand-in docker for the container of a run's editor, a page server's.

    running(home, env, …)    a Running: `.id` the session's, `.mirror`; `.stop()`; `.remove()`, its run's last, as
                             another driver deletes it (SVC-53); `.service_run` the run's id on the services; `.root` the checkout
                             whose plugins it runs: `root`, else a copy of this one of its own
    reached_at(running, plugin)   where the sandbox service says a driver reaches the page server of the run's plugin `plugin`: {"host", "port", "secret"} (SBX-23)
    listed(ask_json, id)     whether the web UI server lists the session (`ended`: as an ended one)
    DOCKER, engine(docker)   the stand-in, a program at the path `docker`, and Docker's API for it: its DOCKER_HOST. The editor's container, the one whose program is told `--serve`, is a real one of this machine's
                             Docker (real_docker.needed()), since the plugin's own program in it, which it was made with, is what guards its port: of a small image in which `code` is a stand-in that
                             answers each request with its head (acceptance/vscode_code.py), under a name of its own, on Docker's shared bridge in place of its network (how that one is: test_tied_containers.py,
                             test_run_networks.py, and the stack's tests for all of it as it is); until it is removed. Each call's argv in <docker>.log, its definition in <docker>.create, the real
                             container's ID in <docker>.real, each time it is removed its name in <docker>.rm. Everything else, the runs' own containers
                             among it (SBX-32), is the tests' stand-in Docker's (tests/stubs/fake_docker.py), whose state is in <docker>.others
    code_got(docker)         what `code` in the container was asked: [{"method", "path", "secret", "cookie"}]
"""
from __future__ import annotations

import atexit
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from support.harness import REPO, fake_engine
from support.standins import AGENTS, AN_AGENT, default_agent

from acceptance import real_docker, vscode_code
from acceptance.guard import LABEL as BY_LABEL
from acceptance.services import GUARD
from acceptance.checkout import checkout
from acceptance.services import started_in, AGENT, SANDBOX, STATE, ask, close_run, executor_command, let_go, open_run, service_daemon, until
from interfaces.driver.host import records, sessions

RUN = "0a1b2c"
STILL = "still"  # the runs' agent: the stand-in's but for its host side, which does nothing

LABEL = "claude-sandbox-test-vscode"  # of the real containers, with the process ID of the tests that had them made

DOCKER = r"""#!/usr/bin/env python3
import json, os, subprocess, sys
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

def real(*words, **how):  # this machine's Docker
    env = {k: v for k, v in os.environ.items() if k not in ("DOCKER_HOST", "DOCKER_CONTEXT")}
    return subprocess.run(["%(docker)s" or "docker", *words], env=env, **how)

def container():  # the real one's ID, None before it is started
    try:
        return open(me + ".real").read()
    except FileNotFoundError:
        return None

def start(made):
    host, code = made["HostConfig"], me + ".code"
    with open(code, "w") as f:
        f.write(%(code)r)
    os.chmod(code, 0o755)
    entry, words = made.get("Entrypoint") or [], []
    for flag, values in (("--env", ["VSCODE_COMMIT=0", *(made.get("Env") or [])]), ("--volume", [*(host.get("Binds") or []), code + ":/usr/local/bin/code:ro"]), ("--user", [made["User"]] if made.get("User") else []),
                         ("--workdir", [made["WorkingDir"]] if made.get("WorkingDir") else []), ("--cap-drop", host.get("CapDrop") or []), ("--security-opt", host.get("SecurityOpt") or []), ("--entrypoint", entry[:1])):
        words += [w for v in values for w in (flag, v)]
    done = real("run", "--detach", "--init", "--label", "%(label)s=%(pid)s", *words, "%(base)s", *entry[1:], *(made.get("Cmd") or []), stdout=subprocess.PIPE, text=True)
    if done.returncode:
        sys.exit(done.returncode)
    with open(me + ".real.new", "w") as f:
        f.write(done.stdout.strip())
    os.replace(me + ".real.new", me + ".real")

def described(made):
    found = json.loads(real("inspect", container(), stdout=subprocess.PIPE, text=True).stdout or "[]") if container() else []
    state = found[0]["State"] if found else {"Status": "exited" if container() else "created", "Running": False, "ExitCode": 0}
    on, address = made["HostConfig"].get("NetworkMode") or "none", found[0]["NetworkSettings"]["Networks"]["bridge"]["IPAddress"] if found else ""
    return {"Id": "c" * 64, "Name": "/" + made["name"], "Image": made["Image"], "Config": {"Tty": False, "Labels": made["Labels"]},
            "State": state, "NetworkSettings": {"Ports": {}, "Networks": {} if on == "none" else {on: {"IPAddress": address}}}, "Mounts": []}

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
        open(me + ".gone", "w").close()
        if container():
            real("rm", "--force", "--volumes", container(), stdout=subprocess.DEVNULL)
            os.unlink(me + ".real")
    elif args[0] == "start":
        start(made)
    elif args[0] in ("logs", "kill", "stop") and container():
        sys.exit(real(*args[:-1], container()).returncode)
"""
for _name, _value in {"%(stub)s": str(REPO / "tests/stubs/fake_docker.py"), "%(docker)s": shutil.which("docker") or "", "%(code)r": repr(vscode_code.CODE), "%(label)s": LABEL, "%(pid)s": str(os.getpid()),
                      "%(base)s": vscode_code.BASE}.items():
    DOCKER = DOCKER.replace(_name, _value)


def cleared() -> None:
    """The real containers of this process's tests, which has ended with them, and of one that is no more (killed)."""
    for cid, pid in (line.split() for line in real_docker.docker("ps", "--all", "--filter", f"label={LABEL}", "--format", "{{.ID}} {{.Label \"" + LABEL + "\"}}", check=False).splitlines()):
        if int(pid) == os.getpid() or not Path(f"/proc/{pid}").exists():
            real_docker.docker("rm", "--force", "--volumes", cid, check=False)


if shutil.which("docker"):
    atexit.register(cleared)
    GUARD.holds(BY_LABEL, f"{LABEL}={os.getpid()}")  # and at once where it is killed


def code_got(docker) -> list[dict]:
    cid = Path(f"{docker}.real").read_text()
    said = subprocess.run([shutil.which("docker"), "exec", cid, "cat", vscode_code.LOG], capture_output=True, text=True, env={k: v for k, v in os.environ.items() if k not in ("DOCKER_HOST", "DOCKER_CONTEXT")})
    assert said.returncode == 0 or "No such file" in said.stderr, said.stderr
    return [json.loads(line) for line in said.stdout.splitlines()]


def engine(docker) -> str:
    """Docker's API for the stand-in at the path `docker`."""
    me = os.path.realpath(docker)
    os.makedirs(f"{me}.others", exist_ok=True)

    def create(name, body):
        if (body.get("Cmd") or [""])[-1] != "--serve":
            return fake_engine.fake_docker_create(f"{me}.others", name, body)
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
        shutil.copytree(AGENTS / AN_AGENT, target, ignore=shutil.ignore_patterns("agent.py", "tests", "__pycache__"))
        (target / "agent.py").write_text(STAGED)


def serving(root: Path) -> list[str]:
    """The plugins of the checkout `root` that have a page server (PLG-32)."""
    return sorted(f.parent.name for f in (root / "plugins").glob("*/plugin.py") if "api.server(" in f.read_text())


class Running:
    """A session of run `run_id` of `project` that runs, in HOME `home` (see the module's docstring), with the plugins of its
    checkout that have a page server, and `plugins`. Without `mirror` the run has none, its host stages not run."""

    def __init__(self, home, env: dict, project="proj", run_id=RUN, wait=lambda sid: True, root=None, mirror=True,
                 plugins=()):
        self.home, self.service_run = Path(home), service_run(run_id, project)
        self.run_id, self.project, self.env = run_id, project, {**os.environ, **env, "HOME": str(home)}
        self.mirror = mirror_of(home, project, run_id) if mirror else None
        kept = self.home / STATE / "runs"
        kept.mkdir(parents=True, exist_ok=True)
        (kept / f"{run_id}.json").write_text(json.dumps(
            {"agent": default_agent(), "profile": "", "created": "20261112", "branch": f"an-agent/20261112-{run_id}",
             "project": project, "group": "", "works_on": f"an-agent/20261112-{run_id}", "role": "", "parent": "",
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
        enabled = [*plugins, *serving(self.root)]
        env = {**env, "RUN_ID": run_id, "RUN_DATE": "20261112", "AGENT": STILL, "ENABLED_PLUGINS": " ".join(enabled), "RESUME": "0",
               "REPO_URL": f"https://github.com/o/{project}.git", "WORKSPACE_MIRRORS": f"{self.home}/.agent-workspaces",
               "PROJECT_CONFIG_JSON": json.dumps({"plugins": {name: {"enabled": True} for name in enabled}})}
        if mirror:  # the agent service, which the host stages tell what the agent's home hook handed
            service_daemon(self.home, AGENT, env)
            assert "ok" in (said := open_run(self.home, self.service_run, env, AGENT[1])), f"open_run: {said}"
        said = open_run(self.home, self.service_run, env, SANDBOX[1], agent=STILL, session=self.id, executor=executor_command(self.root),
                        plugins=[{"name": name, "sibling": False} for name in enabled])
        assert "ok" in said, f"open_run: {said}"
        if mirror:  # its host stages (a page server's hook asks for the mirror, MIR-08), done once the agent's, the last, has said so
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



def reached_at(running: Running, plugin: str) -> dict:
    said = ask(running.home, "page_server", {"run": running.service_run, "plugin": plugin}, None, SANDBOX[1])
    assert set(said) == {"ok"} and set(said["ok"]) == {"host", "port", "secret"}, f"SBX-23: page_server answers {said}"
    return said["ok"]
