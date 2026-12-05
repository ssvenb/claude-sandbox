"""drivers/orchestrator/main.py: the delegation contract served to one orchestrator run, every request
checked against its project group, its role, its limit and the sessions it started."""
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
        return {"session": self.add(sid, run_id, parent=kw["parent"], project=project, role=kw["role"], status="starting"), "new": True}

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
    assert kw["env"] == {"HOME": "/h", "SANDBOX_PROJECTS_DIR": orch.env["SANDBOX_PROJECTS_DIR"],
                         "SANDBOX_ROLES_FILE": orch.env["SANDBOX_ROLES_FILE"]}  # not the orchestrator's own run's
    assert view == {"id": "new0", "run_id": run_id, "project": "api", "role": "coder", "status": "starting", "title": "t",
                    "said": "s", "started": 0, "exit": None}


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


@pytest.mark.parametrize("argv, message", [
    (["--socket", "/s", "--run-id", "nope", "--group", "g"], "--run-id is a run's id"),
    (["--socket", "/s", "--run-id", "abc123", "--group", "g", "--max-sessions", "0"], "--max-sessions is 1 or more"),
    (["--run-id", "abc123", "--group", "g"], "--socket"),
])
def test_its_command_line_is_checked(argv, message, capsys):
    with pytest.raises(SystemExit):
        main.parse(argv)
    assert message in capsys.readouterr().err


def test_its_command_line_takes_the_roles_it_may_start():
    opts = main.parse(["--socket", "/s", "--run-id", "abc123", "--group", "g", "--role", "lead", "--roles", "coder, reviewer,,",
                       "--owner-pid", "1"])
    assert (opts.roles, opts.max_sessions, opts.role, opts.owner_pid) == (["coder", "reviewer"], 3, "lead", 1)


def test_it_declares_that_it_serves_the_delegation_contract():
    manifest = json.loads((main.Path(main.__file__).parent / "driver.json").read_text())
    assert manifest["serves"] == ["delegation"] and manifest["command"] == "main.py"
    assert os.access(main.__file__, os.X_OK)
