"""drivers/web/domain/sessions.py: the sessions as this server knows them, mirrored from the session
daemon (here in this process, its sessions held by no holder), and what the dashboard adds."""
import base64
import json
import os
import queue
import threading
from types import SimpleNamespace as NS

import pytest
from domain import errors, plugins, sessions, state
from support import plans
from support.web import PNG

from interfaces.driver.host import config, credentials, runs
from interfaces.driver.host import sessions as held
from interfaces.service.host.sandbox import RunSandbox
from services.sandbox.host import sessions as service


@pytest.fixture(autouse=True)
def holds(monkeypatch, session_daemon):
    """Sessions held by no holder: what the daemon would start is noted, what it tells it kept (`ctl`)."""
    holds = type("Holds", (list,), {})()

    def starts(s, argv, size):
        s.holder = queue.Queue()  # connected, as far as its lines go
        holds.append((s, argv))
    monkeypatch.setattr(session_daemon.sessions, "starts", starts)
    monkeypatch.setattr(service.Session, "_ctl", lambda self, message: self.__dict__.setdefault("ctl", []).append(message))
    monkeypatch.setattr(state, "described", {})
    holds.plans = plans.stand_in(monkeypatch)
    holds.real = session_daemon.of
    holds.all = session_daemon.all
    return holds


def sent(real):
    """The commands the daemon's session sent its agent, in order, each without its line's number."""
    return [{k: v for k, v in json.loads(base64.b64decode(m["in"])).items() if k != "n"} for m in real.__dict__.get("ctl", []) if "in" in m]


def say(real, *events):
    """What the agent's bridge says, each event a line led by RS."""
    real._data(b"".join(service.RS + json.dumps(e).encode() + b"\n" for e in events))


def command(*args, **kw):
    """What a run's process is started with, in its container."""
    return runs.in_the_image([*runs.command(), *held.arguments(*args, **kw)])


def start(*args, **kw):
    return sessions.start("/p", *args, **kw) if args else sessions.start("/p", "run", None, **kw)


def ended(holds, s, code=0):
    """`s` once its run has ended, as the daemon then says it."""
    holds.real(s)._end(code)
    sessions.sync()
    return s


# ---- started --------------------------------------------------------------------------------------

def test_a_session_is_a_run_of_its_project_held_by_the_daemon_with_this_servers_environment(holds, monkeypatch):
    monkeypatch.setenv("SANDBOX_WEB_BIND", "127.0.0.1")
    s = start(task="first, please")
    assert sessions.RUN_ID.fullmatch(s.run_id) and state.sessions == {s.id: s}
    real = holds.real(s)
    [(started, argv)], [(_, env)] = holds, holds.plans
    assert started is real and argv == runs.in_the_image([*runs.command(), "--project", "/p", "--run-id", s.run_id, "--chat"])
    assert env["SANDBOX_WEB_BIND"] == "127.0.0.1"  # in its plan (USR-02)
    assert (real.key, real.meta) == (f"/p/{s.run_id}", {"project": "/p", "kind": "run", "role": "", "branch": ""})
    assert (s.shown(), s.json(s.records())["title"], s.json(s.records())["waiting"]) == ("starting", "first, please", 1)  # a task is its first message
    assert [e["text"] for e in real.events] == ["first, please"]


@pytest.mark.parametrize("kind, run_id, task, images", [
    ("resume", "0a1b2c", "x", None), ("run", None, 7, None), ("run", None, "  ", None), ("resume", "0a1b2c", None, [{"type": "image/png", "data": PNG}]),
    ("shell", None, None, None), ("resume", None, None, None), ("resume", "x; rm -rf", None, None),
    ("run", None, "look", [{"type": "image/svg+xml", "data": PNG}]),
])
def test_a_session_is_a_new_run_with_its_task_or_a_resumed_one(holds, kind, run_id, task, images):
    with pytest.raises(ValueError):
        sessions.start("/p", kind, run_id, task, images)
    assert holds == [] and state.sessions == {}  # refused before a run is started for it


def test_a_session_of_only_a_picture_is_named_image(holds):
    s = start(images=[{"type": "image/png", "data": PNG}])
    assert s.title == "Image" and holds.real(s).events[0]["images"] == [{"type": "image/png", "data": PNG}]


def test_a_run_has_one_live_session(holds):
    s = start("resume", "0a1b2c")
    assert start("resume", "0a1b2c") is s and start("resume", "ffffff") is not s and len(holds) == 2


def test_the_server_goes_on_while_a_run_is_worked_out(holds, monkeypatch):
    """USR-02: the stack's executor may take a while over it; whatever else the pages ask meanwhile takes the sessions' lock."""
    free, ask = [], sessions.daemon.ask

    def asked(op, *args, **kw):
        if op == "run":
            other = threading.Thread(target=lambda: free.append(state.lock.acquire(timeout=5) and not state.lock.release()))
            other.start()
            other.join()
        return ask(op, *args, **kw)
    monkeypatch.setattr(sessions.daemon, "ask", asked)
    s = start()
    assert free == [True] and state.sessions == {s.id: s}


