"""The orchestrator as a whole on this machine: the delegation service and the driver
(drivers/orchestrator) that does what it is asked, told to
take a run's requests as a run's host stage tells it, a session daemon of the test's own holding real
processes (tests/stubs/chat_run.py stands in for a run), and the agent's side as the container has it:
the plugin's MCP server (plugins/orchestrator/bin/orchestrator-mcp) asking through the service
client's container side, with the run's container's token."""
import json
import os
import subprocess
import sys
import threading
import time

import pytest
from acceptance import entered
from acceptance.delegation_service import DELEGATION, Container
from acceptance.planning import runs_as
from acceptance.services import AGENT, SANDBOX, host_environment, service_daemon
from support import plans
from support.harness import REPO, checkout, load
from support.poll import Served
from support.demos import demo_plugin
from support.standins import AGENTS, AN_AGENT

from interfaces.driver.host import delegation, sessions
from interfaces.driver.host.holds import Hold

main = load("drivers/orchestrator/main.py")
STUB = REPO / "tests/stubs/chat_run.py"


@pytest.fixture
def world(tmp_path, short_tmp, monkeypatch):
    """Projects app (group work) and blog (group home), roles lead, coder; a daemon; the service in
    short_tmp, which takes the requests of orchestrator run abc123 (role lead, group work, 1 session
    at once), with the environment its starter had."""
    (tmp_path / "projects").mkdir()
    for name, group in (("app", "work"), ("blog", "home")):
        (tmp_path / f"projects/{name}.json").write_text(json.dumps({"group": group}))
    (tmp_path / "groups").mkdir()
    for group in ("work", "home"):
        (tmp_path / f"groups/{group}.json").write_text(json.dumps({"agent": AN_AGENT}))
    # The checkout the sandbox service runs from, and so what works a run out: its agents the stand-ins, and no plugin but a test's.
    (tmp_path / "plugins").mkdir()
    made = checkout(tmp_path / "checkout", tmp_path / "plugins", AGENTS)
    (tmp_path / "roles.json").write_text(json.dumps({"lead": {}, "coder": {}}))
    (tmp_path / "settings.json").write_text(json.dumps({"groups": ["work", "home"]}))
    standing = plans.docker()  # whose containers the sessions' processes are in (SBX-32)
    docker = standing.__enter__()
    for name, value in docker.named.items():
        monkeypatch.setenv(name, value)
    home = short_tmp / "h"
    monkeypatch.setenv("HOME", str(home))  # the session daemon's and the delegation service's, with its environment file
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    host_environment(home, os.environ)
    entered.lay(home, tmp_path)  # what is entered, which the services keep: projects/, roles.json, settings.json, groups/
    # HOME's session daemon: the sandbox service's, as its unit has it answer (INST-142).
    # What the stand-in run goes by is in the containers' own environment: a run's own is its plan's.
    daemon = service_daemon(home, SANDBOX, {**os.environ, "STUB_BOOT": "0.01", "STUB_DIR": str(tmp_path)}, root=made.root)
    runs_as([sys.executable, STUB], made.root)  # a run: the stand-in
    credentials = service_daemon(home, ("credentials", "credentials"), dict(os.environ), root=made.root)  # which keeps the authentications
    agents = service_daemon(home, AGENT, dict(os.environ))  # which a session deleted for good is forgotten by (AGS-12)
    held = sessions.connect()
    env = dict(os.environ)
    # HOME's delegation service, a process of its own, and the driver on it in this one (the stand-in
    # run's command holds in it); the run opened and its requests taken (ORC-61, ORC-216, ORC-295).
    service = service_daemon(home, DELEGATION, dict(os.environ))
    connection = main.Connection(held)
    serving = threading.Thread(target=connection.serve, daemon=True)
    serving.start()
    driver = delegation.Delegation(None, dict(os.environ))
    driver.open_run("abc123", {**env, "SANDBOX_GROUP": "work", "SANDBOX_ROLE": "lead"}, starter=env)
    hold = Hold(driver.client, "abc123")  # as the run's process holds it (SVC-76)
    driver.delegation_serve(run="abc123", max_sessions=1, roles=[])
    container = Container(home, "abc123")  # what its programs find there: its token, and where the service is (SBX-36)
    mcp = subprocess.Popen([sys.executable, str(REPO / "plugins/orchestrator/bin/orchestrator-mcp")], stdin=subprocess.PIPE,
                           stdout=subprocess.PIPE, text=True, env=container.env())
    calls = iter(range(1, 10**6))

    def rpc(method, **params):
        """Its answer, as the agent takes it: by its id (one to a call it cancelled is dropped)."""
        mine = next(calls)
        mcp.stdin.write(json.dumps({"jsonrpc": "2.0", "id": mine, "method": method, "params": params}) + "\n")
        mcp.stdin.flush()
        while (reply := json.loads(mcp.stdout.readline()))["id"] != mine:
            pass
        return reply

    def tool(name, **arguments):
        result = rpc("tools/call", name=name, arguments=arguments)["result"]
        text = result["content"][0]["text"]
        return (text if result.get("isError") else json.loads(text)), bool(result.get("isError"))

    def until(sid, test, within=15):
        for _ in range(within * 20):
            read, _ = tool("read_session", id=sid)
            if test(read):
                return read
            time.sleep(0.05)
        raise AssertionError(f"still: {read}")
    world = type("World", (), {})()
    world.enter = lambda: entered.enter(home, tmp_path)  # what a test has changed since
    world.held, world.rpc, world.tool, world.until, world.tmp, world.container, world.checkout = held, rpc, tool, until, tmp_path, container, made
    world.env, world.mcp, world.executor = env, mcp, agents.beside
    yield world
    mcp.stdin.close()
    mcp.wait(10)
    driver.close_run("abc123")
    hold.finish()
    connection.stop()
    serving.join(10)
    service.stop()
    try:
        for s in held.list():  # what of them still runs then goes with the test's block of ports (acceptance/services.py)
            held.remove(s["id"])
    finally:
        for d in (agents, credentials, daemon):
            d.stop()
        standing.__exit__(None, None, None)


