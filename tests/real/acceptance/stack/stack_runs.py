"""Runs on the services' stack of a host of the test's own (stack_host.py), started as every driver starts them, for the tests of a run's own containers (REQUIREMENTS.md › The sandbox service: SBX-32 to
SBX-35; › The runs' networks; ARCHITECTURE.md › What a run's containers are handed). All of it is real, the services, Docker, the host image and the run's process, but the agent's
image: a small one whose program does nothing and ends with SIGTERM; the project's agent is claude, with a token.

    lay_out(host)               before install.sh: that image's recipe, the plugin `probe` (PROBE), the checkout committed, and in SETTINGS what NAME is to have entered, which the first install.sh's `.up_first()` enters
    project(host, name, …)      a project of that name; `plugins` beside the probe
    roles(host)                 the roles CODER, a project's run's, LEAD, which orchestrates the group with the orchestrator plugin, and HELPER, which has the plugin and orchestrates nothing (ORC-222, ORC-223)
    Runs(host)                  what a driver does, with the driver interface, in a driver's container (stack_host.as_a_driver):
      .start(run=None, …)       a chat session of a new run: a Session; `ui="terminal"`; `resume=True` the run `run` again; `env` what the driver's environment has besides; `project`; `role`, a chat's
      .refused(**env)           why the driver interface starts none
      .sessions()               {id: its summary}; .end() every session the test started, ended and deleted, and nothing of them left
    Session                     .id, .run (its RUN_ID), .own, .executor, .agent: its containers' names (SBX-32)
      .up()                     once its agent's container runs
      .get(), .said()           its summary; what it printed so far
      .stop(), .over(within)    asked to stop, as a driver does; once it has ended: its summary
      .probe()                  what the plugin's hook found: {"env", "files": {path: text}, "uid", …}
      .left()                   how often its `on_exit` hook ran, by the plugin's own entries
    ended(host, session)        what is there still of a session that is over
    mounted(host, container)  what it has mounted: {where in it: what the sandbox calls the source, in the stack's volume}
    asked(host, service, op, …) what a service answers a driver's request
    inside(host, container, code, *args)   a Python program in a running container, as its user: what it prints, as JSON"""
from __future__ import annotations

import json
import re
import secrets
import shlex

from acceptance.stack_host import NAME, SETTINGS, STATE, as_a_driver, kept, of_itself, places

GROUP, PROJECT, TOKEN = "g", "p", "of-the-agents-login"
CODER, LEAD, HELPER = "coder", "lead", "helper"
RECIPE = 'FROM python:3.13-alpine\nENTRYPOINT ["python3", "-u", "-c", "import signal, sys, time; signal.signal(signal.SIGTERM, lambda *_: sys.exit(0)); print(\'the agent runs\'); [time.sleep(3600) for _ in iter(int, 1)]"]\n'
PLUGIN = {"name": "probe", "title": "probe", "scope": "project", "priority": 50, "settings": [{"key": "host", "env": "PROBE_HOST", "type": "string", "label": "host", "description": "host"}]}
PROBE = r'''
import glob, json, os, time

def register(api):
    api.on_start(start)
    api.on_exit(left)

def start(run):
    seen = {}
    for name, value in run.env.items():
        below = [os.path.join(at, f) for at, _, files in os.walk(value) for f in files] if value.startswith("/tmp/plan") and os.path.isdir(value) else []
        for path in below or (glob.glob(value) if value.startswith("/") else ()):
            if os.path.isfile(path) and os.path.getsize(path) < 1 << 16:
                seen[path] = open(path, errors="replace").read()
    said = {"env": dict(run.env), "own": dict(os.environ), "files": seen, "uid": os.getuid(), "pid": os.getpid()}
    with open("/tmp/probe.new", "w") as f:
        json.dump(said, f)
    os.replace("/tmp/probe.new", "/tmp/probe-" + run.env["RUN_ID"] + ".json")

def left(run):
    run.data.append("run", "left", "the exit hook of " + run.env["RUN_ID"])
'''
DRIVER = r'''
import json, os, sys
checkout, asked = sys.argv[1], json.loads(sys.argv[2])
sys.path.insert(0, checkout + "/src")
from interfaces.driver.host import sessions
os.environ.update(asked.get("env") or {})
held, what = sessions.connect(), asked["what"]
try:
    if what == "start" and asked["ui"] == "chat":
        said = held.run(asked["project"], "resume" if asked["resume"] else "run", asked["run"], role=asked.get("role") or "", group=asked.get("group", ""))["session"]
    elif what == "start":
        said = held.terminal(["--project", asked["project"], "--resume" if asked["resume"] else "--run-id", asked["run"]], project=asked["project"], run_id=asked["run"],
                             kind="resume" if asked["resume"] else "run", size=[24, 80])["session"]
    elif what == "list":
        said = held.list()
    elif what == "snapshot":
        said = held.snapshot(asked["id"])
    else:
        said = getattr(held, what)(*asked["args"])
    print(json.dumps({"ok": said}))
except (ValueError, sessions.Failed, sessions.NotFound, sessions.Conflict) as e:
    print(json.dumps({"error": str(e), "kind": type(e).__name__}))
'''