def test_a_run_another_driver_holds_is_handed_back_not_started_again(holds):
    """What the daemon says is the same run, whoever started it: its live session, and no second container."""
    theirs, _ = holds.all.start(argv=["run.sh"], run_id="0a1b2c", key=held.key("/p", "0a1b2c"), meta={"project": "/p"})
    s = start("resume", "0a1b2c", task=None)
    assert s.id == theirs.id and len(holds) == 1 and state.sessions == {s.id: s}


def test_a_resumed_run_takes_the_ended_sessions_place_and_what_never_reached_its_agent(holds):
    s = start(task="first")
    s.prompt("second")
    s.tell({"type": "interrupt"})  # nothing to interrupt before its agent is ready: not kept
    ended(holds, s)
    again = start("resume", s.run_id)
    assert list(state.sessions) == [again.id] and again.title == "first" and list(holds.all.sessions) == [again.id]
    real = holds.real(again)
    say(real, {"type": "ready", "agent": "an-agent"})
    assert sent(real) == [{"type": "prompt", "text": "first"}, {"type": "prompt", "text": "second"}]


def test_a_run_resumed_before_the_server_heard_of_its_end_is_started_again(holds):
    """WEB-103: a page hears of the end from the session's events, which may be before the server does from the daemon's list."""
    s = start()
    holds.real(s)._end(-1)
    assert s.exit is None  # not heard yet
    again = start("resume", s.run_id)
    assert again.id != s.id and again.exit is None and list(state.sessions) == [again.id]


# ---- roles and branches ----------------------------------------------------------------------------

@pytest.fixture
def roles(monkeypatch):
    """The roles coder and reviewer, in that order: any project may be started as either."""
    monkeypatch.setattr(sessions.projects, "all_roles", lambda: {"coder": {}, "reviewer": {}})


def test_a_new_run_takes_the_role_asked_for_or_the_first(holds, roles):
    s = start(task="review it", role="reviewer")
    assert s.role == "reviewer" and holds[-1][1][-2:] == ["--role", "reviewer"]
    assert holds.real(s).meta["role"] == "reviewer"
    assert start(task="code it").role == "coder"  # named, so its resume takes the same
    with pytest.raises(ValueError, match=r"No role 'admin' in .* \(it has: coder, reviewer\)"):
        start(task="x", role="admin")


def test_a_resumed_run_keeps_its_role(holds, roles):
    s = ended(holds, start(task="review it", role="reviewer"))
    again = start("resume", s.run_id)
    assert again.role == "reviewer" and holds[-1][1][-2:] == ["--role", "reviewer"]
    assert start("resume", "0a1b2c").role == ""  # one this server never saw: run.sh takes the first


def test_a_new_run_on_a_branch_keeps_it_when_resumed(holds):
    s = start(task="review it", branch="fix/login")
    assert s.branch == "fix/login" and holds[-1][1][-2:] == ["--branch", "fix/login"]
    ended(holds, s)
    again = start("resume", s.run_id)
    assert again.branch == "fix/login" and holds[-1][1][-2:] == ["--branch", "fix/login"]


def test_a_new_run_given_a_base_is_cut_from_it_and_resumed_with_it(holds):
    """WEB-274: a branch of its own, cut from the base; resumed, the same base again."""
    s = start(task="go", base="fix/by-hand")
    assert (s.branch, s.base) == ("", "fix/by-hand") and holds[-1][1][-2:] == ["--base", "fix/by-hand"]
    ended(holds, s)
    assert start("resume", s.run_id).base == "fix/by-hand" and holds[-1][1][-2:] == ["--base", "fix/by-hand"]


def test_a_session_an_orchestrator_started_is_resumed_as_its_own(holds):
    """Issue #444: resumed here (the dashboard's Resume, or revive() after a restart), a session an
    orchestrator started stays that orchestrator's: its parent goes with it, so its orchestrator
    finds it again, and its run is told who started it."""
    holds.all.start(argv=["run.sh"], run_id="0a1b2c", key="/p/0a1b2c",
                    meta={"project": "/p", "kind": "run", "role": "", "branch": "", "parent": "ffffff"})
    sessions.sync()
    [s] = state.sessions.values()
    ended(holds, s)
    again = start("resume", "0a1b2c")
    assert again.parent == "ffffff" and holds.real(again).meta["parent"] == "ffffff"
    assert holds[-1][1][-2:] == ["--parent", "ffffff"]


@pytest.mark.parametrize("kind, base, branch", [("run", "a..b", None), ("run", "dev", "fix/x"), ("resume", "dev", None)])
def test_a_base_is_a_branchs_name_for_a_new_run_of_its_own_branch(holds, kind, base, branch):
    with pytest.raises(ValueError, match="a base starts a new project's run"):
        start(kind, "0a1b2c", base=base, branch=branch)
    assert holds == []


