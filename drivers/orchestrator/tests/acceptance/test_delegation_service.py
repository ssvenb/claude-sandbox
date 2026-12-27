"""REQUIREMENTS.md › Plugins › orchestrator › Tools, › Delegation service and › Sessions it starts,
and SECURITY.md › Plugins › orchestrator: the delegation service as an orchestrator's agent reaches
it (its MCP server's tools, and raw requests with its container's key), and as its own process.

Fixtures of the delegation service's acceptance tests: the service at its address and the orchestrator
driver that does the work (drivers/orchestrator, ORC-295), each a process of its own, asked for a run's own as a run's host stage asks it, a session daemon of the test's own
holding real processes (tests/stubs/chat_run.py stands in for a run), and the agent's side as the
container has it: the plugin's MCP server (plugins/orchestrator/bin/orchestrator-mcp) with the
container's token and the service's address (SBX-36: acceptance/delegation_service.py's Container).

Projects app (group work) and blog (group home). Roles: lead (the orchestrator's: it orchestrates
work, ORC-222), coder, reviewer, boss (it orchestrates work too), homelead (it orchestrates home only)
and plugged (the orchestrator plugin enabled for work, but it orchestrates nothing).
"""
import json
import os
import subprocess
import sys
import time

import pytest
from support.harness import REPO

from acceptance.delegation_service import DELEGATION, Container, Delegating, reaching, run_env
from acceptance.planning import Planner
from acceptance.polling import Served
from acceptance.services import (POLL, SANDBOX, Hold, host_environment, let_go, needs_services, open_run, prepare,
                                 service_daemon)
from acceptance.services import until as waiting
from interfaces.driver.host import sessions

STUB = REPO / "tests/stubs/chat_run.py"
MCP = REPO / "plugins/orchestrator/bin/orchestrator-mcp"


def orchestrating(*groups):
    """A role that orchestrates `groups` (ORC-222: `groupSettings.<group>.orchestrates`), whether or
    not the orchestrator plugin is enabled for it (ORC-224): here it is not."""
    return {"groupSettings": {g: {"orchestrates": True} for g in groups}}


def plugged(*groups):
    """A role with the orchestrator plugin enabled for `groups` that orchestrates none of them."""
    return {"groupSettings": {g: {"plugins": {"orchestrator": {"enabled": True}}} for g in groups}}


ROLES = {"lead": orchestrating("work"), "coder": {}, "reviewer": {}, "boss": orchestrating("work"),
         "homelead": orchestrating("home"), "plugged": plugged("work")}


def done(read) -> bool:
    """Whether a new session is done with its task: idle, having said something. It is idle for a moment before as well, once it has started and has not taken its task yet."""
    return read["session"]["status"] == "idle" and bool(read["session"]["said"])