def test_an_orchestrator_starts_a_session_reads_it_answers_its_question_and_stops_and_resumes_it(world):
    assert world.rpc("initialize", protocolVersion="2025-03-26")["result"]["protocolVersion"] == "2025-03-26"
    names = [t["name"] for t in world.rpc("tools/list")["result"]["tools"]]
    assert names == ["group", "start_session", "list_sessions", "read_session", "send_message", "answer_question",
                     "interrupt_session", "stop_session", "resume_session", "delete_session", "wait_sessions",
                     "create_branch", "merge_pull_request"]
    group, _ = world.tool("group")
    assert (group["projects"], [r["name"] for r in group["roles"]], group["max"]) == (["app"], ["coder"], 1)

    refusal, failed = world.tool("start_session", project="blog", role="coder", task="x")
    assert failed and refusal == "Refused (refused): 'blog' is not a project of the group 'work'"
    started, _ = world.tool("start_session", project="app", role="coder", task="ask which database")
    sid = started["id"]
    # The session daemon's like any other session: the dashboard and run.sh --list see whose it is.
    [held] = world.held.list()
    assert held["meta"]["parent"] == "abc123" and held["meta"]["project"] == "app"
    refusal, failed = world.tool("start_session", project="app", role="coder", task="two")
    assert failed and "the most it may have at once" in refusal

    # The bridge says it asks (the question's event), then that it waits on the answer (its status): two lines.
    read = world.until(sid, lambda r: r["question"] and r["session"]["status"] == "question")
    assert read["question"]["questions"][0]["options"] == ["SQLite", "Postgres"]
    assert {"type": "user", "text": "ask which database"} in read["events"]
    world.tool("answer_question", id=sid, question=read["question"]["id"], answers={"Which database?": "Postgres"})
    read = world.until(sid, lambda r: r["session"]["status"] == "idle")
    assert read["events"][-1] == {"type": "agent", "text": "Going with **Postgres**."}
    later = world.tool("read_session", id=sid, after=read["next"])[0]
    assert later["events"] == []

    world.tool("send_message", id=sid, text="and the tests")
    world.until(sid, lambda r: any(e.get("text", "").startswith("Done with “and the tests”") for e in r["events"]))

    world.tool("stop_session", id=sid)
    world.until(sid, lambda r: r["session"]["status"] == "ended")
    [listed], _ = world.tool("list_sessions")
    assert listed["status"] == "ended"  # a restarted orchestrator finds it still
    resumed, _ = world.tool("resume_session", id=listed["run_id"])
    assert resumed["run_id"] == listed["run_id"] and resumed["status"] in ("starting", "working", "idle")
    [again] = world.held.list()
    assert again["meta"]["parent"] == "abc123" and again["meta"]["kind"] == "resume"