@pytest.mark.parametrize("kind, branch", [("run", "-rf"), ("run", "a..b"), ("run", "a b"), ("run", ""), ("run", 7),
                                          ("resume", "fix/x")])
def test_a_branch_is_a_branchs_name_and_starts_a_new_run(holds, kind, branch):
    with pytest.raises(ValueError, match="a branch starts a new run"):
        start(kind, "0a1b2c", branch=branch)
    assert holds == []


# ---- the mirror ------------------------------------------------------------------------------------

def test_a_server_that_starts_takes_up_what_the_daemon_holds_whoever_started_it(holds, roles):
    """A restart of the server loses nothing: the sessions were never its own."""
    s = start(task="review it", role="reviewer", branch="fix/login")
    holds.all.start(argv=["run.sh"], run_id="ffffff", key="/q/ffffff", meta={"project": "/q", "kind": "run"})  # the command line's, say
    holds.all.start(argv=["sleep", "1"])  # no run of a project: not this server's to show
    state.sessions.clear()
    assert sessions.sync() == []
    assert sorted((m.project, m.run_id, m.role, m.branch) for m in state.sessions.values()) == [
        ("/p", s.run_id, "reviewer", "fix/login"), ("/q", "ffffff", "", "")]
    assert state.sessions[s.id].title == "review it"


def test_the_mirror_follows_what_the_daemon_says(holds):
    s = start()
    sessions.restore()  # and follows from here on
    real = holds.real(s)
    say(real, {"type": "ready", "agent": "an-agent", "model": "fable"}, {"type": "status", "state": "working"},
        {"type": "tool", "id": "t", "name": "Bash", "input": {"command": "ls -l\nrm x"}}, {"type": "delta", "id": "a", "text": "Done."})

    def until(test):
        for _ in range(500):
            with state.lock:
                if test():
                    return
            sessions.time.sleep(0.01)
        raise AssertionError(state.sessions)
    until(lambda: s.said == "Done.")
    assert (s.shown(), s.ready, s.activity, s.json(s.records())["agent"], s.json(s.records())["model"]) == ("working", True, "Bash: ls -l", "an-agent", "fable")
    other, _ = holds.all.start(argv=["run.sh"], run_id="ffffff", key="/q/ffffff", meta={"project": "/q"})  # another driver's
    until(lambda: other.id in state.sessions)
    holds.all.remove(other)  # deleted there
    until(lambda: other.id not in state.sessions)
    with holds.all.lock:
        real._end(3)
    until(lambda: s.exit == 3)
    assert s.shown() is None


def test_a_runs_last_session_deleted_elsewhere_takes_its_plugin_servers_with_it(holds, monkeypatch):
    """An orchestrator's delete_session (the daemon's remove, not this server's Delete)
    has the run's servers known no more, as Delete would; not while another session
    of the run is listed, and not twice for one deleted here (Delete ends them itself)."""
    ended = []
    monkeypatch.setattr(plugins, "end_servers", ended.append)
    s, kept, mine = start(), start(), start()
    other, _ = holds.all.start(argv=["run.sh"], run_id=kept.run_id, key=f"/p/{kept.run_id}x", meta={"project": "/p"})
    sessions.restore()

    def until(test):
        for _ in range(500):
            if test():
                return
            sessions.time.sleep(0.01)
        raise AssertionError(ended)
    until(lambda: other.id in state.sessions)
    holds.all.remove(holds.real(s))   # deleted by another driver: its run's last session
    holds.all.remove(holds.real(kept))  # its run goes on in `other`
    with state.lock:
        sessions.drop(mine)             # deleted here: Delete ends its servers itself
    until(lambda: s.id not in state.sessions and kept.id not in state.sessions)
    until(lambda: ended)
    sessions.time.sleep(0.2)
    assert ended == [s.run_id]


def test_what_its_agent_offers_is_kept_for_the_projects_next_session(holds):
    s = start(task="first")
    say(holds.real(s), {"type": "ready", "agent": "an-agent", "model": "fable", "effort": "low", "commands": [], "version": "9"})
    sessions.sync()
    assert plugins.agent_offers()["/p"] == {"model": "fable", "effort": "low", "commands": []}
    again = start("resume", "ffffff")  # shown from the start, until its own agent says so
    assert again.info["effort"] == "low" and again.json(again.records())["model"] == "fable" and holds.real(again).ready is False


