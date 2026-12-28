"""REQUIREMENTS.md › Plugins › orchestrator: the runs an orchestrator started that are kept after their
last session was deleted (ORC-65, ORC-267, ORC-268; SVC-54, SET-82..SET-84, SVC-66).

The delegation service, its session daemon and the orchestrator's agent as test_delegation_service.py
stands them up (its `world` fixture), with two differences:

- a session's run is the driver interface's real run first (src/interfaces/driver/host/__main__.py,
  run.sh's own), on this machine's settings against a docker that does nothing, so that the run's
  record (~/.local/state/claude-sandbox/runs/<RUN_ID>.json) is what the sandbox itself keeps of it
  (SET-82, SET-83: its project, the branch it works on, its role, its parent); the run stops there
  (no credentials service answers) and tests/stubs/chat_run.py goes on as the session's agent;
- HOME's polling service is one of the test's own (acceptance/polling.py's Served), whose view of project app
  lists an open pull request (status `pending`, not `done`) on branch fix/x, the branch the coder's
  session is started on: deleting that session's last session keeps its run (SVC-54).
"""
import json
import os
import sys
import time

import pytest
from support.harness import REPO, load

from acceptance.polling import Served
from interfaces.driver.host.config import default_agent

delegation_tests = load("drivers/orchestrator/tests/acceptance/test_delegation_service.py")
world = delegation_tests.world  # the fixture, by name

STUB = REPO / "tests/stubs/chat_run.py"
REAL = REPO / "src/interfaces/driver/host/__main__.py"
BRANCH = "fix/x"  # the branch the child run works on, with an open pull request on it in app's view
ORCHESTRATOR, OTHER = "abc123", "def456"

# A session's run: the driver interface's real run (which keeps the run's record), then the stand-in
# agent (the stub) on the same arguments. The run's plan (USR-02) is the real run's, which finds it in its container's secret
# (SBX-32), until part 4.3b2 is built on the descriptor SANDBOX_PLAN_FD names: the stub is told of none.
WRAPPER = """
import os, subprocess, sys
args = [a for a in sys.argv[1:] if a != "--chat"]
plan = [int(os.environ[n]) for n in ("SANDBOX_PLAN_FD",) if n in os.environ]
with open(os.path.join(os.environ["STUB_DIR"], "real-runs.log"), "a") as log:
    log.write("$ " + " ".join(args) + "\\n"); log.flush()
    try:
        subprocess.run([sys.executable, %(real)r, *args], stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                       pass_fds=plan, timeout=90, check=False)
    except subprocess.TimeoutExpired:
        log.write("(timed out)\\n")
os.environ.pop("SANDBOX_PLAN_FD", None)
os.execv(sys.executable, [sys.executable, %(stub)r, *sys.argv[1:]])
"""

AGENT = default_agent()
[(TYPE, KIND), *_] = json.loads((REPO / "agents" / AGENT / "agent.json").read_text())["authTypes"].items()  # a type of authentication it has
SYSTEM = {"groups": ["work", "home"], "agents": {AGENT: {"profiles": [{"name": "p", "auth": "tok", "agentVersion": "1.2.3"}]}}}


@pytest.fixture
def early(tmp_path, monkeypatch):
    """This machine's settings directory, for the delegation service too (set before `world` starts it):
    its views are read with the same settings as the runs'."""
    monkeypatch.setenv("SANDBOX_SETTINGS_DIR", str(tmp_path))
    return tmp_path


@pytest.fixture
def kept(early, world, short_tmp, monkeypatch):
    """`world` (test_delegation_service.py's) with real runs keeping their records, and a polling
    service of the test's own listing an open pull request on fix/x in project app's view."""
    tmp = world.tmp
    (tmp / "settings.json").write_text(json.dumps(SYSTEM))
    for g in ("work", "home"):
        (tmp / f"groups/{g}.json").write_text(json.dumps({"agentProfile": "p"}))
    (tmp / "auth.json").write_text(json.dumps({"tok": {"type": TYPE, **{field: "t" for field in KIND["required"]}}}))
    (tmp / "auth.json").chmod(0o600)
    world.enter()
    wrapper = tmp / "session-run.py"
    wrapper.write_text(WRAPPER % {"real": str(REAL), "stub": str(STUB)})
    world.service.orchestrator.command([sys.executable, str(wrapper)])
    if world.polling is not None:
        world.polling.stop()  # the test's own in its place
    served = Served(short_tmp, monkeypatch, world.env)
    served.world.project("app", sources=(("a-plugin", "pulls", 3600),))
    served.world.answer("app", "a-plugin", "pulls", {"lists": [{"title": "Pull requests", "items": [
        {"url": "https://github.com/o/app/pull/7", "title": "Fix", "branch": BRANCH, "status": "pending"}]}]})
    client = served.client()
    client.refresh("app")
    for _ in range(200):
        if BRANCH in json.dumps(client.get("app")):
            break
        time.sleep(0.05)
    else:
        raise AssertionError(f"the stand-in polling service never listed the pull request on {BRANCH}")
    world.served = served
    world.records = world.env["HOME"] + "/.local/state/claude-sandbox/runs"
    yield world
    served.stop()