def test_DEV_87_a_start_or_resume_on_a_branch_whose_demo_another_session_holds_is_refused_naming_it(world, monkeypatch):
    """The tool call is answered with the error, and nothing is started."""
    demo_plugin(world.checkout.plugins, monkeypatch)
    (world.tmp / "projects/app.json").write_text(json.dumps({"group": "work", "plugins": {
        "with-demo": {"enabled": True, "command": "npm run dev", "port": 3000}}}))
    (world.tmp / "roles.json").write_text(json.dumps({"lead": {}, "coder": {"demo": True}}))
    world.enter()
    started, failed = world.tool("start_session", project="app", role="coder", task="build it", branch="fix/x")
    assert not failed, started
    world.until(started["id"], lambda r: r["session"]["status"] == "idle")
    world.tool("stop_session", id=started["id"])
    world.until(started["id"], lambda r: r["session"]["status"] == "ended")
    # Someone on the dashboard starts a coder on the branch meanwhile: its demo is theirs.
    person = world.held.run("app", "run", "fedcba", role="coder", branch="fix/x", task="mine", env=world.env)["session"]
    refusal, failed = world.tool("resume_session", id=started["id"])
    assert failed and refusal.startswith(
        "Refused (conflict): The demo of branch fix/x of app is held by another session: run fedcba, role coder, “mine”")
    refusal, failed = world.tool("start_session", project="app", role="coder", task="again", branch="fix/x")
    assert failed and "run fedcba, role coder" in refusal
    assert sorted((s["run_id"], s["exit"] is None) for s in world.held.list()) == sorted([(started["run_id"], False), ("fedcba", True)])
    world.held.stop(person["id"])
    for _ in range(750):
        if world.held.get(person["id"])["exit"] is not None:
            break
        time.sleep(0.02)
    resumed, failed = world.tool("resume_session", id=started["id"])
    assert not failed and resumed["run_id"] == started["run_id"]


def test_a_session_started_at_an_effort_reasons_at_it(world):
    """ORC-84, ORC-86: its agent gets the effort ahead of its task, and again when it is resumed."""
    def heard():  # what the stand-in agent was sent, in order
        return [json.loads(line) for line in (world.tmp / "commands").read_text().splitlines()]
    started, _ = world.tool("start_session", project="app", role="coder", task="hard", effort="high")
    sid = started["id"]
    world.until(sid, lambda r: r["session"]["status"] == "idle")
    assert [c["type"] for c in heard()][:2] == ["effort", "prompt"] and heard()[0]["level"] == "high"
    world.tool("stop_session", id=sid)
    world.until(sid, lambda r: r["session"]["status"] == "ended")
    (world.tmp / "commands").unlink()
    resumed, _ = world.tool("resume_session", id=started["run_id"])
    world.until(resumed["id"], lambda r: r["session"]["status"] == "idle")
    for _ in range(100):
        if (world.tmp / "commands").exists():
            break
        time.sleep(0.05)
    assert heard()[0] == {"type": "effort", "level": "high"}


