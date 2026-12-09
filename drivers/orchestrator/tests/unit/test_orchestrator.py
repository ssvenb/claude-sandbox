"""drivers/orchestrator/main.py: the user's orchestrator service, opening and closing each orchestrator
run's socket, and the delegation contract served there, every request checked against the run's
project group, its role, its limit and the sessions it started."""
import json
import os

import pytest
from support.harness import load

from interfaces.driver.host import delegation, sessions

main = load("drivers/orchestrator/main.py")


class Held:
    """The session daemon as the driver interface's sessions hand it: what it holds, what it was asked."""

    def __init__(self):
        self.sessions, self.asked, self.events = {}, [], {}

    def add(self, sid, run_id, parent="abc123", exit=None, status="working", project="app", role="coder", **meta):
        self.sessions[sid] = {"id": sid, "run_id": run_id, "exit": exit, "status": None if exit is not None else status,
                              "title": "t", "said": "s", "started": len(self.sessions),
                              "meta": {"project": project, "role": role, "kind": "run", "branch": "",
                                       **({"parent": parent} if parent else {}), **meta}}
        return self.sessions[sid]

    def list(self):
        return list(self.sessions.values())

    def get(self, sid):
        if sid not in self.sessions:
            raise sessions.NotFound("no such session")
        return self.sessions[sid]

    def snapshot(self, sid):
        s = self.get(sid)
        return {"events": self.events.get(sid, []), "status": s["status"]}

    def run(self, project, kind, run_id, **kw):
        self.asked.append(("run", project, kind, run_id, kw))
        sid = f"new{len(self.sessions)}"
        meta = {"effort": kw["effort"]} if kw.get("effort") else {}
        return {"session": self.add(sid, run_id, parent=kw["parent"], project=project, role=kw["role"], status="starting", **meta),
                "new": True}

    def prompt(self, sid, text):
        self.asked.append(("prompt", sid, text))

    def tell(self, sid, command):
        self.asked.append(("tell", sid, command))

    def stop(self, sid):
        self.asked.append(("stop", sid))


@pytest.fixture
def orch(tmp_path):
    for name, group in (("app", "work"), ("api", "work"), ("blog", "home")):
        (tmp_path / f"{name}.json").write_text(json.dumps({"group": group}))
    (tmp_path / "roles.json").write_text(json.dumps({"lead": {}, "coder": {"description": "Codes"}, "reviewer": {}}))
    env = {"SANDBOX_PROJECTS_DIR": str(tmp_path), "SANDBOX_ROLES_FILE": str(tmp_path / "roles.json"), "HOME": "/h",
           "RUN_ID": "abc123", "GH_AUTH": "lead"}
    held = Held()
    return main.Orchestrator(held, run_id="abc123", group="work", role="lead", max_sessions=2, env=env)



def ask(orch, op, **args):
    """A request as the socket brings it: checked for its shape, then served."""
    return orch.handle(*delegation.request(json.dumps({"v": 1, "op": op, "args": args}).encode()))


def refused(orch, op, kind, match, **args):
    with pytest.raises(delegation.Refused, match=match) as e:
        ask(orch, op, **args)
    assert e.value.kind == kind


def test_the_group_says_its_projects_the_roles_it_may_start_and_its_limit(orch):
    orch.held.add("s1", "111111")
    orch.held.add("s2", "222222", exit=0)
    assert ask(orch, "group") == {"group": "work", "projects": ["api", "app"], "max": 2, "running": 1,
                                  "roles": [{"name": "coder", "label": "coder", "description": "Codes"},
                                            {"name": "reviewer", "label": "reviewer", "description": ""}]}


def test_a_start_is_a_session_of_a_groups_project_as_another_role_marked_as_its_own(orch):
    view = ask(orch, "start", project="api", role="coder", task="Fix #12")
    [(_, project, kind, run_id, kw)] = orch.held.asked
    assert (project, kind, kw["role"], kw["task"], kw["parent"]) == ("api", "run", "coder", "Fix #12", "abc123")
    assert sessions.RUN_ID.fullmatch(run_id)
    assert kw["env"] is orch.env  # its run's starter's, as the open handed it over
    assert view == {"id": "new0", "run_id": run_id, "project": "api", "role": "coder", "status": "starting", "title": "t",
                    "said": "s", "started": 0, "exit": None}