class Agent:
    """The orchestrator's agent: its MCP server in the run's container (`.container`)."""

    def __init__(self, container, *args):
        self.container = container
        self.proc = subprocess.Popen([sys.executable, str(MCP), *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     text=True, env=container.env())
        self.calls, self.reached = iter(range(1, 10**6)), False

    def send(self, method, **params):
        mine = next(self.calls)
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": mine, "method": method, "params": params}) + "\n")
        self.proc.stdin.flush()
        return mine

    def receive(self, mine):
        while (reply := json.loads(self.proc.stdout.readline()))["id"] != mine:
            pass
        return reply

    def rpc(self, method, **params):
        return self.receive(self.send(method, **params))

    def tool(self, name, **arguments):
        """(its answer, whether it is an error)."""
        if not self.reached:
            self.reached = True
            reaching(self.tool)
        result = self.rpc("tools/call", name=name, arguments=arguments)["result"]
        text = result["content"][0]["text"]
        return (text if result.get("isError") else json.loads(text)), bool(result.get("isError"))

    def until(self, sid, test, within=20):
        read = None
        for _ in range(within * 20):
            read, _ = self.tool("read_session", id=sid)
            if test(read):
                return read
            time.sleep(0.05)
        raise AssertionError(f"still: {read}")

    def close(self):
        if self.proc.poll() is None:
            self.proc.stdin.close()
            self.proc.wait(10)


@pytest.fixture
def world(tmp_path, short_tmp, monkeypatch, request, docker_env):
    """`world.open(run_id=…, role=…, roles=…, max_sessions=…)`: a run (group work) opened on HOME's
    delegation service by the driver and its requests taken (ORC-61, ORC-216), and its agent (an
    Agent); `world.close(run_id)` has them taken no longer, as a run's host stage does at its end
    (ORC-62); `world.held`: the session daemon's client; `world.driver`: the driver's side."""
    needs_services()
    (tmp_path / "projects").mkdir()
    for name, group in (("app", "work"), ("blog", "home")):
        (tmp_path / f"projects/{name}.json").write_text(json.dumps({"group": group}))
    (tmp_path / "roles.json").write_text(json.dumps(ROLES))
    (tmp_path / "settings.json").write_text(json.dumps({"groups": ["work", "home"]}))
    (tmp_path / "groups").mkdir()
    for g in ("work", "home"):
        (tmp_path / f"groups/{g}.json").write_text("{}")
    home = short_tmp / "home"
    for name, value in docker_env.items():  # the services' Docker, in whose containers the runs' processes are (SBX-32)
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("PATH", f"{docker_env['PATH'].split(':')[0]}:/usr/bin:/bin")
    monkeypatch.setenv("SANDBOX_SESSIONS_IDLE", "30")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("SANDBOX_SETTINGS_DIR", str(tmp_path))  # the sandbox's, by its environment file, as the runs' (USR-24)
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    monkeypatch.delenv("SANDBOX_DELEGATION_DIR", raising=False)
    host_environment(home, os.environ)
    prepare(home, dict(os.environ))  # the service key (SVC-29)
    # HOME's session daemon (INST-141): the sandbox service's, started as its unit would (INST-142: no
    # process of the sandbox starts one) where the checkout declares it.
    # The user's executor for the runs' plans (USR-02) is the test's own: beside the polling service there is another, a real one or a stand-in (test_kept_runs.py).
    request.addfinalizer(Planner(home).stop)
    daemon = service_daemon(home, SANDBOX, {**os.environ, "STUB_BOOT": "0.01", "STUB_DIR": str(tmp_path)}, executor=False)  # what the stand-in run goes by is in its container's environment
    if daemon is not None:
        request.addfinalizer(daemon.stop)
    # HOME's polling service, which a wait reads its projects' views from (ORC-97), as its unit has it
    # answer (POLL-01: no client starts it) where the checkout declares it.
    polling = service_daemon(home, POLL, dict(os.environ))
    if polling is not None:
        request.addfinalizer(polling.stop)
    held = sessions.connect()
    env = {**os.environ, "STUB_BOOT": "0.01", "STUB_DIR": str(tmp_path)}
    agents = []

    class World:
        pass
    w = World()
    w.held, w.tmp, w.env, w.polling = held, tmp_path, env, polling

    def cleanup():
        for a in agents:
            a.close()
        if getattr(w, "service", None) is not None:
            w.service.stop()
        try:
            for s in held.list():
                held.remove(s["id"])
        except Exception:  # noqa: BLE001 - HOME's sandbox service, gone before
            pass
    request.addfinalizer(cleanup)
    w.service = Delegating(home, command=[sys.executable, str(STUB)], set={"LOOK": 0.05})
    w.driver = w.service.driver

    def open_(run_id="abc123", role="lead", roles=(), max_sessions=3, agent_args=()):
        agents.append(Agent(w.driver.open(run_id, run_env(env, role=role), max_sessions=max_sessions, roles=roles), *agent_args))
        return agents[-1]

    def close(run_id="abc123"):
        w.driver.close(run_id)

    w.open, w.close = open_, close
    yield w


@pytest.fixture
def served(short_tmp, docker_env):
    """HOME's delegation service as its container starts it and orchestrator driver as its user unit does, each a
    process of its own (acceptance/delegation_service.py's Delegating); `served.home` their HOME."""
    needs_services()
    home = short_tmp / "svc-home"
    home.mkdir()
    env = {k: v for k, v in os.environ.items() if k not in ("INVOCATION_ID", "XDG_CONFIG_HOME", "SANDBOX_DELEGATION_DIR",
                                                             "XDG_STATE_HOME")}
    env.update(docker_env, HOME=str(home))
    host_environment(home, env)
    prepare(home, env)  # the service key (SVC-29)
    # HOME's session daemon, which the orchestrator driver uses (INST-142: it starts none): the sandbox
    # service's, started as its unit would where the checkout declares it.
    daemon = service_daemon(home, SANDBOX, env)
    both = Delegating(home, env)
    both.home = home
    yield both
    both.stop()
    if daemon is not None:
        daemon.stop()


TOOLS = {  # ORC-55: each tool, its arguments, and those it needs
    "group": ([], []),
    "start_session": (["project", "role", "task", "branch", "base", "target", "effort"], ["project", "role", "task"]),
    "list_sessions": ([], []),
    "read_session": (["id", "after"], ["id"]),
    "send_message": (["id", "text"], ["id", "text"]),
    "answer_question": (["id", "question", "answers"], ["id", "question", "answers"]),
    "interrupt_session": (["id"], ["id"]),
    "stop_session": (["id"], ["id"]),
    "resume_session": (["id"], ["id"]),
    "delete_session": (["id"], ["id"]),
    "wait_sessions": (["ids", "timeout"], []),
    "create_branch": (["project"], ["project"]),
    "merge_pull_request": (["project", "number"], ["project", "number"]),
}


def ended(agent, sid):
    agent.tool("stop_session", id=sid)
    return agent.until(sid, lambda r: r["session"]["status"] == "ended")


# --- ORC-55: the tools ---------------------------------------------------------------------------

def test_ORC_55_the_mcp_server_orchestrator_has_the_tools_with_their_arguments(world):
    """ORC-55: start_session takes `base` and `target` too; create_branch {project} and
    merge_pull_request {project, number} follow wait_sessions."""
    agent = world.open()
    assert agent.rpc("initialize", protocolVersion="2025-03-26")["result"]["serverInfo"]["name"] == "orchestrator"
    tools = {t["name"]: t["inputSchema"] for t in agent.rpc("tools/list")["result"]["tools"]}
    assert list(tools) == list(TOOLS)
    for name, (args, needed) in TOOLS.items():
        assert sorted((tools[name].get("properties") or {})) == sorted(args), name
        assert sorted(tools[name].get("required") or []) == sorted(needed), name


# --- ORC-57: read_session ------------------------------------------------------------------------

def test_ORC_57_read_session_returns_status_events_open_question_and_next(world):
    """ORC-57: its status, its events from `after` on (from the first without it), its open
    question, and `next`, from which a read returns only what it has not returned yet."""
    agent = world.open()
    started, failed = agent.tool("start_session", project="app", role="coder", task="ask which database")
    assert not failed, started
    sid = started["id"]
    read = agent.until(sid, lambda r: r["question"] and r["session"]["status"] == "question")
    assert read["events"][0] == {"type": "user", "text": "ask which database"}  # from the first
    assert read["question"]["questions"][0]["options"] == ["SQLite", "Postgres"]
    agent.tool("answer_question", id=sid, question=read["question"]["id"], answers={"Which database?": "SQLite"})
    idle = agent.until(sid, done)
    assert idle["question"] is None
    later, _ = agent.tool("read_session", id=sid, after=read["next"])
    assert later["events"] and later["events"][-1] == idle["events"][-1]  # from `after` on
    assert {"type": "user", "text": "ask which database"} not in later["events"]
    nothing, _ = agent.tool("read_session", id=sid, after=idle["next"])
    assert nothing["events"] == [] and nothing["next"] == idle["next"]


# --- ORC-65, ORC-73: whom it may start -----------------------------------------------------------

@pytest.mark.parametrize("roles", [[], ["coder", "boss"]], ids=["roles-unset", "roles-lists-it"])
def test_ORC_65_ORC_73_start_session_refuses_a_role_that_orchestrates_the_group(world, roles):
    """ORC-65, ORC-73, ORC-222: boss orchestrates work: refused, `roles` listing it or not, and
    nothing started."""
    agent = world.open(roles=roles)
    refusal, failed = agent.tool("start_session", project="app", role="boss", task="lead it")
    assert failed, refusal
    assert world.held.list() == []


@pytest.mark.parametrize("roles", [[], ["lead", "coder"]], ids=["roles-unset", "roles-lists-it"])
def test_ORC_65_ORC_73_start_session_refuses_the_orchestrators_own_role(world, roles):
    """ORC-65, ORC-73: its own role, never."""
    agent = world.open(roles=roles)
    refusal, failed = agent.tool("start_session", project="app", role="lead", task="x")
    assert failed, refusal
    assert world.held.list() == []


def test_ORC_65_ORC_73_a_role_that_orchestrates_another_group_only_may_be_started(world):
    """ORC-73: homelead orchestrates group home, not work: a role like any other here."""
    agent = world.open()
    started, failed = agent.tool("start_session", project="app", role="homelead", task="hi")
    assert not failed, started


@pytest.mark.parametrize("roles", [[], ["coder", "plugged"]], ids=["roles-unset", "roles-lists-it"])
def test_ORC_65_ORC_73_ORC_222_a_role_with_the_orchestrator_plugin_enabled_that_does_not_orchestrate_may_be_started(world, roles):
    """ORC-65, ORC-73, ORC-222: plugged has the orchestrator plugin enabled for work but its
    `orchestrates` for work is unset (false): it does not orchestrate the group, so the orchestrator
    may start it like any other role."""
    agent = world.open(roles=roles)
    started, failed = agent.tool("start_session", project="app", role="plugged", task="hi")
    assert not failed, started


def test_ORC_65_ORC_73_resume_session_refuses_a_session_whose_role_now_orchestrates_the_group(world):
    """ORC-65, ORC-73, ORC-222: a coder session it started and that ended; coder then orchestrates
    work: its resume is refused, `roles` listing coder, and it stays ended."""
    agent = world.open(roles=["coder", "reviewer"])
    started, _ = agent.tool("start_session", project="app", role="coder", task="hi")
    agent.until(started["id"], done)
    ended(agent, started["id"])
    (world.tmp / "roles.json").write_text(json.dumps({**ROLES, "coder": orchestrating("work")}))
    refusal, failed = agent.tool("resume_session", id=started["run_id"])
    assert failed, refusal
    assert all(s["exit"] is not None for s in world.held.list())


def test_ORC_65_a_project_outside_the_group_and_a_role_outside_roles_are_refused(world):
    """ORC-65."""
    agent = world.open(roles=["coder"])
    assert agent.tool("start_session", project="blog", role="coder", task="x")[1]
    assert agent.tool("start_session", project="app", role="reviewer", task="x")[1]
    assert world.held.list() == []


def test_ORC_65_a_session_another_orchestrator_started_is_refused_to_every_tool(world):
    """ORC-65: delete_session's id and wait_sessions' ids included."""
    other = world.open(run_id="def456")
    theirs, _ = other.tool("start_session", project="app", role="coder", task="hi")
    agent = world.open()
    for tool, args in (("read_session", {"id": theirs["id"]}), ("send_message", {"id": theirs["id"], "text": "x"}),
                       ("stop_session", {"id": theirs["id"]}), ("resume_session", {"id": theirs["id"]}),
                       ("interrupt_session", {"id": theirs["id"]}), ("delete_session", {"id": theirs["id"]}),
                       ("wait_sessions", {"ids": [theirs["id"]], "timeout": 0})):
        assert agent.tool(tool, **args)[1], tool
    assert [s["id"] for s in world.held.list()] == [theirs["id"]]


def test_ORC_65_start_and_resume_beyond_max_sessions_are_refused(world):
    """ORC-65: no more than maxSessions of its sessions running at once, by a start or a resume."""
    agent = world.open(max_sessions=1)
    first, _ = agent.tool("start_session", project="app", role="coder", task="one")
    agent.until(first["id"], done)
    assert agent.tool("start_session", project="app", role="coder", task="two")[1]
    ended(agent, first["id"])
    second, failed = agent.tool("start_session", project="app", role="coder", task="two")
    assert not failed, second
    assert agent.tool("resume_session", id=first["run_id"])[1]


# --- ORC-159: what the service refuses a run's container ------------------------------------------

def line(op, **args):
    return json.dumps({"v": 2, "op": op, "args": args}).encode() + b"\n"


# ORC-159's refusals (ORC-216: one naming no tool of ORC-55 with the kind unknown_op, every other with bad_request).
@pytest.mark.parametrize("request_line, kind", [
    (line("frobnicate"), "unknown_op"),                                                # no tool
    (line("start", project="app", role="coder", task="x"), "unknown_op"),             # a name of before: no tool
    (line("list_sessions", project="app"), "bad_request"),                            # an argument it does not take
    (line("start_session", project="app", role="coder", task="x", force=True), "bad_request"),
    (line("start_session", project="app", role="coder"), "bad_request"),              # lacks one it needs
    (line("send_message", text="x"), "bad_request"),
    (line("start_session", project="app", role="coder", task=""), "bad_request"),     # empty
    (line("send_message", id="s1", text=""), "bad_request"),
    (line("start_session", project="app", role="coder", task="x" * 100_001), "bad_request"),  # longer than 100,000 characters
    (line("send_message", id="s1", text="y" * 100_001), "bad_request"),
    (line("wait_sessions", ids=[]), "bad_request"),                                   # not a list of 1 to 100 ids
    (line("wait_sessions", ids=[f"s{n}" for n in range(101)]), "bad_request"),
    (line("wait_sessions", ids="s1"), "bad_request"),
    (line("start_session", project=".app", role="coder", task="x"), "bad_request"),   # not a name
    (line("start_session", project="-app", role="coder", task="x"), "bad_request"),
    (line("start_session", project="a" * 101, role="coder", task="x"), "bad_request"),
    (line("start_session", project="app", role="co der", task="x"), "bad_request"),
    (line("start_session", project="app", role="../coder", task="x"), "bad_request"),
    (line("start_session", project="app", role="", task="x"), "bad_request"),
], ids=lambda b: b if isinstance(b, str) else
   json.loads(b)["op"] + ":" + ",".join(f"{k}={str(v)[:12]}" for k, v in json.loads(b)["args"].items()))
def test_ORC_159_ORC_216_a_malformed_request_of_the_runs_container_is_refused(world, request_line, kind):
    """ORC-159, ORC-216, SVC-20: past the MCP server's checks, straight at the service's address: refused, a
    request naming no tool with the kind unknown_op, every other with bad_request; nothing started."""
    agent = world.open()
    answer = agent.container.raw(request_line)
    assert "error" in answer and "ok" not in answer, answer
    assert answer["error"].get("kind") == kind, f"ORC-216: {answer}"
    assert world.held.list() == []


def test_ORC_159_names_and_texts_at_their_limits_are_taken_for_their_shape(world):
    """ORC-159, ORC-216: a 100-character name and a 100,000-character text are no malformed request:
    what is refused then is the project (no project of the group, ORC-65), not the request's shape:
    no kind of ORC-159's refusals (bad_request, unknown_op)."""
    agent = world.open()
    answer = agent.container.raw(line("start_session", project="a" * 100, role="coder", task="x" * 100_000))
    assert "error" in answer and "ok" not in answer, answer
    assert answer["error"].get("kind") not in ("bad_request", "unknown_op"), \
        f"ORC-159: a request of a good shape refused for its shape: {answer}"
    assert world.held.list() == []


# --- ORC-71, ORC-72, ORC-80: sessions across its runs -----------------------------------------------

def test_ORC_71_the_sessions_it_started_keep_running_when_the_orchestrator_run_ends(world):
    """ORC-71: its run's host stage has its requests taken no longer at the run's end (it was stopped, its agent
    exited, it failed); the sessions run on."""
    agent = world.open()
    started, _ = agent.tool("start_session", project="app", role="coder", task="hi")
    agent.until(started["id"], done)
    world.close()
    time.sleep(1)
    assert world.held.get(started["id"])["exit"] is None


def test_ORC_72_ORC_80_a_resumed_orchestrator_lists_its_sessions_and_resumes_an_ended_one(world):
    """ORC-72: the same run id opened again: list_sessions returns the sessions it started before,
    running and ended. ORC-80: resume_session starts an ended one again where it left off; one that
    still runs is left as it is."""
    agent = world.open()
    gone, _ = agent.tool("start_session", project="app", role="coder", task="one")
    agent.until(gone["id"], done)
    ended(agent, gone["id"])
    running, _ = agent.tool("start_session", project="app", role="reviewer", task="two")
    agent.until(running["id"], done)
    world.close()

    again = world.open()  # the same run, resumed
    listed, _ = again.tool("list_sessions")
    assert {(s["run_id"], s["status"] == "ended") for s in listed} == {(gone["run_id"], True), (running["run_id"], False)}

    resumed, failed = again.tool("resume_session", id=gone["run_id"])
    assert not failed, resumed
    assert resumed["run_id"] == gone["run_id"] and resumed["status"] != "ended"
    before = sorted(s["id"] for s in world.held.list())
    same, failed = again.tool("resume_session", id=running["id"])
    assert not failed and same["id"] == running["id"]
    assert sorted(s["id"] for s in world.held.list()) == before  # nothing new started
    assert world.held.get(running["id"])["exit"] is None


# --- ORC-96, ORC-98, ORC-158, ORC-102: wait_sessions ------------------------------------------------

def test_ORC_96_ORC_98_a_wait_answers_a_change_with_id_run_id_status_and_next(world):
    """ORC-96: answered once one of the sessions it waits on changed; ORC-98: each changed one's id,
    run id, status and `next` (ORC-57)."""
    agent = world.open()
    started, _ = agent.tool("start_session", project="app", role="coder", task="ask which database")
    sid = started["id"]
    seen = None
    for _ in range(20):
        changed, failed = agent.tool("wait_sessions", ids=[sid], timeout=5)
        assert not failed, changed
        if changed and changed[-1]["status"] == "question":
            seen = changed[-1]
            break
        agent.tool("list_sessions")  # another tool between: the next wait waits anew (ORC-112)
    assert seen is not None
    assert {"id", "run_id", "status", "next"} <= set(seen)
    assert (seen["id"], seen["run_id"]) == (sid, started["run_id"])
    assert seen["next"] == agent.tool("read_session", id=sid)[0]["next"]


def test_ORC_96_ORC_98_a_wait_with_no_change_answers_an_empty_list_once_its_timeout_has_passed(world):
    """ORC-96, ORC-98."""
    agent = world.open()
    agent.tool("list_sessions")  # its MCP server is up: its start is no part of the wait
    began = time.monotonic()
    changed, failed = agent.tool("wait_sessions", timeout=1)
    took = time.monotonic() - began
    assert (changed, failed) == ([], False)
    assert 1 <= took < 5


def answered(agent):
    """A new session's id, and a wait's answer that it changed (it is idle, and stays so): the next
    call is the first after that answer (ORC-112)."""
    sid = agent.tool("start_session", project="app", role="coder", task="look around")[0]["id"]
    agent.until(sid, done)
    entries, failed = agent.tool("wait_sessions", ids=[sid], timeout=5)
    assert not failed and [(e["id"], e["status"]) for e in entries] == [(sid, "idle")], entries
    return sid, entries


def test_ORC_112_a_wait_sent_1_s_after_the_previous_answer_waits_anew(world):
    """ORC-112 (0.5 s): a wait sent 1 s after the previous answer, nothing called in between and nothing
    changed, was not sent in the same message: it waits for its own timeout and answers []."""
    agent = world.open()
    sid, before = answered(agent)
    time.sleep(1)
    began = time.monotonic()
    changed, failed = agent.tool("wait_sessions", ids=[sid], timeout=2)
    took = time.monotonic() - began
    assert (changed, failed) == ([], False), \
        f"ORC-112: a wait 1 s after the previous answer {before} was given it again, after {took:.2f}s: {changed}"
    assert took >= 2, f"ORC-112: it did not wait for its timeout: answered after {took:.2f}s"


def test_ORC_113_the_window_counts_from_the_answer_not_from_its_repeats(world):
    """ORC-113 (0.5 s): however many waits ORC-112 answered since, a wait sent more than 0.5 s after the
    last answer that reported a change is not given that answer again. Each wait is sent straight after
    the one before; the time is taken from that answer's arrival, so a slow runner only adds to it."""
    agent = world.open()
    sid, before = answered(agent)
    since = time.monotonic()
    after = 0
    while after <= 0.5:
        after = time.monotonic() - since
        changed, failed = agent.tool("wait_sessions", ids=[sid], timeout=0)
        assert not failed, changed
        if not changed:
            break  # past the window in the service, which answered a moment before `since`
    assert changed == [], f"ORC-113: a wait {after:.2f}s after the answer {before} was given it again: {changed}"


def test_ORC_112_waits_sent_straight_after_one_another_get_the_previous_answer_at_once(world):
    """ORC-112 (#265): waits sent as one message's are, each straight after the one before, get the
    previous answer's entries at once: none blocks for its timeout. A runner that stalls past the 0.5 s
    between two of them makes the later one wait anew, rightly: hence three tries, each on a session of
    its own."""
    agent = world.open()
    tries = []
    for _ in range(3):
        sid, before = answered(agent)
        began = time.monotonic()
        again = [agent.tool("wait_sessions", ids=[sid], timeout=5) for _ in range(2)]
        took = time.monotonic() - began
        if again == [(before, False)] * 2 and took < 5:
            return
        tries.append(f"{again} after {took:.2f}s, not {before}")
    raise AssertionError("ORC-112: not the previous answer's entries at once: " + "; ".join(tries))


def paced(world, seconds) -> None:
    """The stand-in run takes `seconds` for each word it says. Its container has no variable of the run's (USR-02), so its program sets it."""
    program = world.tmp / "paced.py"
    program.write_text(f"import os, sys\nos.environ['STUB_PACE'] = '{seconds}'\nos.execv(sys.executable, [sys.executable, {str(STUB)!r}, *sys.argv[1:]])\n")
    world.service.orchestrator.command([sys.executable, str(program)])


def test_ORC_97_new_events_alone_do_not_end_a_wait(world):
    """ORC-97: a session that only has new events (tool calls, results, text) while its status stays
    `working`, with no new question and no pull request, does not count as changed: the wait runs to
    its timeout and answers []."""
    paced(world, 0.4)  # the stub's turn streams its events slowly, staying `working`
    agent = world.open()
    sid = agent.tool("start_session", project="app", role="coder", task="long work")[0]["id"]
    agent.until(sid, lambda r: r["session"]["status"] == "working")
    agent.tool("wait_sessions", ids=[sid], timeout=0)  # takes in what changed up to now (ORC-99)
    before = agent.tool("read_session", id=sid)[0]  # another tool between: the next wait waits anew (ORC-112)
    began = time.monotonic()
    changed, failed = agent.tool("wait_sessions", ids=[sid], timeout=4)
    took = time.monotonic() - began
    after = agent.tool("read_session", id=sid, after=before["next"])[0]
    assert after["session"]["status"] == "working" and after["events"], after  # it had new events, nothing else
    assert (changed, failed) == ([], False), f"answered after {took:.1f}s with {changed}"
    assert took >= 4


def settled(agent, sid):
    """Waits on `sid` until no change of it is left unreported (ORC-99): its status as it is now seen."""
    for _ in range(40):
        changed, _ = agent.tool("wait_sessions", ids=[sid], timeout=0)
        agent.tool("list_sessions")  # another tool between: the next wait waits anew (ORC-112)
        if not changed:
            return
    raise AssertionError("it kept changing")


def test_ORC_217_ORC_97_a_session_turning_working_after_send_message_is_no_change_but_its_next_change_is(world):
    """ORC-217: after the orchestrator's send_message to an idle session, its change to `working` does
    not end a wait; the change after it (to `idle`, once interrupted) still does (ORC-97)."""
    agent = world.open()
    sid = agent.tool("start_session", project="app", role="coder", task="look around")[0]["id"]
    agent.until(sid, done)
    settled(agent, sid)
    assert not agent.tool("send_message", id=sid, text="long work")[1]
    agent.until(sid, lambda r: r["session"]["status"] == "working")  # its "long" turn: working until interrupted
    changed, failed = agent.tool("wait_sessions", ids=[sid], timeout=2)
    assert (changed, failed) == ([], False), f"ORC-217: the working after send_message counted: {changed}"
    agent.tool("interrupt_session", id=sid)
    agent.until(sid, done)
    changed, _ = agent.tool("wait_sessions", ids=[sid], timeout=5)
    assert [(c["id"], c["status"]) for c in changed] == [(sid, "idle")], \
        f"ORC-217: the change after the working must still count: {changed}"


def test_ORC_217_a_session_turning_working_after_answer_question_is_no_change_but_its_next_change_is(world):
    """ORC-217: after the orchestrator's answer_question, the session's change to `working` (while it
    says its reply) does not end a wait; its change to `idle` after does."""
    paced(world, 1)  # its reply to the answer streams over 3 s: working meanwhile
    agent = world.open()
    sid = agent.tool("start_session", project="app", role="coder", task="ask which database")[0]["id"]
    read = agent.until(sid, lambda r: r["session"]["status"] == "question" and r.get("question"), within=40)
    settled(agent, sid)
    assert not agent.tool("answer_question", id=sid, question=read["question"]["id"],
                          answers={"Which database?": "SQLite"})[1]
    agent.until(sid, lambda r: r["session"]["status"] == "working", within=5)
    changed, failed = agent.tool("wait_sessions", ids=[sid], timeout=0)
    still = agent.tool("read_session", id=sid)[0]["session"]["status"]
    assert still == "working", "the reply ended before the wait: nothing tested"
    assert (changed, failed) == ([], False), f"ORC-217: the working after answer_question counted: {changed}"
    agent.until(sid, done)
    changed, _ = agent.tool("wait_sessions", ids=[sid], timeout=5)
    assert [(c["id"], c["status"]) for c in changed] == [(sid, "idle")], changed


def test_ORC_217_a_session_starting_after_resume_session_is_no_change_but_its_next_change_is(world):
    """ORC-217: after the orchestrator's resume_session, the session's `starting` (its boot held by
    the stub's `hold` file) does not end a wait; its change to `idle` once booted does."""
    agent = world.open()
    started = agent.tool("start_session", project="app", role="coder", task="look around")[0]
    sid = started["id"]
    agent.until(sid, done)
    ended(agent, sid)
    settled(agent, sid)
    (world.tmp / "hold").touch()
    try:
        resumed, failed = agent.tool("resume_session", id=started["run_id"])
        assert not failed, resumed
        agent.until(resumed["id"], lambda r: r["session"]["status"] == "starting")
        changed, failed = agent.tool("wait_sessions", timeout=2)
        assert (changed, failed) == ([], False), f"ORC-217: the starting after resume_session counted: {changed}"
    finally:
        (world.tmp / "hold").unlink()
    agent.until(resumed["id"], lambda r: r["session"]["status"] == "idle")
    changed, _ = agent.tool("wait_sessions", timeout=5)
    assert [(c["id"], c["status"]) for c in changed] == [(resumed["id"], "idle")], changed


@pytest.fixture
def ci(world, short_tmp, monkeypatch):
    """`ci(status)`: the CI of pull request 7 (branch fix/x) of project app, as HOME's polling service
    (a stand-in job's: the plugins are tested on their own) has it in app's view, called again."""
    if world.polling is not None:
        world.polling.stop()  # the test's own in its place
    served = Served(short_tmp, monkeypatch, world.env)  # the run's environment: the one its views are read with
    served.world.project("app", sources=(("github", "pulls", 3600),))

    def set_(status):
        served.world.answer("app", "github", "pulls", {"lists": [{"title": "Pull requests", "items": [
            {"url": "https://github.com/o/app/pull/7", "title": "Fix", "branch": "fix/x", "status": status}]}]})
        served.client().refresh("app")
    set_("pending")
    served.client().get("app")
    yield set_
    served.stop()


def during(agent, ids, timeout, change):
    """A wait on `ids` (the next after another tool: ORC-112) during which, once the service had
    their project's view, `change()` happens: its answer."""
    agent.tool("list_sessions")
    mine = agent.send("tools/call", name="wait_sessions", arguments={"ids": ids, "timeout": timeout})
    time.sleep(1.5)
    change()
    result = agent.receive(mine)["result"]
    assert not result.get("isError"), result
    return json.loads(result["content"][0]["text"])


def idle(agent, *sids):
    for s in sids:
        agent.until(s, done)
        settled(agent, s)


def test_ORC_97_a_pull_requests_ci_is_no_change(world, ci):
    """ORC-97 (changed): the CI of the open pull request on a session's branch counts no more: its
    turning `fail`, `pending` or `ok` ends no wait."""
    agent = world.open()
    sid = agent.tool("start_session", project="app", role="coder", task="look around", branch="fix/x")[0]["id"]
    idle(agent, sid)
    for status in ("fail", "pending", "fail", "ok"):
        changed = during(agent, [sid], 4, lambda: ci(status))
        assert changed == [], f"ORC-97: the pull request's CI turning {status} counted as a change: {changed}"


def test_ORC_98_ORC_217_an_answer_names_no_pull_request_nor_its_ci(world, ci):
    """ORC-98 (changed): each changed session's id, run id, status and `next`, and nothing of the pull
    request on its branch, though its project's view has one with green CI; ORC-217: the change after
    the orchestrator's own send_message is what counts, not the CI."""
    agent = world.open()
    sid = agent.tool("start_session", project="app", role="coder", task="look around", branch="fix/x")[0]["id"]
    idle(agent, sid)
    during(agent, [sid], 4, lambda: ci("ok"))  # the service has app's view: its pull request's CI green
    agent.tool("list_sessions")
    assert not agent.tool("send_message", id=sid, text="long work")[1]
    agent.until(sid, lambda r: r["session"]["status"] == "working")
    agent.tool("interrupt_session", id=sid)
    agent.until(sid, done)
    changed, _ = agent.tool("wait_sessions", ids=[sid], timeout=5)
    assert [(c["id"], c["status"]) for c in changed] == [(sid, "idle")], changed
    assert set(changed[0]) == {"id", "run_id", "status", "next"}, \
        f"ORC-98: the answer has more than id, run id, status and next: {changed[0]}"


def test_ORC_158_a_second_wait_answers_the_open_one_at_once_with_an_empty_list(world):
    """ORC-158: two of the orchestrator's waits (its agent's MCP server and another in the same
    container): the newer answers the open one at once, with []."""
    agent = world.open()
    other = Agent(agent.container)
    try:
        for one in (agent, other):
            one.tool("list_sessions")  # its MCP server is up: else the other's wait could be the first to come
        began = time.monotonic()
        first = agent.send("tools/call", name="wait_sessions", arguments={"timeout": 60})
        time.sleep(1)  # open in the service
        assert other.tool("wait_sessions", timeout=3) == ([], False)
        result = agent.receive(first)["result"]
        assert json.loads(result["content"][0]["text"]) == []
        assert time.monotonic() - began < 15  # not its 60 s
    finally:
        other.close()


def test_ORC_102_for_an_agent_with_a_tool_call_limit_a_wait_lasts_at_most_that_less_15_s(world):
    """ORC-102: the agent gives a tool call 20 s whatever it is told (--agent-limit): a wait naming
    600 s, or none, is answered within 5 s."""
    agent = world.open(agent_args=("--agent-limit", "20"))
    agent.tool("list_sessions")  # its MCP server is up: its start is no part of the wait
    for args in ({"timeout": 600}, {}):
        began = time.monotonic()
        assert agent.tool("wait_sessions", **args) == ([], False)
        assert time.monotonic() - began <= 5 + 1.5, args


# --- the service as a process: ORC-161, SEC-59, ORC-77, ORC-64 ---------------------------------------

def test_ORC_161_a_second_service_at_the_same_address_stops_with_status_1_leaving_the_first(delegation_home):
    """ORC-161, SVC-74: both started as its container starts the service, in one HOME (their address the same): the
    second stops with an error message and exit status 1, the first answers on."""
    first = delegation_home.delegation()
    assert first.running(), f"ORC-59: nothing answers at {first.address}:\n{first.said()}"
    second = delegation_home.delegation()
    assert second.ended() == 1, second.said()
    assert second.said().strip()  # an error message
    assert first.proc.poll() is None and first.answers()


def test_SEC_59_a_service_directory_that_is_a_link_stops_the_service_naming_sudo_rm(delegation_home):
    """SEC-59: the directory (HOME's, ORC-59) a link: an error naming `sudo rm -r` of it, exit status
    1, nothing listening there."""
    target = delegation_home.path / "elsewhere"
    target.mkdir(mode=0o700)
    root = delegation_home.path / ".local/state/claude-sandbox/delegation"
    root.parent.mkdir(parents=True, exist_ok=True)
    root.symlink_to(target)
    d = delegation_home.delegation()
    assert d.ended() == 1, f"SEC-59: it did not stop with exit status 1:\n{d.said()}"
    assert f"sudo rm -r {root}" in d.said()
    assert not [p for p in target.iterdir() if p.is_socket()]


def opening(tmp_path) -> dict:
    """A run's environment as its driver hands it with open_run: group work, role lead, the settings
    directory of the test's own."""
    settings = tmp_path / "settings"
    (settings / "projects").mkdir(parents=True, exist_ok=True)
    (settings / "projects/app.json").write_text(json.dumps({"group": "work"}))
    (settings / "roles.json").write_text(json.dumps(ROLES))
    (settings / "settings.json").write_text(json.dumps({"groups": ["work"]}))
    return run_env(os.environ, SANDBOX_SETTINGS_DIR=str(settings))


def refused(container) -> bool:
    """Whether the container's requests are taken no longer: one of a good shape, which the driver connected would have answered, is answered an error."""
    return "error" in container.ask("group")


def sockets(home) -> list:
    return [p for p in (home / ".local/state/claude-sandbox").rglob("*") if p.is_socket()]


def test_ORC_61_ORC_62_a_runs_requests_are_taken_from_delegation_serve_until_it_is_asked_no_longer(served, tmp_path):
    """ORC-61, ORC-62, ORC-216: the run open on the service and the orchestrator driver connected: before `delegation_serve` the request of the run's container is answered an error;
    after it, with the driver's result; `delegation_serve` answers nothing, and no socket is there for the run; after `close`, the run still open, an error again; asked once more (a resumed run), its result."""
    assert "ok" in open_run(served.home, "abc123", opening(tmp_path), DELEGATION[1], starter=dict(os.environ))
    container = Container(served.home, "abc123")
    assert refused(container), "ORC-61: a run's request was taken though nobody asked for it"
    for _ in range(2):
        assert not served.driver.call("delegation_serve", {"run": "abc123", "max_sessions": 1, "roles": []}), "ORC-216: delegation_serve answers something"
        assert container.taken(), f"ORC-61: {container.ask('group')}"
        assert sockets(served.home) == [], f"ORC-56: sockets: {sockets(served.home)}"
        served.driver.close("abc123")
        assert refused(container), "ORC-62: a run's request was taken after its end"


def test_ORC_61_a_run_whose_requests_nobody_has_taken_starts_nothing(world):
    """ORC-61, ORC-62: start_session of a run that is over, by its container's key, starts no session, though its shape is good and the driver is connected."""
    agent = world.open()
    assert not agent.tool("list_sessions")[1]
    world.close()
    said = agent.container.ask("start_session", project="app", role="coder", task="hi")
    assert "error" in said and "ok" not in said, f"ORC-62: {said}"
    assert world.held.list() == []


def test_ORC_77_a_runs_requests_are_taken_no_longer_within_10_s_once_its_process_is_gone(served, tmp_path):
    """ORC-77, SVC-34: a run opened by the driver, its requests taken; the connection that held it open ended with its
    process: by itself the service refuses them within 10 s (looked for until 25 s, for a slow machine), with the kind `refused` (SVC-31)."""
    container = served.driver.open("abc123", opening(tmp_path), max_sessions=1)
    assert container.taken(), container.ask("group")
    let_go(served.home, "abc123", DELEGATION[1])
    assert waiting(lambda: refused(container), 25, 0.1), "ORC-77: the requests of a run whose process is gone are taken still"
    assert container.ask("group")["error"].get("kind") == "refused", f"SVC-31: {container.ask('group')}"


def test_ORC_67_no_request_of_a_run_opened_without_its_starters_environment_is_taken(served, tmp_path):
    """ORC-67: a run the driver opened without its starter's environment (open_run's `starter`) would
    have sessions run with the run's own (its role, its group): delegation_serve refuses it with the
    kind `refused`, naming the starter's environment, and takes none of its requests."""
    assert "ok" in open_run(served.home, "abc123", opening(tmp_path), DELEGATION[1])
    answer = served.driver.ask("delegation_serve", {"run": "abc123", "max_sessions": 1, "roles": []})
    assert isinstance(answer, dict) and isinstance(answer.get("error"), dict), \
        f"ORC-67: a run opened without its starter's environment was served: {answer}"
    assert answer["error"].get("kind") == "refused", answer
    assert "starter" in answer["error"].get("message", ""), answer
    assert refused(Container(served.home, "abc123")), "ORC-67: its requests are taken all the same"


def test_ORC_64_a_restarted_service_takes_the_requests_of_running_runs_again_and_no_others(served, tmp_path):
    """ORC-64, SVC-37: two runs' requests taken, a third run open that asked for nothing; the service goes, one run's process ends meanwhile; started again, the service answers the container of the run
    still going, whose process takes hold of it, with the token and at the address it had; the other's, which nothing has held within 90 s of the start (SVC-37), it refuses, and the third's as before."""
    kept, lost = (served.driver.open(run, opening(tmp_path), max_sessions=1) for run in ("aaa111", "bbb222"))
    assert "ok" in open_run(served.home, "ccc333", opening(tmp_path), DELEGATION[1], starter=dict(os.environ))
    served.halt()
    for run in ("aaa111", "bbb222", "ccc333"):
        let_go(served.home, run, DELEGATION[1])
    served.start()
    held = [Hold(served.home, run, DELEGATION[1]).ok() for run in ("aaa111", "ccc333")]
    try:
        answer = kept.ask("group")
        assert answer.get("ok", {}).get("group") == "work", answer
        assert refused(Container(served.home, "ccc333")), "ORC-64: the requests of a run that asked for nothing are taken after the restart"
        assert waiting(lambda: refused(lost), 130, 0.5), "ORC-64: the requests of the run whose process ended are taken still"
        assert kept.taken(), "ORC-64: the requests of the run still going are taken no longer"
    finally:
        for h in held:
            h.let_go()


def test_ORC_59_which_runs_requests_it_takes_and_with_what_outlives_a_restart_in_another_environment(served, tmp_path):
    """ORC-59, ORC-64: a run's requests taken with 2 sessions at most and the roles coder and boss; the service started again with an XDG_STATE_HOME, an XDG_RUNTIME_DIR and a TMPDIR of its
    own takes them still, and with the same: what it tells the orchestrator driver that connects (ARCHITECTURE.md, `requests`); once taken no longer, a restart does not bring them back."""
    container = served.driver.open("abc123", opening(tmp_path), max_sessions=2, roles=["coder", "boss"])
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()

    def told() -> list:
        """What a driver that connects is told of the runs whose requests are taken; asked once the one connected is gone."""
        served.halt()
        served.service.start(**{name: str(elsewhere) for name in ("XDG_STATE_HOME", "XDG_RUNTIME_DIR", "TMPDIR")})
        hold = Hold(served.home, "abc123", DELEGATION[1]).ok()
        with served.driver.wire() as w:
            said = w.call("requests")
        served.orchestrator.start()
        holds.append(hold)
        return said["ok"]["runs"]
    holds = []
    try:
        [run] = told()
        assert (run["run"], run["max_sessions"], run["roles"]) == ("abc123", 2, ["coder", "boss"]), f"ORC-59: {run}"
        # The orchestrator driver takes the place of the one that looked, which the service may take for connected still for a moment (ORC-298).
        assert waiting(container.taken, 30, 0.2), f"ORC-59: {container.ask('group')}"
        assert not list(elsewhere.rglob("*delegation*")), f"ORC-59: it keeps something in {list(elsewhere.rglob('*'))}"
        served.driver.close("abc123")
        assert told() == [] and refused(container), "ORC-62: taken no longer, and taken again after a restart"
    finally:
        for h in holds:
            h.let_go()


# --- ORC-99, ORC-66 ------------------------------------------------------------------------------------

def test_ORC_99_the_first_wait_reports_at_once_what_changed_since_the_runs_requests_were_taken(world):
    """ORC-99: a session it started came to rest before its first `wait_sessions`: that one, which may last 300 s, answers with it, and long before its time."""
    agent = world.open()
    sid = agent.tool("start_session", project="app", role="coder", task="look around")[0]["id"]
    agent.until(sid, done)
    began = time.monotonic()
    changed, failed = agent.tool("wait_sessions", timeout=300)
    assert not failed and [c["id"] for c in changed] == [sid], f"ORC-99: {changed}"
    assert time.monotonic() - began < 150, "ORC-99: it waited though something had changed"


def test_ORC_66_names_and_text_of_a_request_are_data(world, tmp_path):
    """ORC-66: a task that reads like a shell command, an option and a request of its own reaches the session as it was sent, and does nothing else: no file is made, no other session started."""
    agent, mark = world.open(), tmp_path / "made-of-it"
    task = f"--branch main $(touch {mark}); `touch {mark}`\n{{\"v\":2,\"op\":\"stop_session\"}} | touch {mark} \u2713 '\""
    started, failed = agent.tool("start_session", project="app", role="coder", task=task)
    assert not failed, started
    read = agent.until(started["id"], done)
    assert read["events"][0] == {"type": "user", "text": task}, f"ORC-66: {read['events'][0]}"
    assert not mark.exists() and len(world.held.list()) == 1


# --- SVC-08, SEC-98: the container's client, and a service that is away or not the user's --------------------------

def test_SVC_08_a_service_that_comes_back_within_30_s_answers_the_agents_call(world):
    """SVC-08, NET-06: the delegation service is stopped as the agent calls a tool, and started again: the call is answered, not failed at the first try that found nobody."""
    agent = world.open()
    assert not agent.tool("list_sessions")[1]  # its MCP server is up
    world.service.service.stop()
    mine = agent.send("tools/call", name="group", arguments={})
    held = None
    try:
        world.service.service.start()
        held = Hold(world.driver.home, "abc123", DELEGATION[1]).ok()  # its process takes hold of it again
        result = agent.receive(mine)["result"]
        assert not result.get("isError") and json.loads(result["content"][0]["text"])["group"] == "work", f"SVC-08: {result}"
    finally:
        if held is not None:
            held.let_go()


# --- ORC-82, ORC-176..ORC-179: start_session's base and target -----------------------------------------

RECORDER = """
import json, os, sys
with open({log!r}, "a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\\n")
os.execv(sys.executable, [sys.executable, {stub!r}, *sys.argv[1:]])
"""


@pytest.fixture
def argv(world):
    """The command line each session's run is started with (what run.sh is given), in order: a run
    is the stand-in still, which records its arguments first."""
    recorder = world.tmp / "recorder.py"
    log = world.tmp / "argv.jsonl"
    recorder.write_text(RECORDER.format(log=str(log), stub=str(STUB)))
    world.service.orchestrator.command([sys.executable, str(recorder)])

    def lines():
        for _ in range(200):
            if log.exists() and log.read_text().strip():
                break
            time.sleep(0.05)
        return [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []
    return lines


def given(args, flag):
    """The value `args` gives `flag` (`--base X`), None where it gives none."""
    return args[args.index(flag) + 1] if flag in args else None


def test_ORC_176_a_start_with_a_base_cuts_its_own_branch_from_that_branch_as_run_sh_base_does(world, argv):
    """ORC-176: start_session's `base` dev: the session's run is started on a branch of its own
    (no --branch) with `--base dev`, as run.sh --base does (GW-40)."""
    agent = world.open()
    started, failed = agent.tool("start_session", project="app", role="coder", task="hi", base="dev")
    assert not failed, started
    [args] = argv()
    assert given(args, "--base") == "dev", args
    assert "--branch" not in args, args


def test_ORC_177_a_start_with_a_target_has_that_branch_as_its_runs_target_branch(world, argv):
    """ORC-177: start_session's `target` integration/x: the session's run is started with
    `--target integration/x`, as run.sh --target does (SET-76)."""
    agent = world.open()
    started, failed = agent.tool("start_session", project="app", role="coder", task="hi", target="integration/x")
    assert not failed, started
    [args] = argv()
    assert given(args, "--target") == "integration/x", args


def test_ORC_176_ORC_177_a_start_with_both_a_base_and_a_target(world, argv):
    """ORC-176, ORC-177: both given: the run gets both."""
    agent = world.open()
    started, failed = agent.tool("start_session", project="app", role="coder", task="hi", base="lead/x",
                                 target="lead/x")
    assert not failed, started
    [args] = argv()
    assert (given(args, "--base"), given(args, "--target")) == ("lead/x", "lead/x"), args


def test_ORC_177_a_start_on_a_branch_with_a_target_takes_both(world, argv):
    """ORC-177 (ORC-178 refuses a branch with a base only): a branch and a target are taken."""
    agent = world.open()
    started, failed = agent.tool("start_session", project="app", role="coder", task="hi", branch="fix/x",
                                 target="lead/x")
    assert not failed, started
    [args] = argv()
    assert (given(args, "--branch"), given(args, "--target")) == ("fix/x", "lead/x"), args


def test_ORC_178_a_start_naming_both_a_branch_and_a_base_is_refused(world, argv):
    """ORC-178: refused, nothing started."""
    agent = world.open()
    refusal, failed = agent.tool("start_session", project="app", role="coder", task="hi", branch="fix/x", base="dev")
    assert failed, refusal
    assert world.held.list() == []
    answer = agent.container.raw(line("start_session", project="app", role="coder", task="hi", branch="fix/x", base="dev"))
    assert "error" in answer and "ok" not in answer, answer
    assert world.held.list() == []


NOT_BRANCHES = ["-x", "a..b", "../main", "/abs", "a b", "x.lock", "a//b", "a.", "a/", ".x", "x" * 201, ""]


@pytest.mark.parametrize("field", ["base", "target"])
@pytest.mark.parametrize("value", NOT_BRANCHES, ids=lambda v: repr(v[:12]))
def test_ORC_82_a_start_whose_base_or_target_is_no_branch_name_is_refused(world, field, value):
    """ORC-82: through the MCP server and straight at the service's address: refused, nothing started."""
    agent = world.open()
    refusal, failed = agent.tool("start_session", project="app", role="coder", task="hi", **{field: value})
    assert failed, refusal
    answer = agent.container.raw(line("start_session", project="app", role="coder", task="hi", **{field: value}))
    assert "error" in answer and "ok" not in answer, answer
    assert world.held.list() == []


@pytest.mark.parametrize("field", ["base", "target"])
def test_ORC_82_a_base_or_target_of_200_characters_is_a_branch_name(world, argv, field):
    """ORC-82: at its limit, taken: the run is given it."""
    agent = world.open()
    started, failed = agent.tool("start_session", project="app", role="coder", task="hi", **{field: "b/" + "c" * 198})
    assert not failed, started
    [args] = argv()
    assert given(args, f"--{field}") == "b/" + "c" * 198, args


def test_ORC_179_a_resumed_session_runs_with_its_base_and_target_again(world, argv):
    """ORC-179: started with base dev and target lead/x, ended, then resumed by the orchestrator:
    the resumed run is given --base dev and --target lead/x again."""
    agent = world.open()
    started, failed = agent.tool("start_session", project="app", role="coder", task="hi", base="dev", target="lead/x")
    assert not failed, started
    agent.until(started["id"], done)
    ended(agent, started["id"])
    resumed, failed = agent.tool("resume_session", id=started["run_id"])
    assert not failed, resumed
    for _ in range(100):
        if len(argv()) >= 2:
            break
        time.sleep(0.05)
    first, again = argv()[:2]
    assert "--resume" in again and started["run_id"] in again, again
    assert (given(again, "--base"), given(again, "--target")) == ("dev", "lead/x"), again


def test_ORC_179_a_resumed_session_started_with_a_target_on_a_branch_keeps_its_target(world, argv):
    """ORC-179: started on branch fix/x with target lead/x: resumed with --target lead/x again."""
    agent = world.open()
    started, failed = agent.tool("start_session", project="app", role="coder", task="hi", branch="fix/x", target="lead/x")
    assert not failed, started
    agent.until(started["id"], done)
    ended(agent, started["id"])
    resumed, failed = agent.tool("resume_session", id=started["run_id"])
    assert not failed, resumed
    for _ in range(100):
        if len(argv()) >= 2:
            break
        time.sleep(0.05)
    again = argv()[1]
    assert given(again, "--target") == "lead/x", again


# --- ORC-225: send_message to a session with an open question --------------------------------------

def asking(agent):
    sid = agent.tool("start_session", project="app", role="coder", task="ask which database")[0]["id"]
    read = agent.until(sid, lambda r: r["session"]["status"] == "question" and r.get("question"), within=40)
    return sid, read


def test_ORC_225_send_message_to_a_session_with_an_open_question_is_refused_as_conflict(world):
    """ORC-225: straight at the service's address: refused with the kind `conflict` (SVC-18), its message naming
    `answer_question` and the open question's id."""
    agent = world.open()
    sid, read = asking(agent)
    answer = agent.container.raw(line("send_message", id=sid, text="use SQLite"))
    assert "error" in answer and "ok" not in answer, f"ORC-225: send_message was taken: {answer}"
    assert answer["error"].get("kind") == "conflict", f"ORC-225: {answer}"
    message = answer["error"].get("message", "")
    assert "answer_question" in message and read["question"]["id"] in message, f"ORC-225: {answer}"


def test_ORC_225_the_refused_send_message_delivers_nothing_and_the_question_stays_open(world):
    """ORC-225: through the MCP server: an error naming answer_question and the question's id; the
    session's status stays `question`, its open question the same, and the text reaches it not."""
    agent = world.open()
    sid, read = asking(agent)
    text, failed = agent.tool("send_message", id=sid, text="use SQLite please")
    assert failed, f"ORC-225: send_message to a session with an open question was taken: {text}"
    assert "answer_question" in str(text) and read["question"]["id"] in str(text), f"ORC-225: {text}"
    time.sleep(1)
    after, _ = agent.tool("read_session", id=sid)
    assert after["session"]["status"] == "question", after
    assert after["question"] == read["question"], after
    assert not any("use SQLite please" in json.dumps(e) for e in after["events"]), after["events"]