def test_an_orchestrator_waits_on_its_session_counts_no_ci_and_deletes_it(world, short_tmp, monkeypatch):
    """ORC-96..ORC-99, ORC-94, ORC-95, ORC-111: through its MCP server, on a real session daemon; the
    pull request's CI in the project's view, which a polling service of its own process keeps (its job
    the test's stand-in: the plugins are tested on their own), is no change and no part of an answer."""
    monkeypatch.setattr(main, "LOOK", 0.05)
    monkeypatch.setattr(main, "AGAIN", -1)  # each wait here read the previous answer (ORC-112: its own test)
    # The polling service's executor is the test's own, there first: the user's, which the agent service has here, tries every
    # service twice a second, and one of the two alone gets to it (JOB-10).
    world.executor.stop()
    served = Served(short_tmp, monkeypatch, env=world.env)
    world.executor.start()
    served.world.project("app", sources=(("a-plugin", "pulls", 3600),))

    def pull(status):
        served.world.answer("app", "a-plugin", "pulls", {"lists": [{"title": "Pull requests", "items": [
            {"url": "https://github.com/o/app/pull/7", "title": "Fix", "branch": "fix/x", "status": status}]}]})
    pull("pending")
    served.client().get("app")  # the service started, with the test's job: the orchestrator's client finds it
    started, _ = world.tool("start_session", project="app", role="coder", task="ask which database", branch="fix/x")
    sid = started["id"]

    def waited(test, within=20):
        until = time.monotonic() + within
        while time.monotonic() < until:
            changed, failed = world.tool("wait_sessions", timeout=5)
            assert not failed, changed
            mine = [c for c in changed if c["id"] == sid]
            if mine and test(mine[0]):
                return mine[0]
        raise AssertionError("no such change")
    asked = waited(lambda c: c["status"] == "question")
    assert set(asked) == {"id", "run_id", "status", "next"}  # ORC-98: nothing of its pull request
    read, _ = world.tool("read_session", id=sid)
    assert read["question"] and asked["next"] == read["next"]
    world.tool("answer_question", id=sid, question=read["question"]["id"], answers={"Which database?": "SQLite"})
    waited(lambda c: c["status"] == "idle")
    assert world.tool("wait_sessions", ids=[sid], timeout=1)[0] == []  # told already: no change since

    pull("ok")
    served.client().refresh("app")  # as the dashboard's cleanup offers would: its source called again (POLL-17)
    assert world.tool("wait_sessions", ids=[sid], timeout=2)[0] == []  # ORC-97: its CI turning ok is no change
    assert len(served.world.calls()) == 2  # its one source: once when first asked, once refreshed; never by a wait
    served.stop()

    refusal, failed = world.tool("wait_sessions", timeout=601)
    assert failed and "a whole number of seconds from 0 to 600" in refusal
    deleted, _ = world.tool("delete_session", id=sid)
    assert deleted["id"] == sid
    assert world.held.list() == []
    [kept] = world.tool("list_sessions")[0]  # its run is: there is an open pull request on its branch (SVC-54, ORC-267)
    assert (kept["run_id"], kept["status"], kept["deleted"]) == (started["run_id"], "ended", True)
    assert served.world.calls("action") == []  # its pull request and branch left alone: no action asked