def test_a_start_on_a_branch_works_on_that_branch(orch):
    """ORC-81: like run.sh --branch; without one, a branch of its own."""
    ask(orch, "start", project="api", role="coder", task="Go on", branch="claude-code/20261207-abcdef")
    ask(orch, "start", project="api", role="reviewer", task="New")
    assert [kw["branch"] for *_, kw in orch.held.asked] == ["claude-code/20261207-abcdef", ""]


def test_a_start_at_an_effort_has_the_session_reason_at_it(orch):
    """ORC-84: in the same start, so no session runs without it; without one, its role's (SET-59)."""
    ask(orch, "start", project="api", role="coder", task="Hard one", effort="high")
    ask(orch, "start", project="app", role="reviewer", task="Easy one")
    assert [(op, kw["effort"]) for op, *_, kw in orch.held.asked] == [("run", "high"), ("run", "")]


def test_a_session_started_at_an_effort_is_resumed_at_it(orch):
    """ORC-86: a coder sent back to work after a review runs at the effort it was started at."""
    orch.held.add("s1", "111111", exit=0, project="api", role="coder", effort="high")
    orch.held.add("s2", "222222", exit=0, project="api", role="coder")
    ask(orch, "resume", id="s1")
    ask(orch, "resume", id="s2")
    assert [kw["effort"] for *_, kw in orch.held.asked] == ["high", ""]


@pytest.mark.parametrize("effort", ["", "medium ", "ultra", "HIGH", 3, True])
def test_a_start_at_an_effort_that_is_none_is_refused(orch, effort):
    """ORC-85, ORC-66: checked as data before anything starts."""
    refused(orch, "start", "invalid", "effort", project="api", role="coder", task="x", effort=effort)
    assert orch.held.asked == []


@pytest.mark.parametrize("branch", ["-x", "a..b", "../main", "/abs", "a b", "x.lock", "a//b", "a.", "a/", "x" * 201, "", 7])
def test_a_start_on_a_branch_that_is_no_branch_is_refused(orch, branch):
    """ORC-82, ORC-66: the name is checked as data before anything starts."""
    refused(orch, "start", "invalid", "branch", project="api", role="coder", task="x", branch=branch)
    assert orch.held.asked == []


@pytest.mark.parametrize("project, role, kind, match", [
    ("blog", "coder", "forbidden", "'blog' is not a project of the group 'work'"),
    ("nope", "coder", "forbidden", "not a project of the group"),
    ("app", "lead", "forbidden", "'lead' is this orchestrator's own role"),
    ("app", "ghost", "forbidden", "'ghost' is not a role it may start: coder, reviewer"),
])
def test_a_start_outside_its_group_or_as_its_own_role_is_refused(orch, project, role, kind, match):
    refused(orch, "start", kind, match, project=project, role=role, task="x")
    assert orch.held.asked == []


def test_only_the_roles_it_is_given_may_be_started_when_it_is_given_some(orch):
    orch.allowed = ("reviewer",)
    refused(orch, "start", "forbidden", "'coder' is not a role it may start: reviewer", project="app", role="coder", task="x")
    assert ask(orch, "start", project="app", role="reviewer", task="x")["role"] == "reviewer"


def test_no_more_of_its_sessions_run_at_once_than_its_limit_others_not_counted(orch):
    orch.held.add("other", "999999", parent="ffffff")  # another orchestrator's
    orch.held.add("gone", "888888", exit=0)  # its own, ended
    ask(orch, "start", project="app", role="coder", task="one")
    ask(orch, "start", project="app", role="coder", task="two")
    refused(orch, "start", "limit", "2 of its sessions run already", project="app", role="coder", task="three")