def record(world, run_id):
    path = os.path.join(world.records, f"{run_id}.json")
    return json.load(open(path)) if os.path.exists(path) else None


def kept_child(world, agent, role="coder"):
    """A child run of `agent`'s orchestrator: started on app's fix/x as `role`, its record kept by the
    real run, then its one session deleted while app's view lists an open pull request on fix/x."""
    started, failed = agent.tool("start_session", project="app", role=role, task="hi", branch=BRANCH)
    assert not failed, started
    agent.until(started["id"], lambda r: r["session"]["status"] == "idle", within=120)
    assert record(world, started["run_id"]) is not None, \
        "the real run kept no record: " + (world.tmp / "real-runs.log").read_text(errors="replace")
    gone, failed = agent.tool("delete_session", id=started["id"])
    assert not failed, gone
    assert not [s for s in world.held.list() if s["run_id"] == started["run_id"]], "its session is still listed"
    return started


def is_deleted(entry: dict) -> bool:
    """`list_sessions`' mark of a kept run (ORC-267: "marked as deleted"): a field `"deleted": true`,
    as the user fixed it, its `status` the usual `ended`."""
    return entry.get("deleted") is True


def test_ORC_267_list_sessions_returns_a_kept_child_run_by_its_run_id_marked_deleted(kept):
    """ORC-267 (SVC-54, SET-83): the coder's run on fix/x, its last session deleted while app's view
    lists an open pull request on fix/x, is kept; the orchestrator's list_sessions returns it by its
    run id, marked as deleted, beside the sessions it started."""
    agent = kept.open(run_id=ORCHESTRATOR)
    child = kept_child(kept, agent)
    other, _ = agent.tool("start_session", project="app", role="reviewer", task="two")
    listed, failed = agent.tool("list_sessions")
    assert not failed, listed
    mine = [e for e in listed if e.get("run_id") == child["run_id"]]
    assert mine, f"ORC-267: the kept run {child['run_id']} is not among list_sessions' answer: {listed}"
    assert all(is_deleted(e) for e in mine), f"ORC-267: the kept run is not marked as deleted: {mine}"
    assert {e.get("status") for e in mine} == {"ended"}, f"ORC-267: a kept run's status is the usual ended: {mine}"
    assert any(e.get("id") == other["id"] for e in listed), f"its running session is listed beside it: {listed}"


def test_ORC_268_resume_session_of_a_kept_child_run_resumes_it_with_its_role_and_parent(kept):
    """ORC-268 (SET-84, SVC-66): resume_session with the kept run's run id resumes that run as a new
    session in the session list: a resumption of the same run (its conversation), as the role its
    record keeps (coder), its parent the orchestrator's run; list_sessions then shows it unmarked."""
    agent = kept.open(run_id=ORCHESTRATOR)
    child = kept_child(kept, agent)
    resumed, failed = agent.tool("resume_session", id=child["run_id"])
    assert not failed, f"ORC-268: resume_session of the kept run {child['run_id']} was refused: {resumed}"
    assert resumed["run_id"] == child["run_id"], resumed
    [session] = [s for s in kept.held.list() if s["run_id"] == child["run_id"]]
    meta = session.get("meta") or {}
    assert meta.get("kind") == "resume", f"ORC-268: not a resumption of the run (its conversation): {meta}"
    assert meta.get("role") == "coder", f"ORC-268, SET-84: not as the role its record keeps: {meta}"
    assert meta.get("parent") == ORCHESTRATOR, f"ORC-268, SET-84: not with its parent: {meta}"
    listed, _ = agent.tool("list_sessions")
    mine = [e for e in listed if e.get("run_id") == child["run_id"]]
    assert mine and not any(is_deleted(e) for e in mine), f"ORC-268, SVC-66: still marked deleted: {mine}"
    assert {e.get("role") for e in mine} == {"coder"}, mine


def test_ORC_65_ORC_268_a_kept_run_another_orchestrator_started_is_refused_and_its_own_resumes_it(kept):
    """ORC-65: another orchestrator (run def456, role boss, which orchestrates work too) neither sees
    (ORC-267) nor resumes the kept run whose record names abc123 as its parent: refused, nothing
    started; abc123's own resume_session of it is allowed (ORC-268)."""
    mine = kept.open(run_id=ORCHESTRATOR)
    child = kept_child(kept, mine)
    other = kept.open(run_id=OTHER, role="boss")
    listed, _ = other.tool("list_sessions")
    assert not [e for e in listed if e.get("run_id") == child["run_id"]], f"ORC-65: another's kept run listed: {listed}"
    refused, failed = other.tool("resume_session", id=child["run_id"])
    assert failed, f"ORC-65: another orchestrator resumed a kept run it did not start: {refused}"
    assert not [s for s in kept.held.list() if s["run_id"] == child["run_id"]], "ORC-65: a session was started"
    resumed, failed = mine.tool("resume_session", id=child["run_id"])
    assert not failed, f"ORC-268: its own orchestrator's resume_session of the kept run was refused: {resumed}"
    assert [s for s in kept.held.list() if s["run_id"] == child["run_id"]], "ORC-268: no session of it listed"