def test_waits_sent_in_one_message_answer_together_and_the_next_message_s_wait_blocks(world, monkeypatch):
    """ORC-112, ORC-113: the agent sends three wait_sessions calls in one message (its MCP server
    runs them one after another); the first answers the change, the others the same at once instead
    of each blocking for its timeout. A wait after another tool call (the next message) blocks."""
    monkeypatch.setattr(main, "LOOK", 0.05)
    started, _ = world.tool("start_session", project="app", role="coder", task="ask which database")
    sid = started["id"]
    world.until(sid, lambda r: r["question"])
    world.tool("list_sessions")
    began = time.monotonic()
    for n in (1, 2, 3):
        world.mcp.stdin.write(json.dumps({"jsonrpc": "2.0", "id": f"w{n}", "method": "tools/call",
                                          "params": {"name": "wait_sessions", "arguments": {"timeout": 30}}}) + "\n")
    world.mcp.stdin.flush()
    answers = {}
    while len(answers) < 3:
        reply = json.loads(world.mcp.stdout.readline())
        answers[reply["id"]] = json.loads(reply["result"]["content"][0]["text"])
    assert time.monotonic() - began < 10
    assert [(c["id"], c["status"]) for c in answers["w1"]] == [(sid, "question")]
    assert answers["w2"] == answers["w3"] == answers["w1"]
    world.tool("read_session", id=sid)
    began = time.monotonic()
    assert world.tool("wait_sessions", timeout=1)[0] == []
    assert time.monotonic() - began >= 1


def test_for_an_agent_that_gives_a_tool_call_little_time_a_wait_is_answered_within_it(world):
    """ORC-102: an agent that calls a tool for at most 16 s (--agent-limit, its $AGENT_MCP_TOOL_TIMEOUT)
    has even a wait of 600 s answered by the service well before that."""
    mcp = subprocess.Popen([sys.executable, str(REPO / "plugins/orchestrator/bin/orchestrator-mcp"), "--agent-limit", "16"],
                           stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=world.container.env())
    began = time.monotonic()
    mcp.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                "params": {"name": "wait_sessions", "arguments": {"timeout": 600}}}) + "\n")
    mcp.stdin.flush()
    result = json.loads(mcp.stdout.readline())["result"]
    took = time.monotonic() - began
    mcp.stdin.close()
    mcp.wait(10)
    assert not result["isError"] and json.loads(result["content"][0]["text"]) == []
    assert 1 <= took < 16 - 5


def test_a_wait_the_agent_cancelled_leaves_the_question_asked_meanwhile_to_its_next_wait(world, monkeypatch):
    """ORC-108, ORC-109: the agent gives up on a wait (the user interrupts it) that is open on the
    host; its session asks a question then; the agent's next wait is answered at once with it,
    neither held up by the cancelled wait nor robbed of the change by it. Each step in an order of
    the test's own, not of how the threads happen to run (#268): the wait is open in the service
    before it is cancelled, the question comes while it is, and it looks again only once its asker
    has let go of it."""
    monkeypatch.setattr(main, "LOOK", 0.05)
    monkeypatch.setattr(main, "AGAIN", -1)  # the cancelled wait stays open, not answered again at once (ORC-112)
    looked, go = threading.Event(), threading.Event()
    cancelled = {}  # the cancelled wait in the service: its thread, whether its asker is gone, its answer
    wait, mine = main.Orchestrator.wait, main.Orchestrator.mine

    def waiting(self, ids=None, timeout=None, gone=lambda: False):
        if timeout != 600:
            return wait(self, ids, timeout, gone)
        cancelled.update(thread=threading.current_thread(), gone=gone, looks=0)
        cancelled["answer"] = wait(self, ids, timeout, gone)
        return cancelled["answer"]

    def looking(self):  # a wait's look at the sessions: the cancelled one's second waits for the test
        if threading.current_thread() is cancelled.get("thread"):
            cancelled["looks"] += 1
            if cancelled["looks"] == 2:
                looked.set()
                assert go.wait(30)
        return mine(self)
    monkeypatch.setattr(main.Orchestrator, "wait", waiting)
    monkeypatch.setattr(main.Orchestrator, "mine", looking)

    def until(test, what):
        for _ in range(300):
            if test():
                return
            time.sleep(0.05)
        raise AssertionError(what)
    (world.tmp / "hold").touch()  # its sandbox boots for as long as this is there: no question yet
    try:
        started, _ = world.tool("start_session", project="app", role="coder", task="ask which database")
        sid = started["id"]
        until(lambda: "Cloning into" in world.held.snapshot(sid)["events"][-1].get("text", ""), "it never booted as far as the hold")
        world.tool("wait_sessions", timeout=0)  # its start, told: nothing changes from here until the hold goes
        world.mcp.stdin.write(json.dumps({"jsonrpc": "2.0", "id": "gone", "method": "tools/call",
                                          "params": {"name": "wait_sessions", "arguments": {"timeout": 600}}}) + "\n")
        world.mcp.stdin.flush()
        assert looked.wait(10), "the wait never reached the service"  # open there, and it looked once: nothing changed
        world.mcp.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/cancelled",
                                          "params": {"requestId": "gone"}}) + "\n")
        world.mcp.stdin.flush()
        (world.tmp / "hold").unlink()
        until(lambda: world.held.get(sid)["status"] == "question", "the session never asked")
        until(lambda: cancelled["gone"](), "the cancelled wait's asker never let go of it")
    finally:
        (world.tmp / "hold").unlink(missing_ok=True)
        go.set()  # it looks again: the question there, its asker gone
    until(lambda: "answer" in cancelled, "the cancelled wait never ended")
    assert cancelled["answer"] == []  # ended unanswered, the question not counted as told (ORC-108)
    began = time.monotonic()
    changed, failed = world.tool("wait_sessions", timeout=20)
    assert not failed and [(c["id"], c["status"]) for c in changed] == [(sid, "question")]
    assert time.monotonic() - began < 5  # not held up by the cancelled wait (ORC-109)