def test_it_lists_its_own_sessions_alone_running_and_ended(orch):
    orch.held.add("s1", "111111")
    orch.held.add("s2", "222222", exit=3)
    orch.held.add("x1", "333333", parent="ffffff")
    orch.held.add("x2", "444444", parent="")
    assert [(v["id"], v["status"], v["exit"]) for v in ask(orch, "list")] == [("s1", "working", None), ("s2", "ended", 3)]


@pytest.mark.parametrize("op, args", [("read", {}), ("send", {"text": "hi"}), ("interrupt", {}), ("stop", {}), ("resume", {}),
                                      ("answer", {"question": "q1", "answers": {"a": "b"}})])
def test_a_session_it_did_not_start_is_one_it_knows_nothing_of(orch, op, args):
    orch.held.add("x1", "333333", parent="ffffff")
    refused(orch, op, "not-found", "no session 'x1' of this orchestrator's", id="x1", **args)
    refused(orch, op, "not-found", "no session 'nope'", id="nope", **args)
    assert orch.held.asked == []


def test_read_is_the_conversation_from_where_it_left_off_briefly_and_its_open_question(orch):
    orch.held.add("s1", "111111", status="question")
    orch.held.events["s1"] = [
        {"type": "boot", "text": "#1 build"},
        {"type": "user", "id": "u1", "text": "Fix #12"},
        {"type": "text", "id": "b1", "kind": "thinking", "text": "hmm"},
        {"type": "text", "id": "b2", "kind": "text", "text": "On it."},
        {"type": "tool", "id": "t1", "name": "Bash", "input": {"command": "pytest -q\nmore", "n": 1}, "output": "lots", "error": True},
        {"type": "tool", "id": "t2", "name": "Read", "parent": "t9", "input": {}},
        {"type": "ask", "id": "q1", "questions": [{"question": "Which?", "header": "H", "multi": False,
                                                   "options": [{"label": "A", "description": "a"}, {"label": "B"}]}]},
    ]
    read = ask(orch, "read", id="111111")  # by its run's id too
    assert read["events"] == [{"type": "user", "text": "Fix #12"}, {"type": "agent", "text": "On it."},
                              {"type": "tool", "name": "Bash", "input": {"command": "pytest -q"}, "error": True},
                              {"type": "question", "id": "q1", "answered": False,
                               "questions": [{"question": "Which?", "header": "H", "multi": False, "options": ["A", "B"]}]}]
    assert read["question"] == {"id": "q1", "questions": read["events"][-1]["questions"]}
    assert read["next"] == 7 and read["session"]["status"] == "question"
    assert ask(orch, "read", id="s1", after=read["next"])["events"] == []
    assert ask(orch, "read", id="s1", after=99)["next"] == 7


def test_while_it_works_the_last_event_comes_again_as_it_may_still_grow(orch):
    orch.held.add("s1", "111111", status="working")
    orch.held.events["s1"] = [{"type": "user", "text": "go"}, {"type": "text", "id": "b", "text": "Work"}]
    first = ask(orch, "read", id="s1")
    assert first["next"] == 1
    orch.held.events["s1"][1]["text"] = "Working on it."
    assert ask(orch, "read", id="s1", after=first["next"])["events"] == [{"type": "agent", "text": "Working on it."}]


def test_messages_answers_interrupts_and_stops_go_to_its_session(orch):
    orch.held.add("s1", "111111")
    orch.held.events["s1"] = [{"type": "ask", "id": "q1", "questions": []}]
    ask(orch, "send", id="s1", text="Also #13")
    ask(orch, "answer", id="s1", question="q1", answers={"Which?": "A"})
    ask(orch, "interrupt", id="s1")
    ask(orch, "stop", id="s1")
    assert orch.held.asked == [("prompt", "s1", "Also #13"), ("tell", "s1", {"type": "answer", "id": "q1", "answers": {"Which?": "A"}}),
                               ("tell", "s1", {"type": "interrupt"}), ("stop", "s1")]