def test_a_session_is_drawn_from_what_it_and_its_projects_plugins_say(holds, monkeypatch):
    state.described["/p"] = {"plugins": ["a-plugin"]}
    good = {"url": "http://{host}:3000/", "title": "Port 3000", "run_id": "0a1b2c"}
    demo = {"run_id": "0a1b2c", "demo": True, "port": 5173, "address": "198.18.0.2", "title": "Its demo"}  # no url: the link is made here (WEB-332)
    monkeypatch.setattr(plugins, "live_items", lambda project, run_id: [good, {"run_id": run_id, "url": "no title"}, demo])
    monkeypatch.setattr(plugins, "answering", lambda item, where: {**item, "up": True})
    s = start("resume", "0a1b2c")
    assert s.json(s.records())["workspace"] is None
    monkeypatch.setattr(holds.all, "mirrored", {s.id: "workspace/0a1b2c"}.get)  # its run has one, the daemon says
    sessions.sync()
    got = s.json(s.records())
    assert (got["plugins"], got["workspace"], got["items"]) == (["a-plugin"], "workspace/0a1b2c", [{**good, "up": True}, {**demo, "url": "//0a1b2c-5173.{hostport}/", "up": True}])
    assert set(got) == {"id", "project", "group", "parent", "kind", "run_id", "role", "branch", "resumable", "started", "exit", "status", "workspace", "plugins",
                        "run_plugins", "items", "title", "activity", "said", "agent", "model", "cost", "context", "waiting", "todos"}
    ended(holds, s)
    assert s.json(s.records())["items"] == [] and s.json(s.records())["exit"] == 0  # an ended one shows none


def run_opened(daemon, run, plugins):
    """The run `run` (its id on the services) open on the sandbox service, started with `plugins`."""
    RunSandbox(None, {**os.environ, "HOME": str(daemon.home)}).open_run(run, {"ENABLED_PLUGINS": " ".join(plugins)}, plugins=[], agent="an-agent")


def test_a_sessions_plugins_are_those_its_run_started_with_its_roles_included(holds, session_daemon):
    """WEB-305, WEB-306: what its chat's and panels' web parts go by is its run's, not its project's view."""
    state.described["/p"] = {"plugins": ["a-plugin", "b-plugin"]}
    s = start("resume", "0a1b2c", role="requirements-engineer")
    assert s.json(s.records())["run_plugins"] == ["a-plugin", "b-plugin"]  # not open yet: its project's view
    run_opened(session_daemon, credentials.service_run("0a1b2c", "/p"), ["a-plugin", "another-plugin"])
    got = s.json(s.records())
    assert (got["plugins"], got["run_plugins"]) == (["a-plugin", "b-plugin"], ["a-plugin", "another-plugin"])
    ended(holds, s)  # its run closed: what it started with stays its
    assert s.json(s.records())["run_plugins"] == ["a-plugin", "another-plugin"]


def test_a_project_groups_session_takes_its_runs_plugins(holds, session_daemon):
    s = sessions.start("", "run", None, group="work")
    assert s.json(s.records())["run_plugins"] == []
    run_opened(session_daemon, credentials.service_run(s.run_id, "@work"), ["another-plugin"])
    assert s.json(s.records())["run_plugins"] == ["another-plugin"]


# ---- a project group's: an orchestrator ----------------------------------------------------------------

def test_a_project_groups_session_is_a_run_of_the_group_with_no_project(holds, roles):
    s = sessions.start("", "run", None, "split it up", role="reviewer", group="work")
    real = holds.real(s)
    assert holds[-1][1] == command("", "run", s.run_id, "reviewer", group="work")
    assert (real.key, real.meta) == (f"@work/{s.run_id}", {"project": "", "kind": "run", "role": "reviewer", "branch": "", "group": "work"})
    got = s.json(s.records())
    assert (got["project"], got["group"], got["parent"], got["workspace"], got["plugins"], got["items"]) == ("", "work", "", None, [], [])
    assert sessions.start("", "run", None, group="work") is not s  # a new run
    assert sessions.start("", "resume", s.run_id, group="work") is s  # its live one
    assert sessions.start("/p", "resume", s.run_id) is not s  # a project's run is apart from the group's


def test_a_project_groups_session_draws_on_no_plugin_of_a_project(holds, monkeypatch):
    state.described[""] = {"plugins": ["a-plugin"], "live": ["/x"]}
    monkeypatch.setattr(plugins, "live_items", lambda *_: pytest.fail("no items"))
    s = sessions.start("", "run", None, group="work")
    say(holds.real(s), {"type": "ready", "agent": "an-agent", "model": "fable"})
    sessions.sync()
    assert s.ready and "" not in plugins.agent_offers()  # its offers are no project's
    assert (s.json(s.records())["plugins"], s.json(s.records())["workspace"], s.json(s.records())["items"]) == ([], None, [])


@pytest.mark.parametrize("project, group, branch, base", [("", None, None, None), ("", "work", "fix/x", None),
                                                          ("/p", "work", None, "fix/x")])
def test_a_session_is_a_projects_or_a_project_groups_with_a_branch_only_on_a_project_and_no_base(holds, project, group, branch, base):
    with pytest.raises(ValueError):
        sessions.start(project, "run", None, branch=branch, group=group, base=base)
    assert holds == []