def lay_out(host, before: bool = False) -> None:
    """`before`: for the version before the stack (migrating.py), which copies the agent's home from NAME's unless this machine's settings say otherwise, a key that the script leaves out (MIG-17)."""
    place = shlex.quote(host.checkout)
    host.sh(f"cat >{place}/Dockerfile", user=NAME, input=RECIPE)
    host.sh(f"mkdir -p {place}/plugins/probe && cat >{place}/plugins/probe/plugin.py", user=NAME, input=PROBE)
    host.sh(f"cat >{place}/plugins/probe/plugin.json", user=NAME, input=json.dumps(PLUGIN))
    host.committed("a small image of the agent's, and a plugin")
    settings = SETTINGS
    host.sh(f"mkdir -p {settings}/projects && cat >{settings}/settings.json", user=NAME, input=json.dumps({
        "groups": [GROUP], "agents": {"claude": {**({"homeMount": False} if before else {}), "profiles": [{"name": "main", "auth": "tok", "agentVersion": "1.2.3"}]}}}))
    host.sh(f"mkdir -p {settings}/groups && cat >{settings}/groups/{GROUP}.json", user=NAME, input=json.dumps({"agentProfile": "main"}))
    host.sh(f"umask 077 && cat >{settings}/auth.json", user=NAME, input=json.dumps({"tok": {"type": "claude-token", "token": TOKEN}}))
    project(host, PROJECT)


def project(host, name: str, plugins: dict | None = None, **more) -> None:
    host.sh(f"cat >{SETTINGS}/projects/{name}.json", user=NAME, input=json.dumps({
        "group": GROUP, "repo": "https://github.com/o/widget.git", "plugins": {"probe": {"enabled": True}, **(plugins or {})}, **more}))
    host.enter()


def roles(host) -> None:
    plugin = {"plugins": {"orchestrator": {"enabled": True}}}
    host.sh(f"cat >{SETTINGS}/roles.json", user=NAME, input=json.dumps({
        CODER: {}, LEAD: {"groupSettings": {GROUP: {"orchestrates": True, **plugin}}}, HELPER: {"groupSettings": {GROUP: plugin}}}))
    host.enter()


ASKED = """import json, sys
sys.path.insert(0, sys.argv[1] + "/src")
from interfaces.service.host.client import Client, Error
try:
    print(json.dumps({"ok": Client(sys.argv[2], timeout=120.0).call(sys.argv[3], **json.loads(sys.argv[4]))}))
except Error as e:
    print(json.dumps({"error": {"kind": e.kind, "message": e.message}}))
"""


def asked(host, service: str, op: str, /, **args) -> dict:
    """What a service answers a driver's one request: {"ok": …} or {"error": {kind, message}} (the forms: acceptance/entered.py)."""
    done = as_a_driver(host, ASKED, service, op, json.dumps(args))
    assert done.status == 0, f"a driver's process ended with status {done.status}: {done.said[-2000:]}"
    return json.loads(done.said.splitlines()[-1])


def inside(host, container: str, code: str, *args):
    done = host.run(shlex.join(["docker", "exec", "-i", container, "python3", "-I", "-", *map(str, args)]), input=code)
    assert done.status == 0, f"in {container}: exit status {done.status}: {done.said[-1500:]}"
    return json.loads(done.said)


class Session:
    def __init__(self, runs, summary: dict):
        self.runs, self.host, self.id, self.run = runs, runs.host, summary["id"], summary["run_id"]
        self.own, self.executor, self.agent = f"claude-sandbox-run-{self.id}", f"claude-sandbox-executor-{self.id}", f"sandbox-{self.run}"

    def get(self) -> dict:
        return self.runs.ask("get", args=[self.id])["ok"]

    def said(self) -> str:
        return json.dumps(self.runs.ask("snapshot", id=self.id).get("ok"), ensure_ascii=False)

    def up(self, within: float = 120) -> "Session":
        runs = lambda: self.host.run(f"docker inspect --format '{{{{.State.Running}}}}' {self.agent}").said.strip() == "true"  # noqa: E731
        assert self.host.until(lambda: runs() or self.get()["exit"] is not None, within) and runs(), f"the run's agent's container does not run: {self.get()}\n{self.said()[-2500:]}"
        return self

    def stop(self) -> None:
        self.runs.ask("stop", args=[self.id])

    def over(self, within: float = 90) -> dict:
        assert self.host.until(lambda: self.get()["exit"] is not None, within), f"the session goes on: {self.get()}\n{self.said()[-2500:]}"
        return self.get()

    def probe(self) -> dict:
        return inside(self.host, self.executor, f"print(open('/tmp/probe-{self.run}.json').read())")

    def left(self) -> int:
        return int(self.host.sh(f"grep -rhoa 'the exit hook of {self.run}' {kept(STATE)}/plugin-data 2>/dev/null | wc -l"))