def test_a_question_answered_already_perhaps_by_a_person_is_a_conflict(orch):
    orch.held.add("s1", "111111")
    orch.held.events["s1"] = [{"type": "ask", "id": "q1", "questions": [], "done": True}]
    refused(orch, "answer", "conflict", "question 'q1' is not open", id="s1", question="q1", answers={"a": "b"})


def test_a_stopped_session_of_its_own_is_resumed_as_it_ran_within_its_limit(orch):
    orch.held.add("s1", "111111", exit=0, project="api", role="reviewer", branch="fix/x")
    orch.held.add("live", "222222")
    assert ask(orch, "resume", id="live")["status"] == "working" and orch.held.asked == []  # running: nothing to do
    ask(orch, "resume", id="111111")
    [(_, project, kind, run_id, kw)] = orch.held.asked
    assert (project, kind, run_id, kw["role"], kw["branch"], kw["parent"]) == ("api", "resume", "111111", "reviewer", "fix/x", "abc123")
    orch.held.add("s3", "333333", exit=0)
    refused(orch, "resume", "limit", "2 of its sessions run already", id="s3")


def test_a_session_whose_project_left_the_group_is_not_resumed(orch):
    orch.held.add("s1", "111111", exit=0, project="blog")
    refused(orch, "resume", "forbidden", "not a project of the group", id="s1")


def test_what_the_daemon_refuses_or_cannot_do_is_a_refusal_of_the_contracts(orch, monkeypatch):
    orch.held.add("s1", "111111")

    def ended(sid, text):
        raise sessions.Conflict("this session has ended: resume it to go on")
    monkeypatch.setattr(orch.held, "prompt", ended)
    refused(orch, "send", "conflict", "has ended", id="s1", text="hi")

    def away():
        raise sessions.Failed("no daemon")
    monkeypatch.setattr(orch.held, "list", away)
    refused(orch, "list", "unavailable", "the session daemon: no daemon")


# --- the service: every orchestrator run's socket ------------------------------------------------------

@pytest.fixture
def service(short_tmp):
    service = main.Service(Held(), short_tmp)
    yield service
    with service.lock:
        for run_id in list(service.runs):
            service._close(run_id)


def opening(**more):
    return {"run_id": "abc123", "group": "work", "role": "lead", "owner_pid": os.getpid(), "max_sessions": 2,
            "roles": ["coder"], "env": {"HOME": "/h"}, **more}


def asked(path, op, **args):
    import socket
    with socket.socket(socket.AF_UNIX) as s:
        s.connect(str(path))
        s.sendall(json.dumps({"v": 1, "op": op, "args": args}).encode() + b"\n")
        return json.loads(s.makefile("rb").readline())


def test_an_open_is_a_socket_of_the_runs_own_in_a_directory_holding_it_alone(service, short_tmp):
    folder = main.Path(service.handle("open", opening())["dir"])
    assert folder == short_tmp / "abc123" and os.listdir(folder) == ["sessions.sock"]
    assert (folder.stat().st_mode & 0o777) == 0o700 and (os.stat(folder / "sessions.sock").st_mode & 0o077) == 0  # yours alone
    orch = service.runs["abc123"][0].orchestrator
    assert (orch.group, orch.role, orch.max, orch.allowed, orch.env) == ("work", "lead", 2, ("coder",), {"HOME": "/h"})
    assert asked(folder / "sessions.sock", "list") == {"ok": []}  # the contract, served
    state = json.loads((short_tmp / "state/abc123.json").read_text())
    assert state == opening() and (os.stat(short_tmp / "state/abc123.json").st_mode & 0o777) == 0o600


def test_a_second_open_of_a_run_replaces_the_first_in_the_same_directory(service, short_tmp):
    """A resumed run, or the service restarting: a container that has the directory mounted keeps it."""
    first = service.handle("open", opening())["dir"]
    inode = os.stat(first).st_ino
    second = service.handle("open", opening(group="home"))["dir"]
    assert first == second and os.stat(second).st_ino == inode
    assert service.runs["abc123"][0].orchestrator.group == "home" and asked(main.Path(second) / "sessions.sock", "group")["ok"]["group"] == "home"