def test_a_project_groups_run_started_on_a_project_is_the_groups_run_on_its_repo_and_branch(holds, roles, monkeypatch):
    """A group's run on project /p and branch fix/x: run.sh's --group and --project
    with --branch; the group's run (its key the group's), resumed on the same project and branch."""
    s = sessions.start("/p", "run", None, "split it up", role="reviewer", branch="fix/x", group="work")
    real = holds.real(s)
    assert holds[-1][1] == command("/p", "run", s.run_id, "reviewer", "fix/x", group="work")
    assert real.key == f"@work/{s.run_id}"
    assert (s.project, s.group, s.branch) == ("/p", "work", "fix/x")
    assert sessions.start("/p", "resume", s.run_id, group="work") is s  # its live one


def test_a_project_groups_run_on_a_project_shows_its_kept_branch_where_it_was_started_on_none(holds, roles, monkeypatch):
    """WEB-308: started on /p with a branch of its own: the branch the sandbox kept with the run."""
    s = sessions.start("/p", "run", None, role="reviewer", group="work")
    assert s.json({s.run_id: {"branch": f"lead/20261219-{s.run_id}"}})["branch"] == f"lead/20261219-{s.run_id}"
    s = sessions.start("", "run", None, group="work")
    assert s.json({s.run_id: {"branch": f"lead/20261219-{s.run_id}"}})["branch"] == ""  # on no project: none


def test_a_session_an_orchestrator_started_names_it_and_a_group_session_is_mirrored(holds):
    """What another driver started (the orchestrator's own): listed, with its parent and its group."""
    holds.all.start(argv=["run.sh"], run_id="0a1b2c", key="/q/0a1b2c",
                    meta={"project": "/q", "kind": "run", "parent": "ffffff"})
    holds.all.start(argv=["run.sh"], run_id="ffffff", key="@work/ffffff",
                    meta={"project": "", "kind": "run", "group": "work"})
    sessions.sync()
    assert sorted((s.project, s.group, s.parent) for s in state.sessions.values()) == [("", "work", ""), ("/q", "", "ffffff")]
    assert sorted(s.json(s.records())["parent"] for s in state.sessions.values()) == ["", "ffffff"]


# ---- what the pages ask of it ----------------------------------------------------------------------

def test_prompts_and_commands_go_to_the_daemon_and_what_it_says_shows_at_once(holds):
    s = start()
    real = holds.real(s)
    say(real, {"type": "ready", "agent": "an-agent", "sides": True})
    s.prompt("hi", None, [{"name": "notes.txt", "data": "aGk="}], "n-1")
    assert (s.shown(), s.title) == ("working", "hi")  # no waiting for the daemon to say so again
    s.tell({"type": "interrupt"})
    assert s.side(None, "why?") == "1" and s.side("1", None, close=True) == "1"
    assert sent(real) == [{"type": "prompt", "text": "hi", "files": [{"name": "notes.txt", "data": "aGk="}]}, {"type": "interrupt"},
                          {"type": "side", "id": "1", "text": "why?"}, {"type": "side", "id": "1", "close": True}]


def test_what_the_daemon_refuses_is_this_servers_own_error(holds):
    s = start()
    with pytest.raises(errors.Conflict, match="not ready"):  # 409
        s.side(None, "too early")
    with pytest.raises(ValueError, match="a prompt is text"):  # 400
        s.prompt("  ")
    ended(holds, s)
    with pytest.raises(errors.Conflict, match="has ended"):
        s.prompt("anyone there?")
    with pytest.raises(errors.NotFound, match="no such side chat"):  # 404
        s.side("7", None, close=True)


def test_a_sessions_events_are_its_snapshot_as_this_server_shows_it_then_what_follows(holds):
    s = start(task="first")
    real = holds.real(s)
    first, following, stream = s.events()
    assert first["type"] == "snapshot" and [e["text"] for e in first["events"]] == ["first"]
    assert first["session"] == s.json(s.records())  # the dashboard's own: its checkout, its items, its role
    say(real, {"type": "notice", "text": "Cloned"})
    assert next(following) == {"event": {"type": "notice", "text": "Cloned"}}
    with holds.all.lock:
        real._end(0)
    assert list(following) == [{"event": {"type": "undelivered", "id": "u1"}}, {"event": {"type": "exit", "code": 0}}, {"end": True}]
    stream.close()
    stream.close()  # a tab closed after its session ended


def test_a_stopped_session_stays_listed_and_a_deleted_one_goes(holds, monkeypatch):
    s, other = start("resume", "0a1b2c"), start("resume", "ffffff")
    s.stop()
    assert {"hangup": True} in holds.real(s).ctl and holds.real(s).stopped_in == "starting" and state.sessions.keys() == {s.id, other.id}
    with state.lock:
        sessions.drop(s)
    with state.lock:
        sessions.drop(other)
    assert state.sessions == {} and holds.all.sessions == {}
    with state.lock:
        sessions.drop(s)  # forgotten by another driver meanwhile: all the same
    s.stop()


