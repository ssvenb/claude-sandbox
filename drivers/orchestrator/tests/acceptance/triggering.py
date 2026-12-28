"""Fixtures and helpers of the acceptance tests of REQUIREMENTS.md › Plugins › orchestrator › Event
triggers (ORC-269..ORC-276) and SECURITY.md (ORC-283, ORC-111), test_triggers_*.py (conftest.py
hands them their fixtures `hub` and `lead`): the orchestrator driver delivering the events the polling service sends it to the
live sessions on the event's branch, as each session's role's `triggers` in `roles.json` say.

The whole way, with no orchestrator run open at all (ORC-271): HOME's sandbox service (the session
daemon, tests/stubs/chat_run.py standing in for each run), HOME's polling service (a stand-in job's,
acceptance/polling.py: the plugins are tested on their own) whose source `a-plugin/pulls` of project app has an
events function answering what the test has it emit, and HOME's delegation service and orchestrator
driver (drivers/orchestrator), each a process of its own. Sessions are started as the web UI starts them
(`held.run`), each run's record (SET-82) written as run.sh writes it when the run is created. What a
session is sent is what its conversation on the sandbox service shows: the `user` messages after its
task; the orchestrator driver's log, its standard error.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from support.harness import REPO

from acceptance.delegation_service import Delegating, entering, reaching, run_env
from acceptance.planning import Planner
from acceptance.polling import Served
from acceptance.services import host_environment, SANDBOX, STATE, alive, prepare, service_daemon  # noqa: F401  alive: for the tests
from interfaces.driver.host import sessions
from interfaces.driver.host.config import default_agent
from acceptance.services import needs_services

STUB = REPO / "tests/stubs/chat_run.py"
MCP = REPO / "plugins/orchestrator/bin/orchestrator-mcp"
LEAD = "abc123"  # an orchestrator's run, where a test opens one
TASK = "look around"  # every session's first message: a turn that ends idle
DEFAULT = ":default:"  # hub.start's target: the record's mark of the repo's default branch (SET-88); no branch's name

PASSED, FAILED, APPROVED, PUSHED = "a-plugin.pr.ci-passed", "a-plugin.pr.ci-failed", "a-plugin.pr.approved", "a-plugin.pr.pushed"
OPAQUE = "made.up/Évent ✓"  # a name of no plugin's meaning (ORC-276)
# Every event name app's source may emit, declared in its catalog from the start (POLL-42: an undeclared one is never sent).
DECLARED = [PASSED, FAILED, APPROVED, PUSHED, "a-plugin.pr", "A-PLUGIN.PR.CI-PASSED", OPAQUE]


def event(name=PASSED, branch="fix/x", **fields):
    """An event of PLG-69's shape: a pull request's (number 7) on `branch`, head commit c0ffee, unless `fields` say otherwise."""
    return {"name": name, "branch": branch, "fields": {"number": 7, "head": "c0ffee", **fields}}


def trig(name, message):
    return {"event": name, "message": message}


@pytest.fixture
def hub(tmp_path, short_tmp, monkeypatch, request, docker_env):
    """`hub.roles(roles)`: roles.json; `hub.start(run_id, role, branch=…, project=…, task=…)`: a session
    of a new run (its record written first, as run.sh writes it); `hub.fire(events, until)`: app's
    source emitting `events` on each call, called again every second until `until()` holds;
    `hub.sent(sid)`: what the session was sent after its task; `hub.restart()`: the delegation
    service and the orchestrator driver started anew (`hub.service`, a Delegating); `hub.err()`: the
    driver's log so far; `hub.served`: the polling service; `hub.enter()`: what the test wrote into `hub.settings` entered (entered.py)."""
    needs_services()
    settings = tmp_path / "settings"
    (settings / "projects").mkdir(parents=True)
    (settings / "groups").mkdir()
    for name in ("app", "blog", "shop"):
        (settings / f"projects/{name}.json").write_text(json.dumps({"group": "work"}))
    (settings / "groups/work.json").write_text("{}")
    (settings / "settings.json").write_text(json.dumps({"groups": ["work"]}))
    (settings / "roles.json").write_text("{}")
    home = short_tmp / "home"
    for name, value in docker_env.items():  # the services' Docker, in whose containers the runs' processes are (SBX-32)
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("PATH", f"{docker_env['PATH'].split(':')[0]}:{Path(sys.executable).parent}:/usr/bin:/bin")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("SANDBOX_SETTINGS_DIR", str(settings))
    for name in ("XDG_STATE_HOME", "SANDBOX_DELEGATION_DIR", "PROJECT_CONFIG_FILE", "RUN_ID", "RUN_DATE", "RESUME"):
        monkeypatch.delenv(name, raising=False)
    host_environment(home, os.environ)
    prepare(home, dict(os.environ))  # the service key (SVC-29)
    executors = [Planner(home)]  # the stack's executor for the runs' plans (USR-02) and the settings (USR-19); for the polling service `served` has another
    request.addfinalizer(lambda: executors[-1].stop())
    daemon = service_daemon(home, SANDBOX, {**os.environ, "STUB_BOOT": "0.01", "STUB_DIR": str(tmp_path)}, executor=False)  # what the stand-in run goes by is in its container's environment
    if daemon is not None:
        request.addfinalizer(daemon.stop)
    enter = entering(home, settings, request)
    (tmp_path / "poll").mkdir()
    served = Served(tmp_path / "poll", monkeypatch, dict(os.environ))
    request.addfinalizer(served.stop)
    world = served.world
    world.project("app", sources=(("a-plugin", "pulls", 3600),))
    world.emits("app", "a-plugin", "pulls", events=[], declared=DECLARED)
    world.project("blog", sources=(("a-plugin", "pulls", 5),))  # polled every 5 s once asked: its wants seen (ORC-111)
    world.project("shop", sources=(("a-plugin", "pulls", 5),))
    held = sessions.connect()
    env = {**os.environ, "STUB_BOOT": "0.01", "STUB_DIR": str(tmp_path)}

    class Hub:
        pass
    h = Hub()
    h.held, h.served, h.world, h.env, h.settings, h.home = held, served, world, env, settings, home
    h.service = Delegating(home, command=[sys.executable, str(STUB)])

    def cleanup():
        h.service.stop()
        try:
            for s in held.list():
                held.remove(s["id"])
        except Exception:  # noqa: BLE001 - HOME's sandbox service, gone before
            pass
    request.addfinalizer(cleanup)

    def roles(given, lays=False):
        """`given` is what the user has of roles; with `lays`, though no save takes it (USR-19)."""
        (settings / "roles.json").write_text(json.dumps(given))
        enter(lays)
    h.roles, h.enter = roles, enter

    def record_file(run_id):
        return home / STATE / "runs" / f"{run_id}.json"  # where the sandbox service keeps it (SVC-10, SBX-17)
    h.record_file = record_file

    def start(run_id, role="coder", branch="fix/x", project="app", task=TASK, parent="", target=None, group=""):
        """A session of a new run `run_id`, idle after its task: its summary. Its record, as run.sh
        keeps it when it creates the run (SET-78, SET-82), works on `branch`, else its own branch; its
        target (SET-88): `"target": <target>` for a name, `"target_default": true` for DEFAULT, none
        for None (a record created before SET-88). With `group`, that group's run on `project`, as an orchestrating
        role's is (ORC-231; as a project's run it is refused, ORC-157)."""
        own = f"an-agent/20261221-{run_id}"
        path = record_file(run_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        aimed = {} if target is None else {"target_default": True} if target == DEFAULT else {"target": target}
        path.write_text(json.dumps({"agent": default_agent(), "profile": "", "created": "20261221", "branch": own,
                                    "project": project, "group": group, "works_on": branch or own, "role": role,
                                    "parent": parent, "started": "2026-12-21T10:00:00Z", **aimed}))
        s = held.run(project, "run", run_id, role=role, branch=branch, task=task, env=env, parent=parent, group=group)["session"]
        h.until(lambda: held.get(s["id"])["status"] == "idle", 30)
        return s
    h.start = start

    def resume(run_id, role="coder", branch="fix/x", project="app", group=""):
        s = held.run(project, "resume", run_id, role=role, branch=branch, env=env, group=group)["session"]
        h.until(lambda: held.get(s["id"])["status"] == "idle", 30)
        return s
    h.resume = resume

    def end(sid):
        held.stop(sid)
        h.until(lambda: held.get(sid)["exit"] is not None, 30)
    h.end = end

    def sent(sid):
        """The user messages of session `sid` after its task, in order: what it was sent."""
        events = held.snapshot(sid).get("events") or []
        texts = [e.get("text", "") for e in events if e.get("type") == "user"]
        return [t for t in texts if t != TASK and t != "What was said before the resume"]
    h.sent = sent

    def until(check, within=30.0):
        end_ = time.monotonic() + within
        while time.monotonic() < end_:
            if check():
                return True
            time.sleep(0.1)
        return bool(check())
    h.until = until

    def fire(events, until_=None, within=40.0, project="app"):
        """App's source answering with an events function that returns `events` on each call, called
        again every second (a refresh, as a client asks it) until `until_()` holds; whether it did. With
        no `until_`, called three times, a second apart."""
        world.emits(project, "a-plugin", "pulls", events=events, declared=DECLARED)
        client = served.client()
        end_ = time.monotonic() + (within if until_ else 3)
        while time.monotonic() < end_:
            try:
                client.refresh(project)
            except Exception:  # noqa: BLE001 - a polling service restarted meanwhile: asked again
                client = served.client()
            if until_ and until_():
                return True
            time.sleep(1)
        return bool(until_ and until_())
    h.fire = fire

    def restart():
        """The delegation service and the orchestrator driver stopped and started again, in the same HOME."""
        h.service.restart()
    h.restart = restart

    h.err = h.service.orchestrator.said
    yield h


def has(sent, marker):
    return [t for t in sent if marker in t]


def worker_pids(world, project):
    lines = world.log.read_text().splitlines() if world.log.exists() else []
    return [int(line.split()[5]) for line in lines if line.startswith(f"worker {project} a-plugin pulls ")]


def note_of(text):
    """The message's closing line (ORC-283)."""
    return [line for line in text.splitlines() if line.strip()][-1]


class Agent:
    """An orchestrator's agent: its MCP server in its run's container."""

    def __init__(self, container):
        self.container = container  # its token's file is there as long as this is
        self.proc = subprocess.Popen([sys.executable, str(MCP)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                     env=container.env())
        self.calls, self.reached = iter(range(1, 10**6)), False

    def send(self, name, **arguments):
        mine = next(self.calls)
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": mine, "method": "tools/call",
                                          "params": {"name": name, "arguments": arguments}}) + "\n")
        self.proc.stdin.flush()
        return mine

    def receive(self, mine):
        while (reply := json.loads(self.proc.stdout.readline()))["id"] != mine:
            pass
        result = reply["result"]
        text = result["content"][0]["text"]
        return (text if result.get("isError") else json.loads(text)), bool(result.get("isError"))

    def tool(self, name, **arguments):
        if not self.reached:
            self.reached = True
            reaching(self.tool)
        return self.receive(self.send(name, **arguments))

    def settle(self):
        """Waits until no change is left unreported (ORC-99), another tool between waits (ORC-112)."""
        for _ in range(40):
            changed, _ = self.tool("wait_sessions", timeout=0)
            self.tool("list_sessions")
            if not changed:
                return
        raise AssertionError("its sessions kept changing")

    def close(self):
        self.proc.stdin.close()
        self.proc.wait(10)


@pytest.fixture
def lead(hub, request):
    """An orchestrator run LEAD (role lead, orchestrating group work) opened on the delegation service,
    and its agent."""
    agent = Agent(hub.service.driver.open(LEAD, run_env(hub.env, role="lead")))
    request.addfinalizer(agent.close)
    return agent


ORCHESTRATING = {"groupSettings": {"work": {"orchestrates": True}}}
