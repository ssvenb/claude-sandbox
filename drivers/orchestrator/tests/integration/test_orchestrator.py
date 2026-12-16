"""The orchestrator as a whole on this machine: the service (drivers/orchestrator) on its socket, asked
for a run's own as a run's host stage asks it, a session daemon of the test's own holding real
processes (tests/stubs/chat_run.py stands in for a run), and the agent's side as the container has it:
the plugin's MCP server (plugins/orchestrator/bin/orchestrator-mcp) asking through the delegation
service's client, on the run's socket."""
import json
import os
import subprocess
import sys
import threading
import time

import pytest
from support.harness import REPO, host_environment, load
from support.poll import Served

from interfaces.driver.host import delegation, sessions

main = load("drivers/orchestrator/main.py")
STUB = REPO / "tests/stubs/chat_run.py"


@pytest.fixture
def world(tmp_path, short_tmp, monkeypatch):
    """Projects app (group work) and blog (group home), roles lead, coder; a daemon; the service in
    short_tmp, and the socket it opened for orchestrator run abc123 (role lead, group work, 1 session
    at once), with the environment its starter had."""
    (tmp_path / "projects").mkdir()
    for name, group in (("app", "work"), ("blog", "home")):
        (tmp_path / f"projects/{name}.json").write_text(json.dumps({"group": group}))
    (tmp_path / "roles.json").write_text(json.dumps({"lead": {}, "coder": {}}))
    (tmp_path / "settings.json").write_text(json.dumps({"groups": ["work", "home"]}))
    docker = tmp_path / "bin/docker"
    docker.parent.mkdir()
    docker.write_text("#!/bin/sh\n")
    docker.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}/bin:/usr/bin:/bin")
    monkeypatch.setenv("CLAUDE_SANDBOX_BROKER", "")
    monkeypatch.setenv("SANDBOX_SESSIONS_IDLE", "30")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))  # the session daemon's, with its environment file
    host_environment(tmp_path / "home", os.environ)
    monkeypatch.setattr(sessions.runs, "command", lambda: [sys.executable, str(STUB)])  # a run: the stand-in
    held = sessions.connect(tmp_path / "sessions")
    env = {**os.environ, "SANDBOX_SETTINGS_DIR": str(tmp_path),  # projects/, roles.json, settings.json, groups/ (SET-31)
           "STUB_BOOT": "0.01", "STUB_DIR": str(tmp_path)}
    service = main.Service(held, short_tmp)
    control = main.Control(str(short_tmp / delegation.SERVICE), service)
    threading.Thread(target=control.serve_forever, daemon=True).start()
    opened = delegation.ask_service("open", {"run_id": "abc123", "group": "work", "role": "lead", "owner_pid": os.getpid(),
                                             "max_sessions": 1, "roles": [], "env": env},
                                    {"SANDBOX_DELEGATION_DIR": str(short_tmp)})
    mcp = subprocess.Popen([sys.executable, str(REPO / "plugins/orchestrator/bin/orchestrator-mcp")], stdin=subprocess.PIPE,
                           stdout=subprocess.PIPE, text=True, env={**os.environ, "SANDBOX_LIB": str(REPO / "src"),
                                                                    "DELEGATION_DIR": opened["dir"]})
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
    world.held, world.rpc, world.tool, world.until, world.tmp, world.dir = held, rpc, tool, until, tmp_path, opened["dir"]
    world.env, world.mcp = env, mcp
    yield world
    mcp.stdin.close()
    mcp.wait(10)
    delegation.ask_service("close", {"run_id": "abc123"}, {"SANDBOX_DELEGATION_DIR": str(short_tmp)})
    control.shutdown()
    control.server_close()
    try:
        for s in held.list():
            held.remove(s["id"])
        for _ in range(250):
            if not any((tmp_path / "sessions").glob("*/pid")):
                break
            time.sleep(0.02)
    finally:
        held.spawn = False
        held.shutdown()


def test_an_orchestrator_starts_a_session_reads_it_answers_its_question_and_stops_and_resumes_it(world):
    assert world.rpc("initialize", protocolVersion="2025-03-26")["result"]["protocolVersion"] == "2025-03-26"
    names = [t["name"] for t in world.rpc("tools/list")["result"]["tools"]]
    assert names == ["group", "start_session", "list_sessions", "read_session", "send_message", "answer_question",
                     "interrupt_session", "stop_session", "resume_session", "delete_session", "wait_sessions",
                     "create_branch", "merge_pull_request"]
    group, _ = world.tool("group")
    assert (group["projects"], [r["name"] for r in group["roles"]], group["max"]) == (["app"], ["coder"], 1)

    refusal, failed = world.tool("start_session", project="blog", role="coder", task="x")
    assert failed and refusal == "Refused (forbidden): 'blog' is not a project of the group 'work'"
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


def test_a_start_or_resume_on_a_branch_whose_demo_another_session_holds_is_refused_naming_it(world):
    """DEV-87: the tool call is answered with the error (DEV-84), and nothing is started."""
    (world.tmp / "projects/app.json").write_text(json.dumps({"group": "work", "plugins": {
        "dev-server": {"enabled": True, "command": "npm run dev", "port": 3000}}}))
    (world.tmp / "roles.json").write_text(json.dumps({"lead": {}, "coder": {"demo": True}}))
    started, failed = world.tool("start_session", project="app", role="coder", task="build it", branch="fix/x")
    assert not failed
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