# ---- lost with the machine -------------------------------------------------------------------------

def test_a_server_that_starts_resumes_the_sessions_the_daemon_lost(holds, monkeypatch):
    revived = []
    monkeypatch.setattr(sessions, "revive", lambda lost: revived.append([s.run_id for s in lost]))
    s, fine = start("resume", "0a1b2c"), start("resume", "ffffff")
    with holds.all.lock:
        holds.real(s).revive = True  # gone without a word while no daemon listened: a reboot
        holds.real(s)._end(-1)
    state.sessions.clear()
    # Its threads run at once, but for the one that follows the daemon from then on.
    monkeypatch.setattr(sessions, "threading", NS(Thread=lambda target, args=(), daemon=None: NS(
        start=lambda: target(*args) if target is sessions.revive else None)))
    sessions.restore()
    assert revived == [["0a1b2c"]] and state.sessions.keys() == {s.id, fine.id}


def test_sessions_that_went_with_the_machine_are_resumed_once_docker_answers(monkeypatch, capsys):
    asked, resumed = [], []

    def ready():
        asked.append("info")
        return len(asked) >= 3  # not up yet after a boot
    monkeypatch.setattr(sessions.runs, "docker_ready", ready)
    monkeypatch.setattr(sessions.time, "sleep", lambda _: None)

    def resume(project, kind, run_id, role=None, group=None):
        if run_id == "bad":
            raise ValueError("no such run")
        resumed.append((project, kind, run_id, role, group))
    monkeypatch.setattr(sessions, "start", resume)
    a, b, gone = NS(id="a", project="/p", group="", run_id="r1", role="reviewer"), NS(id="b", project="", group="work", run_id="bad", role=""), NS(id="c")
    orchestrator = NS(id="o", project="", group="work", run_id="r2", role="lead")
    state.sessions.update(a=a, b=b, c=NS(), o=orchestrator)  # c: resumed or deleted meanwhile
    sessions.revive([a, b, gone, orchestrator])
    assert asked == ["info"] * 3 and resumed == [("/p", "resume", "r1", "reviewer", None), ("", "resume", "r2", "lead", "work")]
    assert "session b (@work, run bad): could not resume it: no such run" in capsys.readouterr().err


def test_a_daemon_that_does_not_answer_is_said_and_asked_again(monkeypatch, capsys):
    asked = []

    def ask(op, *args, **kw):
        asked.append(op)
        if len(asked) == 3:
            sessions.following.set()
        raise held.Failed("no daemon")
    monkeypatch.setattr(sessions.daemon, "ask", ask)
    monkeypatch.setattr(sessions, "threading", NS(Thread=lambda target, args=(), daemon=None: NS(start=lambda: None)))
    sessions.restore()  # the server starts all the same
    sessions.follow(pause=0)
    assert asked == ["list", "watch", "watch"]
    assert capsys.readouterr().err.count("the session daemon does not answer: no daemon") == 2  # not as it goes


@pytest.mark.parametrize("within, revived", [(45, [["0a1b2c"]]), (-1, [])])
def test_WEB_37_a_chat_that_ran_as_the_server_started_and_proves_lost_with_the_machine_is_resumed(holds, monkeypatch, within, revived):
    """The daemon that started with this server shows a chat as running until it has waited for its holder (SBX-28): the chat it
    then says is lost is resumed, once; not one that is lost later on, nor one started since, nor what runs in a terminal."""
    chat, later = start("resume", "0a1b2c"), start("resume", "ffffff")
    real, in_terminal = terminal(holds, run_id="abcdef", key="k")
    said = {s.id: holds.all.summary(s.id) for s in (chat, later, in_terminal)}
    lost = {i: {**summary, "exit": -1, "lost": True} for i, summary in said.items()}
    state.sessions.clear()

    def ask(op):
        yield {"ok": [said[chat.id], said[in_terminal.id]]}
        yield {"session": said[later.id]}
        for s in (later, in_terminal, chat, chat):
            yield {"session": lost[s.id]}
        sessions.following.set()
    monkeypatch.setattr(sessions, "LOST_WITHIN", within)
    monkeypatch.setattr(sessions.daemon, "ask", ask)
    asked = []
    monkeypatch.setattr(sessions, "revive", lambda these: asked.append([s.run_id for s in these]))
    monkeypatch.setattr(sessions, "threading", NS(Thread=lambda target, args=(), daemon=None: NS(start=lambda: target(*args))))
    sessions.follow(pause=0)
    assert asked == revived