def test_a_close_takes_the_socket_its_directory_and_its_state(service, short_tmp):
    service.handle("open", opening())
    assert service.handle("close", {"run_id": "abc123"}) == {}
    assert not (short_tmp / "abc123").exists() and not (short_tmp / "state/abc123.json").exists() and service.runs == {}
    assert service.handle("close", {"run_id": "abc123"}) == {}  # closed already: nothing to do
    with pytest.raises(delegation.Refused, match="run_id"):
        service.handle("close", {"run_id": "../x"})


@pytest.mark.parametrize("op, args, match", [("open", opening(run_id="nope"), "run_id"), ("open", opening(env=None), "env"),
                                             ("shell", {}, "no op 'shell'")])
def test_what_is_no_request_of_the_service_is_refused(service, op, args, match):
    with pytest.raises(delegation.Refused, match=match):
        service.handle(op, args)
    assert service.runs == {}


def test_a_run_whose_host_stage_is_gone_is_closed(service, short_tmp):
    import subprocess
    gone = subprocess.Popen(["true"])
    gone.wait()
    service.handle("open", opening(owner_pid=gone.pid))
    service.handle("open", opening(run_id="0a1b2c"))
    service.reap()
    assert list(service.runs) == ["0a1b2c"] and not (short_tmp / "abc123").exists()


def test_a_restarted_service_opens_again_what_was_open_of_the_runs_still_going(short_tmp):
    import subprocess
    first = main.Service(Held(), short_tmp)
    folder = first.handle("open", opening())["dir"]
    gone = subprocess.Popen(["true"])
    gone.wait()
    first.handle("open", opening(run_id="0a1b2c", owner_pid=gone.pid))
    (short_tmp / "state/ffffff.json").write_text("{")  # unreadable: dropped
    for server, _ in first.runs.values():  # the service goes; its state stays
        server.shutdown()
        server.server_close()
    again = main.Service(Held(), short_tmp)
    again.restore()
    try:
        assert list(again.runs) == ["abc123"] and asked(main.Path(folder) / "sessions.sock", "list") == {"ok": []}
        assert sorted(p.name for p in (short_tmp / "state").iterdir()) == ["abc123.json"]
        assert not (short_tmp / "0a1b2c").exists()
    finally:
        with again.lock:
            again._close("abc123")


def test_the_service_answers_on_its_socket_and_refuses_what_is_no_request(service, short_tmp):
    control = main.Control(str(short_tmp / "service.sock"), service)
    import threading
    threading.Thread(target=control.serve_forever, daemon=True).start()
    try:
        env = {"SANDBOX_DELEGATION_DIR": str(short_tmp)}
        assert delegation.ask_service("hello", {}, env) == {"pid": os.getpid()}
        assert delegation.ask_service("open", opening(), env) == {"dir": str(short_tmp / "abc123")}
        with pytest.raises(delegation.Refused, match="max_sessions"):
            delegation.ask_service("open", opening(max_sessions=0), env)
        import socket
        with socket.socket(socket.AF_UNIX) as s:
            s.connect(str(short_tmp / "service.sock"))
            s.sendall(b"nonsense\n")
            assert json.loads(s.makefile("rb").readline())["error"]["message"] == "a request is a JSON line"
    finally:
        control.shutdown()
        control.server_close()


def test_its_root_is_its_users_alone(tmp_path):
    root = tmp_path / "root"
    main.own_root(root)
    assert (root.stat().st_mode & 0o777) == 0o700
    link = tmp_path / "link"
    link.symlink_to(root)
    with pytest.raises(SystemExit, match="is not yours"):
        main.own_root(link)
    assert main.parse(["--root", str(root)]).root == root
    assert main.parse([]).root == delegation.root()


def test_it_is_started_in_the_checkouts_environment_by_its_launcher():
    launcher = main.Path(main.__file__).parent / "serve.sh"
    assert os.access(launcher, os.X_OK) and "drivers/orchestrator/main.py" in launcher.read_text()
    assert not (main.Path(main.__file__).parent / "driver.json").exists()  # nothing in the core looks it up