# --- its start: the host services' environment file (ORC-301: INST-91, INST-94) ---------------------

def serve(home, **env):
    return subprocess.Popen([sys.executable, str(REPO / "drivers/orchestrator/main.py")], stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, stdin=subprocess.DEVNULL,
                            env={**os.environ, "HOME": str(home), "XDG_STATE_HOME": str(home / "state"), **env})


@pytest.mark.parametrize("unsafe", ["missing", "link", "writable"])
def test_the_driver_refuses_to_start_without_a_safe_environment_file_naming_it(tmp_path, unsafe):
    file = tmp_path / ".config/claude-sandbox/environment"
    if unsafe != "missing":
        real = host_environment(tmp_path / "elsewhere", {"PATH": os.environ["PATH"]})
        file.parent.mkdir(parents=True)
        if unsafe == "link":
            file.symlink_to(real)
        else:
            file.write_text(real.read_text())
            file.chmod(0o660)
    proc = serve(tmp_path)
    out, err = proc.communicate(timeout=30)
    assert proc.returncode == 1 and out == ""
    assert f" ERROR orchestrator driver: cannot start: {file}" in err and "./install.sh" in err  # LOG-17


def test_a_read_says_the_status_its_events_were_in_though_the_session_asks_its_question_during_it(world, monkeypatch):
    """Issue #331: the read finds the session in the daemon's list while it still starts, and takes
    its snapshot only once it has asked its question. What it says of it is of that one moment."""
    (world.tmp / "hold").touch()  # the stand-in's boot waits on it: the session starts until it goes
    started, _ = world.tool("start_session", project="app", role="coder", task="ask which database")
    snapshot = world.held.snapshot

    def once_asked(sid):  # the session moves on between the read's list and its snapshot
        (world.tmp / "hold").unlink(missing_ok=True)
        for _ in range(750):
            shot = snapshot(sid)
            if shot["session"]["status"] == "question":
                return shot
            time.sleep(0.02)
        raise AssertionError(f"never asked: {shot['session']}")
    monkeypatch.setattr(world.held, "snapshot", once_asked)
    read, _ = world.tool("read_session", id=started["id"])
    assert read["question"] and read["session"]["status"] == "question"