def test_an_orchestrator_waits_on_its_session_sees_its_pull_requests_ci_and_deletes_it(world, short_tmp, monkeypatch):
    """ORC-96..ORC-99, ORC-94, ORC-95, ORC-110, ORC-111: through its MCP server, on a real session
    daemon; the project's view, which a polling service of its own process keeps (its job the test's
    stand-in: the plugins are tested on their own), gives the pull request's CI."""
    monkeypatch.setattr(main, "LOOK", 0.05)
    monkeypatch.setattr(main, "AGAIN", -1)  # each wait here read the previous answer (ORC-112: its own test)
    served = Served(short_tmp, monkeypatch, env=world.env)
    served.world.project("app", sources=(("github", "pulls", 3600),))

    def pull(status):
        served.world.answer("app", "github", "pulls", {"lists": [{"title": "Pull requests", "items": [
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
    read, _ = world.tool("read_session", id=sid)
    assert read["question"] and asked["next"] == read["next"]
    world.tool("answer_question", id=sid, question=read["question"]["id"], answers={"Which database?": "SQLite"})
    waited(lambda c: c["status"] == "idle")
    assert world.tool("wait_sessions", ids=[sid], timeout=1)[0] == []  # told already: no change since

    pull("ok")
    served.client().refresh("app")  # as the dashboard's cleanup offers would: its source called again (POLL-17)
    assert waited(lambda c: c.get("pull", {}).get("ci") == "ok")["pull"]["url"] == "https://github.com/o/app/pull/7"
    assert len(served.world.calls()) == 2  # its one source: once when first asked, once refreshed; never by a wait
    served.stop()

    refusal, failed = world.tool("wait_sessions", timeout=601)
    assert failed and "a whole number of seconds from 0 to 600" in refusal
    deleted, _ = world.tool("delete_session", id=sid)
    assert deleted["id"] == sid
    assert world.tool("list_sessions")[0] == [] and world.held.list() == []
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
                           stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                           env={**os.environ, "SANDBOX_LIB": str(REPO / "src"), "DELEGATION_DIR": world.dir})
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


# --- the service's start: the host services' environment file (INST-90, INST-91, INST-94) -------

def serve(home, **env):
    return subprocess.Popen([sys.executable, str(REPO / "drivers/orchestrator/main.py")], stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, stdin=subprocess.DEVNULL,
                            env={**os.environ, "HOME": str(home), "XDG_STATE_HOME": str(home / "state"), **env})


def test_the_service_serves_where_the_environment_file_says_over_its_own(tmp_path, short_tmp):
    host_environment(tmp_path, {"PATH": os.environ["PATH"], "SANDBOX_DELEGATION_DIR": str(short_tmp / "theirs")})
    proc = serve(tmp_path, SANDBOX_DELEGATION_DIR=str(short_tmp / "inherited"))
    try:
        assert proc.stdout.readline() == f"orchestrator: serving the delegation contract at {short_tmp / 'theirs' / delegation.SERVICE}\n"
        assert not (short_tmp / "inherited").exists()
    finally:
        proc.terminate()
        proc.wait(10)
        if (tmp_path / ".local/state/claude-sandbox/sessions/daemon.sock").exists():  # one it started outlives it
            sessions.connect(tmp_path / ".local/state/claude-sandbox/sessions").shutdown()


@pytest.mark.parametrize("unsafe", ["missing", "link", "writable"])
def test_the_service_refuses_to_start_without_a_safe_environment_file_naming_it(tmp_path, short_tmp, unsafe):
    file = tmp_path / ".config/claude-sandbox/environment"
    if unsafe != "missing":
        real = host_environment(tmp_path / "elsewhere", {"PATH": os.environ["PATH"], "SANDBOX_DELEGATION_DIR": str(short_tmp)})
        file.parent.mkdir(parents=True)
        if unsafe == "link":
            file.symlink_to(real)
        else:
            file.write_text(real.read_text())
            file.chmod(0o660)
    proc = serve(tmp_path, SANDBOX_DELEGATION_DIR=str(short_tmp))
    out, err = proc.communicate(timeout=30)
    assert proc.returncode == 1 and out == ""
    assert err.startswith(f"❌ orchestrator: {file}") and "./install.sh" in err
    assert not (short_tmp / delegation.SERVICE).exists()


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


def test_a_session_lost_in_a_restart_and_resumed_by_the_web_server_stays_its_orchestrators(session_daemon, monkeypatch):
    """Issue #444: a restart takes a session's holder with it while its sandbox runs on (lost); the
    web UI server that starts again resumes it (revive()). Resumed, it is still the session the
    orchestrator started: listed, read, and sent messages (ORC-72)."""
    from domain import sessions as web
    from services.sandbox.host import sessions as service
    monkeypatch.setattr(service, "hold", lambda folder, argv, cwd, env=None, size=None: None)
    monkeypatch.setattr(service.Session, "_attach", lambda self, start, tries=100: setattr(self, "pid", 4242))
    monkeypatch.setattr(service.Session, "_ctl", lambda self, message: None)
    monkeypatch.setattr(web.runs, "docker_ready", lambda: True)
    held = sessions.Sessions(session_daemon.dir, spawn=False)
    orchestrator = main.Orchestrator(held, run_id="ffffff", group="work", role="lead", env=dict(os.environ),
                                     polling=lambda env: None)
    started = held.run("/p", "run", "0a1b2c", task="go", parent="ffffff")["session"]
    with session_daemon.all.lock:  # its holder went with the restart, without a word
        lost = session_daemon.all.get(started["id"])
        lost.revive = True
        lost._end(-1)
    web.revive(web.sync())  # the web UI server, started again, resumes what the daemon lost
    [listed] = orchestrator.list_()
    assert (listed["run_id"], listed["status"]) == ("0a1b2c", "starting") and listed["id"] != started["id"]
    assert orchestrator.read("0a1b2c")["session"]["id"] == listed["id"]
    assert orchestrator.handle("send", {"id": "0a1b2c", "text": "carry on"})["id"] == listed["id"]