def test_forgetting_a_run_says_what_failed_and_a_refusal_too(monkeypatch):
    """forget_run(): the driver interface's records.delete_run (SVC-53), with the session's project for
    a record that keeps none; a refusal (a Die) one more failure."""
    from interfaces.driver.host import Die, records
    asked = []
    monkeypatch.setattr(records, "delete_run", lambda env, run_id, project="": asked.append((run_id, project)) or [f"an-agent: {run_id} busy"])
    assert sessions.forget_run("0a1b2c", "/p") == ["an-agent: 0a1b2c busy"] and asked == [("0a1b2c", "/p")]

    def refuse(env, run_id, project=""):
        raise Die("not a run id: 'x'")
    monkeypatch.setattr(records, "delete_run", refuse)
    assert sessions.forget_run("x") == ["not a run id: 'x'"]


# ---- a run someone started in a terminal ------------------------------------------------------------

def terminal(holds, **more):
    """A session run.sh started in a terminal, for the project /p: the daemon's, and its mirror here."""
    real, _ = holds.all.start(**{"argv": ["run.sh"], "ui": "terminal", "run_id": "0a1b2c", "key": held.key("/p", "0a1b2c"),
                                 "title": "fix the board", "meta": {"project": "/p", "kind": "run", "role": "coder", "branch": ""}, **more})
    sessions.sync()
    return real, state.sessions[real.id]


def test_a_run_started_in_a_terminal_is_listed_with_the_projects_sessions(holds):
    real, s = terminal(holds)
    got = s.json(s.records())
    assert (got["project"], got["run_id"], got["role"], got["status"], got["title"]) == ("/p", "0a1b2c", "coder", "working", "fix the board")
    assert "ui" not in got  # the page draws it as any session: it works until it ends
    assert start("resume", "0a1b2c") is s and len(holds) == 1  # the same run: no second container beside it


def test_a_terminal_sessions_page_says_where_it_runs_and_hears_of_its_end(holds):
    real, s = terminal(holds)
    real._data(b"printed before the page opened")
    first, following, stream = s.events()
    assert first["type"] == "snapshot" and first["session"] == s.json(s.records()) and first["ready"] is False
    [notice] = first["events"]
    assert notice["type"] == "notice" and f"run.sh --attach {s.id}" in notice["text"]
    real._data(b"what it prints is for the terminal attached to it")
    with holds.all.lock:
        real._end(0)
    assert list(following) == [{"event": {"type": "exit", "code": 0}}, {"end": True}]
    stream.close()


def test_a_terminal_session_takes_no_messages_from_the_page_but_is_stopped_and_deleted_there(holds, monkeypatch):
    real, s = terminal(holds)
    with pytest.raises(errors.Conflict, match="runs in a terminal"):  # 409
        s.prompt("hi")
    with pytest.raises(errors.Conflict, match="runs in a terminal"):
        s.tell({"type": "interrupt"})
    s.stop()
    assert real.ctl[-1] == {"hangup": True}  # its holder's to do: the process and its group are that one's
    with state.lock:
        sessions.drop(s)
    assert state.sessions == {} and holds.all.sessions == {}


def test_a_terminal_run_lost_with_the_machine_is_its_users_to_start_again(holds):
    """A chat is resumed for its user (revive()); what someone ran in a terminal is not turned into a chat."""
    real, s = terminal(holds)
    chat = start("resume", "ffffff")
    with holds.all.lock:
        for lost in (real, holds.real(chat)):
            lost.revive = True
            lost._end(-1)
    assert [x.id for x in sessions.sync()] == [chat.id]


# ---- picked in the composer -----------------------------------------------------------------------

OFFERED = {"agent": "another-agent", "model": "gpt-a", "efforts": ["low", "high"],
           "models": [{"id": "gpt-a", "name": "A", "efforts": ["low", "high"]}, {"id": "gpt-b", "name": "B", "efforts": ["medium"]}]}


def test_what_an_agent_offers_to_pick_is_its_models_and_the_efforts_of_the_model_it_runs_on():
    """WEB-213, WEB-214: a model's own efforts where it lists them (Copilot's), else the agent's."""
    assert sessions.offers(OFFERED, "model") == ["gpt-a", "gpt-b"]
    assert sessions.offers(OFFERED, "effort") == ["low", "high"]
    assert sessions.offers({**OFFERED, "model": "gpt-b"}, "effort") == ["medium"]
    levelled = {"model": "opus", "efforts": ["low", "max"], "models": [{"id": "opus", "name": "Opus"}]}
    assert sessions.offers(levelled, "effort") == ["low", "max"]
    assert sessions.offers({}, "model") == [] and sessions.offers({}, "effort") == []  # not ready: nothing


def test_a_pick_reaches_the_agent_and_is_kept_with_the_run_alone(holds, monkeypatch, tmp_path):
    """WEB-216, WEB-217: its agent is told; the run keeps it for its resumption (SET-75), no other run."""
    monkeypatch.setenv("HOME", str(tmp_path))
    s, other = start(), start()
    for x in (s, other):
        say(holds.real(x), {"type": "ready", **OFFERED})
    sessions.sync()
    s.pick("model", "gpt-b")
    sessions.sync()
    s.pick("effort", "medium")  # gpt-b's, once the session shows it runs on it
    assert sent(holds.real(s)) == [{"type": "model", "id": "gpt-b"}, {"type": "effort", "level": "medium"}]
    assert sent(holds.real(other)) == []
    env = {"HOME": str(tmp_path)}
    assert config.read_picked(env, s.run_id) == {"model": "gpt-b", "effort": "medium"}
    assert config.read_picked(env, other.run_id) == {}