class Runs:
    def __init__(self, host):
        self.host, self.started = host, []

    def ask(self, what: str, **asked) -> dict:
        done = as_a_driver(self.host, DRIVER, json.dumps({"what": what, **asked}))
        assert done.status == 0, f"a driver's process ended with status {done.status}: {done.said[-3000:]}"
        return json.loads(done.said.splitlines()[-1])

    def asked(self, run=None, resume: bool = False, ui: str = "chat", project: str = PROJECT, env: dict | None = None, role: str = "") -> dict:
        return self.ask("start", run=run or secrets.token_hex(3), resume=resume, ui=ui, project=project, env=env, role=role)

    def start(self, run=None, **how) -> Session:
        said = self.asked(run, **how)
        assert "ok" in said, f"the driver interface starts no run: {said}"
        self.started.append(Session(self, said["ok"]))
        return self.started[-1]

    def refused(self, **env) -> str:
        said = self.asked(env=env)
        if "ok" in said:  # not refused: it is not to stand in the way of what comes next
            one = Session(self, said["ok"])
            one.stop(), one.over()
            self.ask("remove", args=[one.id])
        assert "error" in said, f"a run was started with {env}"
        return said["error"]

    def group(self, role: str, run: str | None = None) -> Session:
        """A chat session of a new run of the group's, of no project, as `role`."""
        said = self.ask("start", run=run or secrets.token_hex(3), resume=False, ui="chat", project="", env=None, role=role, group=GROUP)
        assert "ok" in said, f"the driver interface starts no run of the group's: {said}"
        self.started.append(Session(self, said["ok"]))
        return self.started[-1]

    def sessions(self) -> dict:
        said = self.ask("list")
        assert "ok" in said, f"SVC-08: the sandbox service does not say its sessions: {said}"
        return {s["id"]: s for s in said["ok"]}

    def end(self) -> None:
        for s in self.started:
            if s.id in self.sessions():
                s.stop()
        for s in self.started:
            if s.id in self.sessions():
                self.host.until(lambda: s.get()["exit"] is not None, 90)  # noqa: B023
                self.ask("remove", args=[s.id])
        self.started = []


def ended(host, s, but=()) -> list[str]:
    """What is there still of a session that is over, by its id or its run's: containers, networks and secrets (SBX-33, NET-07); `but`: containers that are another session's."""
    found = [n for n in names(host) if n in (s.own, s.executor, s.agent) and n not in but]
    found += [n["Name"] for n in networks(host) if (n["Labels"] or {}).get("claude-sandbox.session") == s.id]
    return found + host.sh(f"find {kept(STATE)}/sessions {kept(STATE)}/credentials -path '*{s.id}-run*' -o -path '*{s.id}-executor*' 2>/dev/null; true").split()


def names(host, *more: str) -> list[str]:
    """Every container there is, running or not, by its name."""
    return sorted(host.docker("ps", "--all", "--format", "{{.Names}}", *more).split())


def container(host, name: str) -> dict:
    """Docker's own word on it; the test fails, saying which there are, where there is none."""
    done = host.run(f"docker inspect --type container {shlex.quote(name)}")
    assert done.status == 0, f"SBX-32: there is no container {name}: there are {names(host)}"
    return json.loads(done.said)[0]


def mounted(host, name: str) -> dict:
    """{where in the running container: what the sandbox calls its source, a path of the stack's volume (stack_host.places), or else Docker's word on it}; Docker itself is told a place of root's."""
    found = {m["Destination"]: f"{m['Type']} {m['Source']}" for m in container(host, name)["Mounts"] if m["Type"] != "tmpfs" and not of_itself(m["Destination"])}
    its = json.loads(host.python("import json, os, sys\nprint(json.dumps({at: '%d:%d' % (os.stat(sys.argv[1] + at).st_dev, os.stat(sys.argv[1] + at).st_ino) for at in sys.argv[2:]}))",
                                 f"/proc/{container(host, name)['State']['Pid']}/root", *found, user="root"))
    known = places(host)
    return {at: known.get(its[at], source) for at, source in found.items()}


def networks(host, *labels: str) -> list[dict]:
    """Every network of the sandbox's, or those with these labels (`name=value`)."""
    found = host.docker("network", "ls", "--quiet", "--no-trunc", *[x for label in labels or ("claude-sandbox.owner",) for x in ("--filter", f"label={label}")]).split()
    return json.loads(host.sh(f"docker network inspect {' '.join(found)} 2>/dev/null; true")) if found else []  # but one that went meanwhile


def secret_of(host, name: str) -> dict:
    """What the container has mounted at /run/claude-sandbox: {file: its text}, as its own process reads it."""
    return inside(host, name, "import json, os\nat = '/run/claude-sandbox/'\nprint(json.dumps({n: open(at + n, errors='replace').read() for n in sorted(os.listdir(at)) if os.path.isfile(at + n)}))")


def token_of(text: str) -> list[str]:
    """The identities of the tokens in a text."""
    return re.findall(r"\b((?:driver|executor|holder|container|sibling|plugin:[\w-]+|agent:[\w-]+)(?:@[\w-]+)?)\.[0-9a-f]{64}\b", text)