def test_a_pick_is_not_shown_as_the_projects_next_sessions_model(holds, monkeypatch, tmp_path):
    """WEB-217: the model and effort kept for the project's next session (shown until its own agent
    is ready) are none picked in a composer, nor a resumed run's pick; the agent's commands are."""
    monkeypatch.setenv("HOME", str(tmp_path))
    s = start()
    say(holds.real(s), {"type": "ready", **OFFERED})
    sessions.sync()
    s.pick("model", "gpt-b")
    say(holds.real(s), {"type": "model", "id": "gpt-b"}, {"type": "ready", **OFFERED, "model": "gpt-b", "commands": ["/x"]})
    sessions.sync()
    assert s.json(s.records())["model"] == "gpt-b"
    assert plugins.agent_offers()["/p"] == {"model": "gpt-a", "commands": ["/x"]}
    other = start()
    assert other.json(other.records())["model"] == "gpt-a"
    ended(holds, s)
    again = start("resume", s.run_id)  # its run's pick carried: its own, not the project's next session's
    say(holds.real(again), {"type": "ready", **OFFERED, "model": "gpt-b"})
    sessions.sync()
    assert plugins.agent_offers()["/p"]["model"] == "gpt-a"


@pytest.mark.parametrize("kind, value", [("model", "gpt-c"), ("effort", "max"), ("effort", "medium")])
def test_a_pick_the_agent_did_not_list_is_refused_and_changes_nothing(holds, monkeypatch, tmp_path, kind, value):
    """WEB-218: 400, as the route answers a ValueError; the agent is told nothing, the run keeps nothing."""
    monkeypatch.setenv("HOME", str(tmp_path))
    s = start()
    say(holds.real(s), {"type": "ready", **OFFERED})
    sessions.sync()
    with pytest.raises(ValueError, match="offers no"):
        s.pick(kind, value)
    assert sent(holds.real(s)) == [] and config.read_picked({"HOME": str(tmp_path)}, s.run_id) == {}
    assert (s.info["model"], holds.real(s).info.get("effort")) == ("gpt-a", None)


def test_WEB_218_a_pick_is_held_to_what_the_daemon_has_of_the_session_and_not_to_what_was_heard_of_it(holds, monkeypatch, tmp_path):
    """Its agent has just said that it is ready, and nothing followed the daemon since (no sync); and one that lists another than it did."""
    monkeypatch.setenv("HOME", str(tmp_path))
    s = start()
    say(holds.real(s), {"type": "ready", **OFFERED})
    assert not s.info.get("models")
    s.pick("model", "gpt-b")
    assert sent(holds.real(s)) == [{"type": "model", "id": "gpt-b"}]
    say(holds.real(s), {"type": "ready", **OFFERED, "models": [{"id": "gpt-c"}]})
    with pytest.raises(ValueError, match="it offers: gpt-c"):
        s.pick("model", "gpt-a")


def test_a_pick_on_an_ended_session_is_refused_and_kept_nowhere(holds, monkeypatch, tmp_path):
    """SET-75: its agent never ran on it, so neither does its resumption: 409, nothing kept."""
    monkeypatch.setenv("HOME", str(tmp_path))
    s = start()
    say(holds.real(s), {"type": "ready", **OFFERED})
    ended(holds, s)
    with pytest.raises(errors.Conflict, match="ended"):
        s.pick("model", "gpt-b")
    assert sent(holds.real(s)) == [] and config.read_picked({"HOME": str(tmp_path)}, s.run_id) == {}


def test_a_session_works_on_the_branch_its_runs_record_keeps_and_is_resumable_where_it_keeps_its_own(holds, monkeypatch):
    """SET-82, WEB-150, WEB-161..WEB-163: its run's record's branch, in its project, over the one it was
    started on; WEB-127, WEB-168: resumable where the record keeps its own branch name (SET-81)."""
    from domain import recorded
    kept = {"0a1b2c": {"project": "/p", "works_on": "feat/kept", "branch": "c/20261201-0a1b2c"}}
    monkeypatch.setattr(recorded, "record", lambda run_id: kept.get(run_id))
    s = start("resume", "0a1b2c")
    assert (s.json(s.records())["branch"], s.json(s.records())["resumable"]) == ("feat/kept", True)
    kept["0a1b2c"] = {"project": "/other", "works_on": "feat/kept"}  # another project's: not its; no own branch name
    assert (s.json(s.records())["branch"], s.json(s.records())["resumable"]) == ("", False)
    kept.clear()
    assert (s.json(s.records())["branch"], s.json(s.records())["resumable"]) == ("", False)
