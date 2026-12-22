"""drivers/orchestrator/main.py: the user's orchestrator service, opening and closing each orchestrator
run's socket, and the delegation contract served there, every request checked against the run's
project group, its role, its limit and the sessions it started."""
import json
import os
import queue
import threading
import time
from pathlib import Path

import pytest
from support.harness import load

from interfaces.driver.host import delegation, sessions, views

main = load("drivers/orchestrator/main.py")


class Held:
    """The session daemon as the driver interface's sessions hand it: what it holds, what it was asked."""

    def __init__(self):
        self.sessions, self.asked, self.events = {}, [], {}

    def add(self, sid, run_id, parent="abc123", exit=None, status="working", project="app", role="coder", events=0, **meta):
        self.sessions[sid] = {"id": sid, "run_id": run_id, "exit": exit, "status": None if exit is not None else status,
                              "title": "t", "said": "s", "started": len(self.sessions), "events": events,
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
        return {"events": self.events.get(sid, []), "status": s["status"], "session": dict(s)}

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

    def remove(self, sid):
        self.asked.append(("remove", sid))
        del self.sessions[sid]


class Polling:
    """The polling service as the driver interface's views client reaches it: each project's view
    as a test has it (`set`), pushed to the connections subscribed to it; what each connection
    wanted. `down` makes it unreachable."""

    def __init__(self):
        self.views, self.held, self.down = {}, [], False
        self.lock = threading.Lock()

    def hold(self):
        if self.down:
            raise views.Failed("no polling service answers")
        h = PollHeld(self)
        with self.lock:
            self.held.append(h)
        return h

    def set(self, project, view):
        with self.lock:
            self.views[project] = view
            for h in self.held:
                if project in h.subscribed and not h.closed:
                    h.pushes.put({"project": project, "view": view})

    def open(self):
        """The connections still open, and what each wanted: [(project, plugin, source, seconds), …]."""
        with self.lock:
            return [h.wanted for h in self.held if not h.closed]

    def view(self, project):
        with self.lock:
            return self.views.get(project, {"lists": [], "notes": ["Not described yet"], "described": False})


class PollHeld:
    def __init__(self, polling):
        self.polling, self.wanted, self.subscribed, self.closed = polling, [], set(), False
        self.pushes = queue.Queue()

    def want(self, project, plugin=None, source=None, seconds=None):
        self.wanted.append((project, plugin, source, seconds))
        return {}

    def subscribe(self, project):
        self.subscribed.add(project)
        return self.polling.view(project)

    def __iter__(self):
        while (push := self.pushes.get()) is not None:
            yield push

    def close(self):
        self.closed = True
        self.pushes.put(None)


@pytest.fixture
def orch(tmp_path):
    (tmp_path / "projects").mkdir()
    for name, group in (("app", "work"), ("api", "work"), ("blog", "home")):
        (tmp_path / f"projects/{name}.json").write_text(json.dumps({"group": group}))
    (tmp_path / "roles.json").write_text(json.dumps({"lead": {}, "coder": {"description": "Codes"}, "reviewer": {}}))
    env = {"SANDBOX_SETTINGS_DIR": str(tmp_path), "HOME": str(tmp_path / "home"),  # projects/ and roles.json (SET-31)
           "RUN_ID": "abc123", "GH_AUTH": "lead"}
    held = Held()
    polling = Polling()  # each project's view, as a test has the polling service compose it
    asked = []
    orch = main.Orchestrator(held, run_id="abc123", group="work", role="lead", max_sessions=2, env=env,
                             polling=lambda env: asked.append(env) or polling)
    orch.polling_, orch.polling_asked = polling, asked
    return orch



TOOL = {method: tool for tool, method in main.TOOLS.items()}  # an Orchestrator's method: its tool (ORC-55)


def ask(orch, op, **args):
    """A request as the run's socket brings it (its tool, ORC-216): checked for its shape, then served."""
    return orch.handle(op, delegation.check(TOOL[op], args))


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


def test_a_start_with_a_base_and_a_target_hands_both_to_its_run(orch):
    """ORC-176, ORC-177: as run.sh --base and --target; without them, neither."""
    ask(orch, "start", project="api", role="coder", task="Part 1", base="lead/x", target="lead/x")
    ask(orch, "start", project="api", role="coder", task="Go on", branch="fix/x", target="lead/x")
    orch.max = 3
    ask(orch, "start", project="api", role="reviewer", task="New")
    assert [(kw["branch"], kw["base"], kw["target"]) for *_, kw in orch.held.asked] == [
        ("", "lead/x", "lead/x"), ("fix/x", "", "lead/x"), ("", "", "")]


def test_a_start_with_a_branch_and_a_base_is_refused(orch):
    """ORC-178: before anything starts, whether the socket's shape check or the start says it."""
    refused(orch, "start", "bad_request", "not both", project="api", role="coder", task="x", branch="fix/x", base="dev")
    with pytest.raises(delegation.Refused, match="not both"):
        orch.start("api", "coder", "x", branch="fix/x", base="dev")
    assert orch.held.asked == []


def test_a_session_started_with_a_base_and_a_target_is_resumed_with_them(orch):
    """ORC-179."""
    orch.held.add("s1", "111111", exit=0, project="api", role="coder", base="dev", target="lead/x")
    orch.held.add("s2", "222222", exit=0, project="api", role="coder")
    ask(orch, "resume", id="s1")
    ask(orch, "resume", id="s2")
    assert [(kw["base"], kw["target"]) for *_, kw in orch.held.asked] == [("dev", "lead/x"), ("", "")]


@pytest.mark.parametrize("effort", ["", "medium ", "ultra", "HIGH", 3, True])
def test_a_start_at_an_effort_that_is_none_is_refused(orch, effort):
    """ORC-85, ORC-66: checked as data before anything starts."""
    refused(orch, "start", "bad_request", "effort", project="api", role="coder", task="x", effort=effort)
    assert orch.held.asked == []


@pytest.mark.parametrize("branch", ["-x", "a..b", "../main", "/abs", "a b", "x.lock", "a//b", "a.", "a/", "x" * 201, "", 7])
def test_a_start_on_a_branch_that_is_no_branch_is_refused(orch, branch):
    """ORC-82, ORC-66: the name is checked as data before anything starts."""
    refused(orch, "start", "bad_request", "branch", project="api", role="coder", task="x", branch=branch)
    assert orch.held.asked == []


@pytest.mark.parametrize("project, role, kind, match", [
    ("blog", "coder", "refused", "'blog' is not a project of the group 'work'"),
    ("nope", "coder", "refused", "not a project of the group"),
    ("app", "lead", "refused", "'lead' is this orchestrator's own role"),
    ("app", "ghost", "refused", "'ghost' is not a role it may start: coder, reviewer"),
])
def test_a_start_outside_its_group_or_as_its_own_role_is_refused(orch, project, role, kind, match):
    refused(orch, "start", kind, match, project=project, role=role, task="x")
    assert orch.held.asked == []


def orchestrating(orch, role, *groups):
    """`role` in the orch's roles.json, orchestrating `groups` (its `orchestrates`, ORC-222)."""
    path = Path(orch.env["SANDBOX_SETTINGS_DIR"]) / "roles.json"
    roles = json.loads(path.read_text())
    roles[role] = {"groupSettings": {g: {"orchestrates": True} for g in groups}}
    path.write_text(json.dumps(roles))


@pytest.mark.parametrize("allowed", [(), ("coder", "boss")], ids=["roles-unset", "roles-lists-it"])
def test_a_role_that_orchestrates_its_group_is_neither_offered_nor_started(orch, allowed):
    """ORC-65, ORC-73: boss orchestrates work: refused, even where its roles list it; homelead
    orchestrates home only: a role like any other here."""
    orchestrating(orch, "boss", "work")
    orchestrating(orch, "homelead", "home")
    orch.allowed = allowed
    refused(orch, "start", "refused", "'boss' orchestrates the group 'work'",
            project="app", role="boss", task="x")
    assert orch.held.asked == []
    assert "boss" not in [r["name"] for r in ask(orch, "group")["roles"]]
    if not allowed:
        assert ask(orch, "start", project="app", role="homelead", task="x")["role"] == "homelead"


def test_a_session_whose_role_now_orchestrates_its_group_is_not_resumed(orch):
    """ORC-65, ORC-73: its role orchestrates work since it was started."""
    orch.held.add("s1", "111111", exit=0, project="api", role="coder")
    orchestrating(orch, "coder", "work")
    refused(orch, "resume", "refused", "'coder' orchestrates the group", id="s1")
    assert orch.held.asked == []


def test_a_role_with_the_orchestrator_plugin_enabled_that_does_not_orchestrate_is_started(orch):
    """ORC-222: the orchestrator plugin's switch alone makes no orchestrator: such a role is one it may start."""
    path = Path(orch.env["SANDBOX_SETTINGS_DIR"]) / "roles.json"
    roles = json.loads(path.read_text())
    roles["plugged"] = {"groupSettings": {"work": {"plugins": {"orchestrator": {"enabled": True}}}}}
    path.write_text(json.dumps(roles))
    assert ask(orch, "start", project="app", role="plugged", task="x")["role"] == "plugged"


def test_only_the_roles_it_is_given_may_be_started_when_it_is_given_some(orch):
    orch.allowed = ("reviewer",)
    refused(orch, "start", "refused", "'coder' is not a role it may start: reviewer", project="app", role="coder", task="x")
    assert ask(orch, "start", project="app", role="reviewer", task="x")["role"] == "reviewer"


def test_no_more_of_its_sessions_run_at_once_than_its_limit_others_not_counted(orch):
    orch.held.add("other", "999999", parent="ffffff")  # another orchestrator's
    orch.held.add("gone", "888888", exit=0)  # its own, ended
    ask(orch, "start", project="app", role="coder", task="one")
    ask(orch, "start", project="app", role="coder", task="two")
    refused(orch, "start", "refused", "2 of its sessions run already", project="app", role="coder", task="three")


def test_it_lists_its_own_sessions_alone_running_and_ended(orch):
    orch.held.add("s1", "111111")
    orch.held.add("s2", "222222", exit=3)
    orch.held.add("x1", "333333", parent="ffffff")
    orch.held.add("x2", "444444", parent="")
    assert [(v["id"], v["status"], v["exit"]) for v in ask(orch, "list")] == [("s1", "working", None), ("s2", "ended", 3)]


@pytest.mark.parametrize("op, args", [("read", {}), ("send", {"text": "hi"}), ("interrupt", {}), ("stop", {}), ("resume", {}),
                                      ("delete", {}),
                                      ("answer", {"question": "q1", "answers": {"a": "b"}})])
def test_a_session_it_did_not_start_is_one_it_knows_nothing_of(orch, op, args):
    orch.held.add("x1", "333333", parent="ffffff")
    refused(orch, op, "not_found", "no session 'x1' of this orchestrator's", id="x1", **args)
    refused(orch, op, "not_found", "no session 'nope'", id="nope", **args)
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


def test_a_read_is_of_one_moment_though_the_session_moves_on_between_its_asks_of_the_daemon(orch):
    """Issue #331: the session asks its question after the driver found it in the daemon's list and
    before it took its snapshot. The read says what the snapshot does, status and events alike."""
    orch.held.add("s1", "111111", status="working")
    asked = {"type": "ask", "id": "q1", "questions": [{"question": "Which?", "options": [{"label": "A"}]}]}
    snapshot = orch.held.snapshot

    def moved_on(sid):  # the agent asks between the list and the snapshot
        orch.held.sessions["s1"] = {**orch.held.sessions["s1"], "status": "question"}  # the daemon's answers are copies
        orch.held.events["s1"] = [asked]
        return snapshot(sid)
    orch.held.snapshot = moved_on
    read = ask(orch, "read", id="s1")
    assert read["question"]["id"] == "q1" and read["session"]["status"] == "question"
    assert read["next"] == 1  # nothing streams while it waits on an answer


def test_messages_answers_interrupts_and_stops_go_to_its_session(orch):
    orch.held.add("s1", "111111")
    ask(orch, "send", id="s1", text="Also #13")
    orch.held.events["s1"] = [{"type": "ask", "id": "q1", "questions": []}]
    ask(orch, "answer", id="s1", question="q1", answers={"Which?": "A"})
    ask(orch, "interrupt", id="s1")
    ask(orch, "stop", id="s1")
    assert orch.held.asked == [("prompt", "s1", "Also #13"), ("tell", "s1", {"type": "answer", "id": "q1", "answers": {"Which?": "A"}}),
                               ("tell", "s1", {"type": "interrupt"}), ("stop", "s1")]


def test_a_message_to_a_session_with_an_open_question_is_a_conflict_and_delivers_nothing(orch):
    """ORC-225: the question is answered with answer_question; the message would hide it."""
    orch.held.add("s1", "111111")
    orch.held.events["s1"] = [{"type": "ask", "id": "q1", "questions": []}]
    refused(orch, "send", "conflict", r"open question \(q1\).*answer_question", id="s1", text="use SQLite")
    assert orch.held.asked == []


def test_a_message_after_the_question_was_answered_goes_to_its_session(orch):
    orch.held.add("s1", "111111")
    orch.held.events["s1"] = [{"type": "ask", "id": "q1", "questions": [], "done": True}]
    ask(orch, "send", id="s1", text="Also #13")
    assert orch.held.asked == [("prompt", "s1", "Also #13")]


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
    refused(orch, "resume", "refused", "2 of its sessions run already", id="s3")


def test_a_session_whose_project_left_the_group_is_not_resumed(orch):
    orch.held.add("s1", "111111", exit=0, project="blog")
    refused(orch, "resume", "refused", "not a project of the group", id="s1")


def test_what_the_daemon_refuses_or_cannot_do_is_a_refusal_of_the_contracts(orch, monkeypatch):
    orch.held.add("s1", "111111")

    def ended(sid, text):
        raise sessions.Conflict("this session has ended: resume it to go on")
    monkeypatch.setattr(orch.held, "prompt", ended)
    refused(orch, "send", "conflict", "has ended", id="s1", text="hi")

    def away():
        raise sessions.Failed("no daemon")
    monkeypatch.setattr(orch.held, "list", away)
    refused(orch, "list", "failed", "the session daemon: no daemon")


# --- delete --------------------------------------------------------------------------------------------

def test_a_delete_removes_its_session_stopped_first_and_tidies_up_nothing_of_its_branch(orch, monkeypatch):
    """ORC-94, ORC-95: as the dashboard's Delete (the daemon's remove stops it first); no pull request
    is closed, no branch deleted: nothing is asked but the remove. The run's last session takes what
    its agent kept of the run with it: the run is deleted through the driver interface, for good or
    kept (SVC-53), its session's project named."""
    forgotten = []
    monkeypatch.setattr(main.records, "delete_run", lambda env, run_id, project="": forgotten.append((run_id, env, project)) or [])
    orch.held.add("s1", "111111")
    orch.held.add("s2", "222222", exit=0)
    assert ask(orch, "delete", id="111111") == {"id": "s1", "run_id": "111111", "deleted": True}
    assert orch.held.asked == [("remove", "s1")] and [v["id"] for v in ask(orch, "list")] == ["s2"]
    assert forgotten == [("111111", orch.env, "app")]


def test_a_delete_of_a_run_with_another_session_listed_keeps_what_its_agent_kept(orch, monkeypatch):
    forgotten = []
    monkeypatch.setattr(main.records, "delete_run", lambda env, run_id, project="": forgotten.append(run_id) or [])
    orch.held.add("old", "111111", exit=0)
    orch.held.add("new", "111111")
    ask(orch, "delete", id="new")
    assert orch.held.asked == [("remove", "new")] and forgotten == []


# --- wait: a long poll -------------------------------------------------------------------------------

@pytest.fixture
def quick(monkeypatch):
    """Waits look often; and one wait after another is a wait sent after the previous answer was read,
    not one of the same message (ORC-112 is tested on its own, with `same_message`)."""
    monkeypatch.setattr(main, "LOOK", 0.01)
    monkeypatch.setattr(main, "AGAIN", -1)


@pytest.fixture
def same_message(quick, monkeypatch):
    """A wait within AGAIN seconds of the last answer is one the agent sent in the same message."""
    monkeypatch.setattr(main, "AGAIN", 2.0)


def settled(orch):
    """Its sessions as they are now are what the next wait compares with: as when its socket opened."""
    orch.mark(orch.mine())
    return orch


def later(seconds, do):
    t = threading.Timer(seconds, do)
    t.start()
    return t


def test_a_wait_answers_once_a_session_has_another_status_with_it_and_where_to_read_from(orch, quick):
    """ORC-96, ORC-97, ORC-98."""
    orch.held.add("s1", "111111", status="working", events=4)
    orch.held.add("s2", "222222", status="idle", events=2)
    settled(orch)
    later(0.1, lambda: orch.held.sessions["s1"].update(status="idle", events=6))
    began = time.monotonic()
    assert ask(orch, "wait", timeout=5) == [{"id": "s1", "run_id": "111111", "status": "idle", "next": 6}]
    assert time.monotonic() - began < 2


def test_new_events_alone_are_no_change(orch, quick):
    """ORC-97 (#456): tool calls, results and text of a session still working do not end a wait."""
    orch.held.add("s1", "111111", status="working", events=4)
    settled(orch)
    later(0.1, lambda: orch.held.sessions["s1"].update(events=9))
    began = time.monotonic()
    assert ask(orch, "wait", timeout=1) == []
    assert time.monotonic() - began >= 1


def test_a_new_question_while_the_status_stays_question_is_a_change(orch, quick):
    """ORC-97: another open question counts, though the status reads `question` before and after."""
    orch.held.add("s1", "111111", status="question", events=1)
    orch.held.events["s1"] = [{"type": "ask", "id": "q1", "questions": []}]
    settled(orch)
    assert ask(orch, "wait", timeout=0) == []
    orch.held.events["s1"] = [{"type": "ask", "id": "q1", "questions": [], "done": True},
                              {"type": "ask", "id": "q2", "questions": []}]
    orch.held.sessions["s1"].update(events=2)
    assert [c["id"] for c in ask(orch, "wait", timeout=0)] == ["s1"]


def test_a_wait_with_no_change_answers_an_empty_list_once_its_timeout_has_passed(orch, quick):
    """ORC-96, ORC-98."""
    orch.held.add("s1", "111111")
    settled(orch)
    began = time.monotonic()
    assert ask(orch, "wait", timeout=1) == []
    assert 1 <= time.monotonic() - began < 2
    assert ask(orch, "wait", timeout=0) == []


def test_without_a_timeout_a_wait_lasts_600_seconds_at_most(orch, quick, monkeypatch):
    """ORC-100."""
    assert main.WAIT == 600
    monkeypatch.setattr(main, "WAIT", 0.2)
    orch.held.add("s1", "111111")
    settled(orch)
    assert ask(orch, "wait") == []


def test_a_change_since_the_previous_answer_is_answered_at_once_and_only_once(orch, quick):
    """ORC-99: what changed while it was not waiting is not missed, and is told once."""
    orch.held.add("s1", "111111", status="working", events=3)
    settled(orch)
    orch.held.sessions["s1"].update(status="question", events=4)  # a new question, between two waits
    assert ask(orch, "wait", timeout=0) == [{"id": "s1", "run_id": "111111", "status": "question", "next": 4}]
    assert ask(orch, "wait", timeout=0) == []


def test_a_change_since_the_socket_opened_answers_the_first_wait(orch, quick):
    """ORC-99: before the first answer, since the run's socket opened (a session started since counts)."""
    orch.held.add("s1", "111111")
    orch.held.add("s0", "000000", parent="ffffff")  # not its own
    fresh = main.Orchestrator(orch.held, run_id="abc123", group="work", role="lead", env=orch.env, polling=lambda e: Polling())
    assert ask(fresh, "wait", timeout=0) == []
    orch.held.add("s2", "222222", status="starting")
    assert [c["id"] for c in ask(fresh, "wait", timeout=0)] == ["s2"]


@pytest.mark.parametrize("change", [{"status": "idle"}, {"exit": 0}])
def test_another_status_is_a_change(orch, quick, change):
    """ORC-97: one that ended is a change too."""
    orch.held.add("s1", "111111", status="working", events=2)
    settled(orch)
    orch.held.sessions["s1"].update(change)
    [changed] = ask(orch, "wait", timeout=0)
    assert changed["status"] == ("ended" if "exit" in change else "idle") and changed["next"] == 2


def test_a_wait_on_some_sessions_answers_for_them_alone_and_the_others_changes_wait_for_their_wait(orch, quick):
    """ORC-96: `ids` (a session's id or its run's) names those it waits on."""
    orch.held.add("s1", "111111", events=1)
    orch.held.add("s2", "222222", events=1)
    settled(orch)
    orch.held.sessions["s2"].update(status="idle", events=5)
    assert ask(orch, "wait", ids=["s1"], timeout=0) == []
    later(0.1, lambda: orch.held.sessions["s1"].update(status="idle", events=2))
    assert [c["id"] for c in ask(orch, "wait", ids=["111111"], timeout=5)] == ["s1"]
    assert [c["id"] for c in ask(orch, "wait", timeout=0)] == ["s2"]


def test_a_run_has_one_wait_open_at_a_time_a_new_one_replacing_it(orch, quick):
    """SEC-08: each open wait holds a thread of the service and looks at the daemon every second;
    another wait of the run's ends the one open (answered [] at once), whose changes the new one answers."""
    orch.held.add("s1", "111111", events=1)
    settled(orch)
    answers = []
    first = threading.Thread(target=lambda: answers.append(("first", ask(orch, "wait", timeout=30), time.monotonic())))
    first.start()
    time.sleep(0.2)
    began = time.monotonic()
    second = threading.Thread(target=lambda: answers.append(("second", ask(orch, "wait", timeout=30), time.monotonic())))
    second.start()
    first.join(5)
    assert answers and answers[0][0] == "first" and answers[0][1] == [] and answers[0][2] - began < 1
    orch.held.sessions["s1"].update(status="idle", events=2)
    second.join(5)
    assert [(who, [c["id"] for c in said]) for who, said, _ in answers] == [("first", []), ("second", ["s1"])]


def test_the_window_of_a_wait_of_the_same_message_is_2_seconds():
    """ORC-112."""
    assert main.AGAIN == 2.0


def test_a_second_wait_right_after_an_answer_answers_at_once_with_that_answers_entries(orch, same_message):
    """ORC-112: the agent sent both waits in one message; the second cannot react to the first's
    answer, so it does not block for its timeout but answers what the first did."""
    orch.held.add("s1", "111111", status="idle", events=4)
    orch.held.add("s2", "222222", status="idle", events=2)
    settled(orch)
    later(0.1, lambda: orch.held.sessions["s1"].update(status="question", events=6))
    first = ask(orch, "wait", timeout=5)
    assert first == [{"id": "s1", "run_id": "111111", "status": "question", "next": 6}]
    began = time.monotonic()
    assert ask(orch, "wait", timeout=30) == first
    assert ask(orch, "wait", ids=["s1"], timeout=30) == first
    assert ask(orch, "wait", ids=["s2"], timeout=30) == []  # it had no entry for s2
    assert time.monotonic() - began < 1


def test_a_second_wait_right_after_a_timeout_answers_an_empty_list_at_once(orch, same_message):
    """ORC-112, ORC-98."""
    orch.held.add("s1", "111111")
    settled(orch)
    assert ask(orch, "wait", timeout=1) == []
    began = time.monotonic()
    assert ask(orch, "wait", timeout=30) == []
    assert time.monotonic() - began < 1


def test_a_change_since_the_answer_is_answered_rather_than_the_answer_again(orch, same_message):
    """ORC-112: only while none of its sessions changed since."""
    orch.held.add("s1", "111111", events=1)
    orch.held.add("s2", "222222", events=1)
    settled(orch)
    orch.held.sessions["s1"].update(status="idle", events=2)
    assert [c["id"] for c in ask(orch, "wait", timeout=0)] == ["s1"]
    orch.held.sessions["s2"].update(status="idle", events=3)
    assert [c["id"] for c in ask(orch, "wait", timeout=30)] == ["s2"]


def test_another_tool_asked_between_two_waits_has_the_second_wait_block(orch, same_message):
    """ORC-112: a wait after another tool call is one that could read the answer: it waits."""
    orch.held.add("s1", "111111", events=1)
    settled(orch)
    orch.held.sessions["s1"].update(status="idle", events=2)
    assert [c["id"] for c in ask(orch, "wait", timeout=0)] == ["s1"]
    ask(orch, "list")
    began = time.monotonic()
    assert ask(orch, "wait", timeout=1) == []
    assert time.monotonic() - began >= 1


def test_the_2_seconds_count_from_the_last_real_answer_not_from_one_given_again(orch, same_message, monkeypatch):
    """ORC-113: however many waits answered again since, one sent more than 2 s after the last
    answer that told a change or the timeout's end blocks."""
    monkeypatch.setattr(main, "AGAIN", 0.5)
    orch.held.add("s1", "111111", events=1)
    settled(orch)
    orch.held.sessions["s1"].update(status="idle", events=2)
    assert [c["id"] for c in ask(orch, "wait", timeout=0)] == ["s1"]
    time.sleep(0.3)
    assert [c["id"] for c in ask(orch, "wait", timeout=30)] == ["s1"]  # answered again: the window stays
    time.sleep(0.3)  # 0.6 s after the real answer, 0.3 s after the one given again
    began = time.monotonic()
    assert ask(orch, "wait", timeout=1) == []
    assert time.monotonic() - began >= 1


def test_the_2_seconds_do_not_count_from_the_answer_to_a_replaced_wait(orch, same_message):
    """ORC-113: a wait a newer one replaced answers [], which is not an answer to answer again."""
    orch.held.add("s1", "111111", events=1)
    settled(orch)
    first = threading.Thread(target=lambda: ask(orch, "wait", timeout=30))
    first.start()
    time.sleep(0.2)
    answers = []
    second = threading.Thread(target=lambda: answers.append(ask(orch, "wait", timeout=1)))
    second.start()
    first.join(5)
    assert orch.answered is None  # the replaced one's [] is not an answer to give again
    second.join(5)
    assert answers == [[]] and orch.answered is not None


def test_a_wait_replaced_while_it_answers_a_change_leaves_the_newer_waits_answer_the_last(orch, same_message, monkeypatch):
    """ORC-113: a wait that a newer one replaced in the middle of a look, and that answers the change
    it saw there, does not become the answer the 2 s count from: the newer wait's answer does."""
    orch.held.add("s1", "111111", events=1)
    orch.held.add("s2", "222222", events=1)
    settled(orch)
    looking, go, calls = threading.Event(), threading.Event(), []
    listed = orch.mine

    def mine():  # the first wait's look (after its ids were looked up) is held until the newer wait replaced it
        if threading.current_thread().name == "first":
            calls.append(1)
            if len(calls) == 2:
                looking.set()
                go.wait(5)
        return listed()
    monkeypatch.setattr(orch, "mine", mine)
    answers = {}
    first = threading.Thread(name="first", target=lambda: answers.update(first=ask(orch, "wait", ids=["s1"], timeout=30)))
    first.start()
    assert looking.wait(5)
    orch.held.sessions["s1"].update(status="idle", events=2)
    second = threading.Thread(target=lambda: answers.update(second=ask(orch, "wait", ids=["s2"], timeout=1)))
    second.start()
    time.sleep(0.2)  # the newer wait is open, replacing the first
    go.set()
    first.join(5)
    assert [c["id"] for c in answers["first"]] == ["s1"]  # it saw the change in the look it was in
    assert orch.answered is None, "the replaced wait's answer counts as the last"
    second.join(5)
    assert answers["second"] == [] and orch.answered is not None


def test_a_wait_on_a_session_it_did_not_start_is_refused(orch):
    """ORC-65: wait_sessions' ids are checked as any id is."""
    orch.held.add("s1", "111111")
    orch.held.add("x1", "333333", parent="ffffff")
    refused(orch, "wait", "not_found", "no session 'x1' of this orchestrator's", ids=["s1", "x1"], timeout=0)


def test_a_resumed_session_is_a_change(orch, quick):
    orch.held.add("s1", "111111", exit=0, events=9)
    settled(orch)
    orch.held.add("s1b", "111111", status="starting", events=9)
    assert ask(orch, "wait", timeout=0) == [{"id": "s1b", "run_id": "111111", "status": "starting", "next": 9}]


def pulls(branch, status):
    item = {"url": "https://github.com/o/app/pull/7", "title": "Fix", "ref": "#7", "branch": branch, "status": status}
    return {"lists": [{"title": "Pull requests", "items": [item]}]}


def keep_record(orch, run_id, **rec):
    """A run's record on this machine (SET-82), as the driver interface keeps it."""
    folder = Path(orch.env["HOME"]) / ".local/state/claude-sandbox/runs"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{run_id}.json").write_text(json.dumps({"agent": "claude", "profile": "", **rec}))


def test_a_pull_requests_ci_is_no_change_nor_part_of_the_answer(orch, quick):
    """ORC-97, ORC-98: the CI of the pull request on a session's branch turning fail, pending or ok ends
    no wait; a status change is answered with the session's id, run id, status and next alone."""
    keep_record(orch, "111111", works_on="fix/x")
    orch.held.add("s1", "111111", status="working", events=1, branch="fix/x")
    orch.polling_.set("app", pulls("fix/x", "pending"))
    settled(orch)
    for status in ("fail", "pending", "ok"):
        orch.polling_.set("app", pulls("fix/x", status))
        assert ask(orch, "wait", timeout=1) == [], status
    later(0.1, lambda: orch.held.sessions["s1"].update(status="idle"))
    assert ask(orch, "wait", timeout=5) == [{"id": "s1", "run_id": "111111", "status": "idle", "next": 1}]


def test_a_wait_wants_nothing_from_the_polling_service(orch, quick):
    """ORC-111: a wait, on some of its sessions or every one, asks the polling service nothing."""
    orch.held.add("s1", "111111", project="app", status="working")
    orch.held.add("s2", "222222", project="api", status="working")
    settled(orch)
    seen = []
    later(0.2, lambda: seen.append(orch.polling_.open()))
    assert ask(orch, "wait", ids=["s1"], timeout=1) == []
    later(0.2, lambda: seen.append(orch.polling_.open()))
    assert ask(orch, "wait", timeout=1) == []
    assert seen == [[], []] and orch.polling_asked == []



def test_a_wait_runs_no_plugin_code(orch, quick, monkeypatch):
    """ORC-110: the CI is the view's alone; nothing is run on the host for it."""
    import subprocess
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail(f"ran {a}"))
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail(f"ran {a}"))
    orch.held.add("s1", "111111", exit=0, events=3, branch="fix/x")
    orch.polling_.set("app", pulls("fix/x", "pending"))
    settled(orch)
    assert ask(orch, "wait", timeout=1) == []
    assert not hasattr(main, "subprocess")


# --- the service: every orchestrator run's socket, on the service interface (ORC-58, ORC-216) -----------

@pytest.fixture
def home():
    """A HOME with a short path (the run's socket is under it), as install.sh leaves it for the services."""
    import shutil
    import tempfile
    from support.harness import host_environment
    path = Path(tempfile.mkdtemp(prefix="sbu-", dir="/tmp"))
    host_environment(path, {"PATH": os.environ["PATH"]})
    yield path
    shutil.rmtree(path, ignore_errors=True)


class Daemon:
    """The delegation service in this process, in HOME `home`: started, serving in a thread, stopped."""

    def __init__(self, home, held=None):
        self.env = {"HOME": str(home), "PATH": os.environ["PATH"]}
        self.svc = main.service(held or Held())
        self.svc.start(dict(self.env))
        self.thread = threading.Thread(target=self.svc.serve, daemon=True)
        self.thread.start()

    def stop(self, close=True):
        if close:
            for run in list(self.svc.runs.values()):
                self.svc.close(run)
        else:  # as the daemon goes: its runs' sockets with it, what it keeps of them kept
            for run in list(self.svc.runs.values()):
                for path in list(run.sockets):
                    run.sockets.pop(path).close()
        self.svc.stop()
        self.thread.join(5)

    def driver(self):
        from services.delegation.host.client import Delegation
        return Delegation(None, self.env)

    def plugin(self, run="abc123"):
        from services.delegation.host.client import Delegation, sign
        return Delegation(sign(f"plugin:orchestrator@{run}", self.env), self.env)


@pytest.fixture
def daemon(home):
    d = Daemon(home)
    yield d
    d.stop()


def run_env(**more):
    return {"SANDBOX_GROUP": "work", "SANDBOX_ROLE": "lead", "RUN_ID": "abc123", "HOME": "/h", **more}


def container(path, *requests):
    """Requests on a run's socket as its container sends them, hello first: their answers."""
    import socket
    with socket.socket(socket.AF_UNIX) as s, s.makefile("rb") as f:
        s.connect(str(path))
        out = []
        for r in ({"op": "hello", "args": {}}, *requests):
            s.sendall(json.dumps({"v": 1, **r}).encode() + b"\n")
            out.append(json.loads(f.readline()))
        return out[1:]


STARTER = {"HOME": "/s"}  # a run's starter's environment, as the driver hands it over with open_run (ORC-67)


def test_hello_offers_delegation_serve_to_the_driver_and_a_plugin_and_the_tools_to_the_container_alone(daemon):
    """ORC-216, SVC-15, SVC-27."""
    ops = daemon.driver().client.hello()["ops"]
    assert ops["delegation_serve"]["callers"] == ["driver", "plugin"]
    assert ops["open_run"]["callers"] == ["driver"] and "starter" in ops["open_run"]["args"]
    assert all(ops[tool]["callers"] == ["container"] for tool in main.TOOLS)
    assert ops["start_session"]["args"]["task"] == {"type": "string", "required": True}
    assert ops["wait_sessions"]["args"]["ids"] == {"type": "array", "required": False}


def test_a_runs_socket_is_in_a_directory_of_its_own_in_homes_and_serves_the_tools_as_its_container(daemon, home):
    """ORC-59, ORC-61, SVC-26, SVC-39: open_run, then delegation_serve: the run's socket (0600) alone in
    run-<run> (0700) in HOME's delegation directory; the run's Orchestrator with its group, role, own
    branch (RUN_BRANCH, ORC-180) and limits, its sessions run with `starter` (ORC-67)."""
    driver = daemon.driver()
    driver.open_run("abc123", os.getpid(), run_env(RUN_BRANCH="lead/20261210-abc123", AGENT="claude"), starter={"HOME": "/s"})
    folder = Path(driver.delegation_serve(run="abc123", max_sessions=2, roles=["coder"])["dir"])
    assert folder == home / ".local/state/claude-sandbox/delegation/run-abc123"
    assert os.listdir(folder) == [delegation.SOCKET]
    assert (folder.stat().st_mode & 0o777) == 0o700 and (os.stat(folder / delegation.SOCKET).st_mode & 0o777) == 0o600
    orch = daemon.svc.orchestrators["abc123"]
    assert (orch.run_id, orch.group, orch.role, orch.max, orch.allowed, orch.env, orch.branch_name) == \
        ("abc123", "work", "lead", 2, ("coder",), {"HOME": "/s"}, "lead/20261210-abc123")
    assert container(folder / delegation.SOCKET, {"op": "list_sessions", "args": {}}) == [{"ok": []}]


def test_a_run_started_on_a_project_is_served_with_it_and_its_kept_own_branch(daemon, home):
    """ORC-180 (ORC-231, SET-78): the run's SANDBOX_PROJECT and RUN_BRANCH, and its own branch's name as kept
    with the run in its HOME's runs directory."""
    kept = home / ".local/state/claude-sandbox/runs/abc123.json"
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_text(json.dumps({"branch": "lead/20261210-abc123"}))
    driver = daemon.driver()
    driver.open_run("abc123", os.getpid(), run_env(RUN_BRANCH="feature/x", SANDBOX_PROJECT="app", HOME=str(home)),
                    starter={"HOME": "/s"})
    driver.delegation_serve(run="abc123", max_sessions=2, roles=["coder"])
    orch = daemon.svc.orchestrators["abc123"]
    assert (orch.branch_name, orch.started_on, orch.own_branch) == ("feature/x", "app", "lead/20261210-abc123")


def test_the_runs_id_on_the_services_is_not_its_sessions_parent(daemon):
    """A run's id on the services (RUN_ID-<digest>, service_run): its sessions' parent is its RUN_ID;
    without one of its own, its id."""
    driver = daemon.driver()
    driver.open_run("abc123-0f0f0f0f", os.getpid(), run_env(), starter=STARTER)
    driver.delegation_serve(run="abc123-0f0f0f0f")
    driver.open_run("def456", os.getpid(), run_env(), starter=STARTER)
    driver.delegation_serve(run="def456")
    assert daemon.svc.orchestrators["abc123-0f0f0f0f"].run_id == "abc123"
    assert daemon.svc.orchestrators["def456"].run_id == "def456" and daemon.svc.orchestrators["def456"].max == 3
    assert daemon.svc.orchestrators["def456"].env == STARTER


@pytest.mark.parametrize("starter", [None, {}])
def test_a_run_opened_without_its_starters_environment_is_served_no_socket(daemon, starter):
    """ORC-67: its sessions would run with the orchestrator run's own environment (its group, role,
    settings): delegation_serve is refused, naming why, and no socket is made."""
    from services.delegation.host.client import Error
    driver = daemon.driver()
    driver.open_run("abc123", os.getpid(), run_env(), starter=starter)
    with pytest.raises(Error, match="starter's environment") as e:
        driver.delegation_serve(run="abc123")
    assert e.value.kind == "refused" and "abc123" not in daemon.svc.orchestrators
    assert not (daemon.svc.dir / "run-abc123" / delegation.SOCKET).exists()


def test_a_plugin_of_the_run_serves_its_own_run_alone(daemon):
    """ORC-216, SVC-31: plugin:orchestrator@<run> asks for its own run's socket; another run's is refused,
    as is a run not open."""
    from services.delegation.host.client import Error
    daemon.driver().open_run("abc123", os.getpid(), run_env(), starter=STARTER)
    assert daemon.plugin().delegation_serve(max_sessions=1)["dir"].endswith("/run-abc123")
    with pytest.raises(Error) as e:
        daemon.plugin().delegation_serve(run="def456")
    assert e.value.kind == "refused"
    with pytest.raises(Error, match="not open on the delegation service") as e:
        daemon.plugin("def456").delegation_serve()
    with pytest.raises(Error, match="not open") as e:
        daemon.driver().delegation_serve(run="def456")
    assert e.value.kind == "not_found"
    with pytest.raises(Error, match="the driver names the run") as e:
        daemon.driver().delegation_serve()
    assert e.value.kind == "bad_request"


@pytest.mark.parametrize("args, match", [({"max_sessions": 0}, "max_sessions"), ({"roles": ["-x"]}, "roles"),
                                         ({"roles": [1]}, "roles")])
def test_a_serve_with_limits_that_are_none_is_refused(daemon, args, match):
    from services.delegation.host.client import Error
    daemon.driver().open_run("abc123", os.getpid(), run_env(), starter=STARTER)
    with pytest.raises(Error, match=match) as e:
        daemon.driver().delegation_serve(run="abc123", **args)
    assert e.value.kind == "bad_request" and daemon.svc.orchestrators == {}


def test_a_run_without_a_group_has_no_socket(daemon):
    from services.delegation.host.client import Error
    daemon.driver().open_run("abc123", os.getpid(), run_env(SANDBOX_GROUP=""), starter=STARTER)
    with pytest.raises(Error, match="no project group") as e:
        daemon.driver().delegation_serve(run="abc123")
    assert e.value.kind == "bad_request"


def test_a_second_serve_makes_the_socket_anew_in_the_same_directory(daemon):
    """A resumed run: a container that has the directory mounted keeps it."""
    driver = daemon.driver()
    driver.open_run("abc123", os.getpid(), run_env(), starter=STARTER)
    first = driver.delegation_serve(run="abc123")["dir"]
    inode = os.stat(first).st_ino
    second = driver.delegation_serve(run="abc123", max_sessions=5)["dir"]
    assert first == second and os.stat(second).st_ino == inode and daemon.svc.orchestrators["abc123"].max == 5
    assert container(Path(second) / delegation.SOCKET, {"op": "group", "args": {}})[0]["ok"]["max"] == 5


def test_close_takes_the_socket_and_its_directory_and_close_run_too(daemon):
    """ORC-62: delegation_serve with close: the socket and its directory gone, the run still open;
    close_run (SVC-35) takes them too."""
    driver = daemon.driver()
    driver.open_run("abc123", os.getpid(), run_env(), starter=STARTER)
    folder = Path(driver.delegation_serve(run="abc123")["dir"])
    assert daemon.plugin().delegation_serve(close=True) == {}
    assert not folder.exists() and "abc123" in daemon.svc.runs and daemon.svc.orchestrators == {}
    assert daemon.plugin().delegation_serve(close=True) == {}  # closed already: nothing to do
    driver.delegation_serve(run="abc123")
    driver.close_run("abc123")
    assert not folder.exists() and daemon.svc.runs == {}


def test_on_the_runs_socket_a_request_is_refused_by_its_kind(daemon):
    """ORC-216, ORC-159, SVC-20, SVC-26, ORC-65: no tool: unknown_op (an old op's name too); another
    shape: bad_request; delegation_serve (whatever token): refused; a project not the group's: refused."""
    driver = daemon.driver()
    driver.open_run("abc123", os.getpid(), run_env(SANDBOX_SETTINGS_DIR="/nowhere"), starter=STARTER)
    sock = Path(driver.delegation_serve(run="abc123")["dir"]) / delegation.SOCKET
    said = container(sock, {"op": "start", "args": {}}, {"op": "no_such_tool", "args": {}},
                     {"op": "start_session", "args": {"project": "-app", "role": "coder", "task": "x"}},
                     {"op": "start_session", "args": {"project": "app", "role": "coder", "task": "x", "nope": 1}},
                     {"op": "send_message", "args": {"id": "s1"}},
                     {"op": "start_session", "args": {"project": "app", "role": "coder", "task": ""}},
                     {"op": "wait_sessions", "args": {"ids": "s1"}},
                     {"op": "start_session", "args": {"project": "app", "role": "coder", "task": "x", "effort": "huge"}},
                     {"op": "start_session", "args": {"project": "app", "role": "coder", "task": "x", "base": "a..b"}},
                     {"op": "delegation_serve", "args": {}, "token": daemon.plugin().client.token},
                     {"op": "start_session", "args": {"project": "nope", "role": "coder", "task": "x"}})
    kinds = [a.get("error", {}).get("kind") for a in said]
    assert kinds == ["unknown_op", "unknown_op"] + ["bad_request"] * 7 + ["refused", "refused"], said


def test_a_closed_runs_socket_answers_no_tool(daemon):
    driver = daemon.driver()
    driver.open_run("abc123", os.getpid(), run_env(), starter=STARTER)
    driver.delegation_serve(run="abc123")
    run = daemon.svc.runs["abc123"]
    daemon.svc.orchestrators.clear()  # closing, between the socket's request and its answer
    from services.interface.server import Call, Caller
    with pytest.raises(main.Error, match="closed") as e:
        daemon.svc.ops["group"].fn(Call(daemon.svc, Caller("container", "container@abc123", None, "abc123"), "group", run))
    assert e.value.kind == "refused"


def test_a_restarted_service_serves_again_the_sockets_of_the_runs_still_going_and_closes_the_others(home):
    """ORC-64, ORC-77, SVC-37: the service goes, one run's process ends meanwhile; started again, it
    answers on the socket of the run still going, in the same directory, and closes the other's."""
    import subprocess
    first = Daemon(home)
    living, dying = subprocess.Popen(["sleep", "300"]), subprocess.Popen(["sleep", "300"])
    try:
        driver = first.driver()
        driver.open_run("aaa111", living.pid, run_env(), starter=STARTER)
        driver.open_run("bbb222", dying.pid, run_env(), starter=STARTER)
        driver.open_run("ccc333", living.pid, run_env(), starter=STARTER)  # open, its socket never served
        kept = Path(driver.delegation_serve(run="aaa111")["dir"])
        lost = Path(driver.delegation_serve(run="bbb222")["dir"])
        first.stop(close=False)
        dying.kill()
        dying.wait()
        again = Daemon(home)
        try:
            assert container(kept / delegation.SOCKET, {"op": "group", "args": {}})[0]["ok"]["group"] == "work"
            assert not lost.exists() and sorted(again.svc.runs) == ["aaa111", "ccc333"]
            assert "ccc333" not in again.svc.orchestrators
        finally:
            again.stop()
    finally:
        living.kill()
        living.wait()


@pytest.mark.parametrize("shape", ["a link", "not yours"])
def test_a_directory_that_is_a_link_or_not_yours_stops_it_naming_sudo_rm(home, monkeypatch, shape):
    """SEC-59."""
    folder = home / ".local/state/claude-sandbox/delegation"
    if shape == "a link":
        (home / "elsewhere").mkdir()
        folder.symlink_to(home / "elsewhere")
    else:
        folder.mkdir()
        real = os.lstat

        def lstat(path, *a, **k):
            st = real(path, *a, **k)
            if str(path) == str(folder):
                return os.stat_result((st.st_mode, st.st_ino, st.st_dev, st.st_nlink, os.getuid() + 1, *st[5:]))
            return st
        monkeypatch.setattr(main.os, "lstat", lstat)
    svc = main.service(Held())
    with pytest.raises(main.Refused, match=f"sudo rm -r {folder}"):
        svc.start({"HOME": str(home), "PATH": os.environ["PATH"]})
    assert not [p for p in home.rglob("*") if p.is_socket()]


def test_it_takes_no_arguments(capsys):
    assert main.main(["--root", "/x"]) == 2
    assert "takes no arguments" in capsys.readouterr().err


def test_it_is_started_in_the_checkouts_environment_by_its_launcher():
    launcher = main.Path(main.__file__).parent / "serve.sh"
    assert os.access(launcher, os.X_OK) and "drivers/orchestrator/main.py" in launcher.read_text()
    assert "--root" not in launcher.read_text()  # its directory is HOME's (ORC-59)
    # Its manifest declares the unit that runs it, a user unit (ORC-76).
    manifest = json.loads((main.Path(main.__file__).parent / "driver.json").read_text())
    assert [(u["name"], u["command"]) for u in manifest["units"]] == [("claude-sandbox-orchestrator.service", "serve.sh")]


def test_a_wait_whose_caller_hung_up_does_not_take_the_change_from_the_next_wait(quick, home):
    """ORC-108: a wait_sessions call the agent gave up on (interrupted, timed out) leaves its
    request open on the socket. A change that request then sees must still answer the agent's next
    wait, not be marked seen for an answer no one reads."""
    import socket
    held = Held()
    held.add("s1", "111111", status="working", events=3)
    daemon = Daemon(home, held)
    try:
        daemon.driver().open_run("abc123", os.getpid(), run_env(), starter=STARTER)
        path = Path(daemon.driver().delegation_serve(run="abc123")["dir"]) / delegation.SOCKET
        container(path, {"op": "wait_sessions", "args": {"timeout": 0}})  # what it has seen so far
        gone = socket.socket(socket.AF_UNIX)
        gone.connect(str(path))
        gone.sendall(json.dumps({"v": 1, "op": "hello", "args": {}}).encode() + b"\n")
        gone.sendall(json.dumps({"v": 1, "op": "wait_sessions", "args": {"timeout": 30}}).encode() + b"\n")
        time.sleep(0.2)
        gone.close()  # the agent gave up on that call
        held.sessions["s1"].update(status="question", events=4)  # the session asks, nobody waiting
        time.sleep(0.3)
        began = time.monotonic()
        [answer] = container(path, {"op": "wait_sessions", "args": {"timeout": 2}})
        assert [c["id"] for c in answer["ok"]] == ["s1"], "the change went to the wait nobody reads"
        assert time.monotonic() - began < 1
    finally:
        daemon.stop()


def test_a_wait_whose_asker_is_gone_ends_unanswered_and_keeps_its_changes_for_the_next(orch, quick):
    """ORC-108."""
    orch.held.add("s1", "111111", status="working", events=3)
    settled(orch)
    orch.held.sessions["s1"].update(status="idle", events=4)
    began = time.monotonic()
    assert orch.handle("wait", {"timeout": 30}, gone=lambda: True) == []
    assert time.monotonic() - began < 1
    assert [c["id"] for c in ask(orch, "wait", timeout=0)] == ["s1"]


def test_a_connection_past_descriptor_1024_is_not_taken_for_hung_up():
    """A daemon with many connections: select() cannot look at a descriptor past 1024, poll() can."""
    import fcntl
    import resource
    import socket
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    if hard != resource.RLIM_INFINITY and hard <= 1100:
        pytest.skip("this process may not open a descriptor past 1024")
    resource.setrlimit(resource.RLIMIT_NOFILE, (max(soft, 1100), hard))
    try:
        a, b = socket.socketpair(socket.AF_UNIX)
        high = socket.socket(fileno=fcntl.fcntl(a.fileno(), fcntl.F_DUPFD, 1050))
        a.close()
        try:
            assert high.fileno() >= 1024 and not main.hung_up(high)
            b.close()
            assert main.hung_up(high)
        finally:
            high.close()
    finally:
        resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))


def test_a_connection_is_hung_up_once_its_other_end_closed_it():
    import socket
    a, b = socket.socketpair(socket.AF_UNIX)
    assert not main.hung_up(a)
    b.close()
    assert main.hung_up(a)
    a.close()


# --- its integration branches (ORC-180..ORC-192) -----------------------------------------------------------

class Provided:
    """The driver interface's views as views.provided asks it: each answer as a test has it (an
    exception raised); what it was asked."""

    def __init__(self, answer=None):
        self.asked, self.answer = [], answer

    def provided(self, project, name, arg):
        self.asked.append((project, name, arg))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


@pytest.fixture
def acting(orch, tmp_path):
    """orch, its run's own branch lead/20261210-abc123 as the sandbox kept it; project app with a repo;
    `.forge` the driver interface's views.provided."""
    (tmp_path / "projects/app.json").write_text(json.dumps({"group": "work", "repo": "https://github.com/o/app"}))
    orch.branch_name = "lead/20261210-abc123"
    orch.forge = Provided()
    orch.polling = lambda env: orch.forge
    return orch


def test_create_branch_asks_for_the_forge_operation_with_its_integration_branch(acting):
    """ORC-180, ORC-181, ORC-183: the branch its run's own branch is named, asked of forge.create-branch
    on the project through the driver interface, naming no plugin."""
    acting.forge.answer = {"created": True, "message": "created\nat main's head"}
    assert ask(acting, "branch", project="app") == {"project": "app", "branch": "lead/20261210-abc123", "created": True,
                                                    "message": "created at main's head"}  # one line
    assert acting.forge.asked == [("app", "forge.create-branch", {"name": "lead/20261210-abc123"})]


def test_create_branch_answered_created_false_says_it_existed_already(acting):
    """ORC-182."""
    acting.forge.answer = {"created": False, "message": "it is there"}
    said = ask(acting, "branch", project="app")
    assert said["created"] is False and "already" in said["message"] and "it is there" in said["message"]


def test_merge_asks_for_the_forge_operation_into_its_integration_branch(acting):
    """ORC-186, ORC-190: the base is its run's record's, never the socket's."""
    acting.forge.answer = {"merge_commit": "d" * 40, "message": "merged"}
    assert ask(acting, "merge", project="app", number=5) == {"project": "app", "number": 5, "base": "lead/20261210-abc123",
                                                             "merge_commit": "d" * 40, "message": "merged"}
    assert acting.forge.asked == [("app", "forge.merge", {"number": 5, "base": "lead/20261210-abc123"})]


@pytest.mark.parametrize("answer, kind, match", [
    (views.ProviderFailed("Plugin 'hub' failed forge.merge: it is a draft\nand red"), "failed",
     "^Plugin 'hub' failed forge.merge: it is a draft and red$"),
    (views.NotProvided("No plugin enabled for project 'app' provides forge.merge."), "refused", "provides"),
    (views.Refused("Plugin 'hub' is not enabled for project 'app'."), "refused", "is not enabled"),
    (views.Failed("no polling service answers"), "failed", "the polling service: no polling service answers"),
])
def test_what_the_provider_or_the_driver_interface_refuses_is_a_refusal_in_one_line(acting, answer, kind, match):
    """ORC-184, ORC-189."""
    acting.forge.answer = answer
    for op, args in (("branch", {}), ("merge", {"number": 5})):
        refused(acting, op, kind, match, project="app", **args)


def test_create_branch_and_merge_outside_its_group_or_without_a_repo_ask_nothing(acting, tmp_path):
    """ORC-181, ORC-184, ORC-186: a project of its group alone, and one with a repo."""
    refused(acting, "branch", "refused", "not a project of the group", project="blog")
    refused(acting, "merge", "refused", "not a project of the group", project="blog", number=5)
    refused(acting, "branch", "refused", "has no repo", project="api")
    refused(acting, "merge", "refused", "has no repo", project="api", number=5)
    assert acting.forge.asked == []


def test_without_its_runs_branch_it_knows_no_integration_branch_and_asks_nothing(acting):
    acting.branch_name = ""
    refused(acting, "branch", "failed", "integration branch", project="app")
    assert acting.forge.asked == []


def test_a_run_started_on_a_project_integrates_there_on_its_run_branch_and_elsewhere_on_its_own(acting, tmp_path):
    """ORC-180 (ORC-231): started on app on feature/x (RUN_BRANCH), its own branch kept as lead/20261210-abc123:
    app's integration branch is feature/x, api's its own; with none kept, api's is refused, asking nothing."""
    (tmp_path / "projects/api.json").write_text(json.dumps({"group": "work", "repo": "https://github.com/o/api"}))
    acting.branch_name, acting.started_on, acting.own_branch = "feature/x", "app", "lead/20261210-abc123"
    acting.forge.answer = {"created": True, "message": "ok"}
    assert ask(acting, "branch", project="app")["branch"] == "feature/x"
    assert ask(acting, "branch", project="api")["branch"] == "lead/20261210-abc123"
    acting.own_branch = ""
    refused(acting, "branch", "failed", "integration branch", project="api")
    assert [a[2]["name"] for a in acting.forge.asked] == ["feature/x", "lead/20261210-abc123"]


@pytest.mark.parametrize("op, args, status", [("send", {"text": "hi"}, "working"), ("resume", {}, "starting")])
def test_the_status_after_its_own_action_is_no_change_but_the_next_is(orch, quick, op, args, status):
    """ORC-217: send_message's working, resume_session's starting are taken as seen; idle after is a change."""
    orch.held.add("s1", "111111", status="idle", exit=None if op == "send" else 0)
    settled(orch)
    sid = ask(orch, op, id="s1", **args)["id"]
    orch.held.sessions[sid].update(status=status, exit=None)
    assert ask(orch, "wait", timeout=1) == []
    orch.held.sessions[sid]["status"] = "idle"
    assert [e["status"] for e in ask(orch, "wait", timeout=1)] == ["idle"]


# --- kept runs it started (ORC-267, ORC-268, ORC-65) ------------------------------------------------------

def test_list_returns_a_kept_run_it_started_by_its_run_id_marked_deleted(orch):
    """ORC-267: a kept run (its record marked deleted, no session listed) whose record names its run
    as parent is listed by its run id, ended, `"deleted": true`; another's, a live one's and an
    unmarked one's are not."""
    keep_record(orch, "777777", project="app", role="coder", parent="abc123", deleted=True)
    keep_record(orch, "888888", project="app", role="coder", parent="ffffff", deleted=True)
    keep_record(orch, "999999", project="app", role="coder", parent="abc123")
    keep_record(orch, "111111", project="app", role="coder", parent="abc123", deleted=True)
    orch.held.add("s1", "111111", exit=0)
    assert ask(orch, "list") == [orch.view(orch.held.sessions["s1"]),
                                 {"id": "777777", "run_id": "777777", "project": "app", "role": "coder", "status": "ended",
                                  "title": "", "said": "", "started": None, "exit": None, "deleted": True}]


def test_resume_of_a_kept_run_it_started_resumes_it_with_its_role_on_its_branch(orch):
    """ORC-268: resume_session by a kept run's id resumes it as a new session, as its kept role, its
    parent this orchestrator's run, on the branch it works on where that is not its own."""
    keep_record(orch, "777777", project="app", role="coder", parent="abc123", deleted=True,
                branch="claude-code/20261220-777777", works_on="fix/x")
    view = ask(orch, "resume", id="777777")
    assert view["run_id"] == "777777" and view["status"] == "starting"
    [(_, project, kind, run_id, kw)] = orch.held.asked
    assert (project, kind, run_id, kw["role"], kw["parent"], kw["branch"]) == ("app", "resume", "777777", "coder", "abc123", "fix/x")


def test_resume_of_a_kept_run_on_its_own_branch_names_no_branch(orch):
    keep_record(orch, "777777", project="app", role="coder", parent="abc123", deleted=True,
                branch="claude-code/20261220-777777", works_on="claude-code/20261220-777777")
    ask(orch, "resume", id="777777")
    assert orch.held.asked[0][4]["branch"] == ""


def test_resume_of_a_kept_run_another_orchestrator_started_is_refused(orch):
    """ORC-65: refused as unknown, nothing started."""
    keep_record(orch, "888888", project="app", role="coder", parent="ffffff", deleted=True)
    refused(orch, "resume", "not_found", "no session '888888'", id="888888")
    assert orch.held.asked == []


def test_resume_of_a_kept_run_beyond_its_limit_is_refused(orch):
    """ORC-65: maxSessions holds for a kept run's resume too."""
    keep_record(orch, "777777", project="app", role="coder", parent="abc123", deleted=True)
    orch.held.add("s1", "111111")
    orch.held.add("s2", "222222")
    refused(orch, "resume", "refused", "the most it may have at once", id="777777")


def test_a_sessions_view_keeps_its_title_and_last_words_as_short_as_before(orch):
    """The daemon lists a session's whole first and last message (for the dashboard, WEB-322); an
    orchestrator is shown its title's first 140 characters and the last 400 of what it said."""
    s = orch.held.add("s1", "111111")
    s.update(title="t" * 300, said="a" * 300 + "b" * 400)
    [view] = ask(orch, "list")
    assert (view["title"], view["said"]) == ("t" * 140, "b" * 400)


# --- event triggers (ORC-269..ORC-276, ORC-283) -------------------------------------------------------

PASSED = "github.pr.ci-passed"


def ev(name=PASSED, branch="fix/x", **fields):
    return {"name": name, "branch": branch, "fields": {"number": 7, "head": "c0ffee", **fields}}


@pytest.fixture
def trig(orch):
    """A Triggers on the orchestrator's held sessions and polling service, not started: its looks and
    deliveries asked by the test. `trig.roles(roles)` writes roles.json."""
    t = main.Triggers(orch.held, orch.env, polling=lambda env: orch.polling_)
    t.roles = lambda roles: (Path(orch.env["SANDBOX_SETTINGS_DIR"]) / "roles.json").write_text(json.dumps(roles))
    t.record = lambda run_id: json.loads((Path(orch.env["HOME"]) / f".local/state/claude-sandbox/runs/{run_id}.json").read_text())
    t.keep = lambda run_id, **rec: keep_record(orch, run_id, **rec)
    yield t
    t.stop()


def prompts(held):
    return [(a[1], a[2]) for a in held.asked if a[0] == "prompt"]


def test_filled_fills_each_placeholder_once_as_tagged_data_and_ends_with_the_note():
    """ORC-273, ORC-283: fields, {branch} from the event's branch where no field is named so, values bare
    of control characters, < and >, cut to 200; an unknown placeholder and a {…} in a value stay."""
    text = main.filled("A {number} {branch} {title} {nope}", ev(title="x{head}<b>\n\x85" + "y" * 300))
    first, *rest = text.split("\n")
    assert first == "A <event-data>7</event-data> <event-data>fix/x</event-data> <event-data>x{head}b" + \
        "y" * 192 + "</event-data> {nope}"
    assert rest[-1] == main.NOTE and "<event-data>" in main.NOTE and "instructions" in main.NOTE
    field = {"name": PASSED, "branch": "b", "fields": {"branch": "f"}}
    assert main.filled("A {branch}", field).split("\n")[0] == "A <event-data>f</event-data>"
    assert main.filled("As {nope} written", ev()) == "As {nope} written"


def test_role_triggers_takes_the_good_entries_and_warns_of_the_others_by_index(caplog):
    """ORC-269, ORC-275."""
    good = {"event": PASSED, "message": "m"}
    roles = {"coder": {"triggers": [good, {"event": PASSED}, "x", {"event": PASSED, "message": ""},
                                    {**good, "more": 1}, good]},
             "reviewer": {"triggers": good}, "plain": {}}
    assert main.role_triggers(roles, "coder") == [good, good]
    assert "role coder: its triggers' entries 1, 2, 3, 4 are not" in caplog.text
    assert main.role_triggers(roles, "reviewer") == [] and "role reviewer: its triggers is not a list" in caplog.text
    assert main.role_triggers(roles, "plain") == [] and main.role_triggers(roles, "") == []


def test_a_live_sessions_triggers_are_taken_at_its_start_and_kept_in_its_runs_record(trig, orch):
    """ORC-270: taken from the role when the session is first seen live, kept for that session in the
    record; an edit of the role changes them only for a session started after it."""
    trig.roles({"coder": {"triggers": [{"event": PASSED, "message": "before"}]}})
    trig.keep("111111", works_on="fix/x")
    orch.held.add("s1", "111111", parent="")
    trig.look()
    assert trig.record("111111")["triggers"] == {"session": "s1", "list": [{"event": PASSED, "message": "before"}]}
    trig.roles({"coder": {"triggers": [{"event": PASSED, "message": "after"}]}})
    assert trig.triggers(orch.held.sessions["s1"]) == [{"event": PASSED, "message": "before"}]
    orch.held.sessions["s1"]["exit"] = 0
    orch.held.add("s2", "111111", parent="")  # resumed: a new session of the run
    assert trig.triggers(orch.held.sessions["s2"]) == [{"event": PASSED, "message": "after"}]


def test_a_run_without_a_record_has_no_triggers_yet(trig, orch):
    trig.roles({"coder": {"triggers": [{"event": PASSED, "message": "m"}]}})
    orch.held.add("s1", "111111", parent="")
    assert trig.triggers(orch.held.sessions["s1"]) == []


def test_it_wants_the_projects_of_live_sessions_with_triggers_naming_no_interval_and_no_longer_after(trig, orch):
    """ORC-271, ORC-111: app (a live session with triggers) wanted with no plugin, source or interval;
    api (a session without) not; once the session ended, nothing."""
    trig.roles({"coder": {"triggers": [{"event": PASSED, "message": "m"}]}, "plain": {}})
    trig.keep("111111", works_on="fix/x")
    trig.keep("222222", works_on="fix/x")
    orch.held.add("s1", "111111", project="app")
    orch.held.add("s2", "222222", project="api", role="plain")
    trig.look()
    assert orch.polling_.open() == [[("app", None, None, None)]]
    orch.held.sessions["s1"]["exit"] = 0
    trig.look()
    assert orch.polling_.open() == []


def test_an_event_goes_to_the_live_sessions_on_its_branch_each_time_in_the_order_of_their_triggers(trig, orch):
    """ORC-272, ORC-276: each matching trigger's message, in order, through held.prompt, every time the
    event comes, nothing of it kept in the record; a session on another branch, of another project or
    with no trigger for the name gets nothing."""
    trig.roles({"coder": {"triggers": [{"event": PASSED, "message": "one {head}"}, {"event": "x", "message": "no"},
                                       {"event": PASSED, "message": "two"}]}})
    for run_id, branch, project in (("111111", "fix/x", "app"), ("222222", "fix/y", "app"), ("333333", "fix/x", "api")):
        trig.keep(run_id, works_on=branch)
        orch.held.add(f"s{run_id[0]}", run_id, project=project)
    trig.look()
    before = trig.record("111111")
    trig.deliver("app", ev())
    trig.deliver("app", ev("GITHUB.PR.CI-PASSED"))
    assert prompts(orch.held) == [("s1", f"one <event-data>c0ffee</event-data>\n\n{main.NOTE}"), ("s1", "two")]
    trig.deliver("app", ev())  # the same event again (CI passing again on one head) is sent again
    trig.deliver("app", {"name": PASSED, "branch": "fix/x", "fields": {}})  # no head nor number (PLG-69)
    assert len(prompts(orch.held)) == 6 and trig.record("111111") == before


def test_an_ended_sessions_event_is_logged_and_nothing_else(trig, orch, caplog):
    """ORC-274: nothing sent, its record unchanged, a log line with its id, the name and the branch,
    not the message."""
    trig.roles({"coder": {"triggers": [{"event": PASSED, "message": "secret text"}]}})
    trig.keep("111111", works_on="fix/x")
    orch.held.add("s1", "111111")
    trig.look()
    orch.held.sessions["s1"]["exit"] = 0
    before = trig.record("111111")
    trig.deliver("app", ev())
    assert prompts(orch.held) == [] and trig.record("111111") == before
    assert f"session s1 has ended: event {PASSED} on branch fix/x" in caplog.text and "secret text" not in caplog.text


def test_the_polling_services_events_reach_the_sessions(trig, orch):
    """ORC-272: an event pushed on the subscription is delivered by the started Triggers."""
    trig.roles({"coder": {"triggers": [{"event": PASSED, "message": "pushed"}]}})
    trig.keep("111111", works_on="fix/x")
    orch.held.add("s1", "111111")
    trig.start()
    for _ in range(200):
        if orch.polling_.open():
            break
        time.sleep(0.01)
    [h] = [h for h in orch.polling_.held if not h.closed]
    h.pushes.put({"project": "app", "events": [ev()]})
    for _ in range(200):
        if prompts(orch.held):
            break
        time.sleep(0.01)
    assert prompts(orch.held) == [("s1", "pushed")]


# --- a session's branches: its own and its target (ORC-284, SET-88) --------------------------------

def default_view(*marked, others=("dev",)):
    """A project's view whose `branches` mark `marked` as the repo's default branch (ORC-284)."""
    return {"lists": [], "described": True,
            "branches": [{"branch": b} for b in others] + [{"branch": b, "default": True} for b in marked]}


def test_an_event_on_a_sessions_named_target_reaches_it_and_not_a_session_of_another_target(trig, orch):
    """ORC-284, ORC-272: `"target"` of the record is one of the session's branches, beside its own."""
    trig.roles({"coder": {"triggers": [{"event": PASSED, "message": "m"}]}})
    trig.keep("111111", works_on="fix/x", target="integ/a")
    trig.keep("222222", works_on="fix/y", target="integ/b")
    orch.held.add("s1", "111111")
    orch.held.add("s2", "222222")
    trig.look()
    trig.deliver("app", ev(branch="integ/a"))
    trig.deliver("app", ev(branch="fix/x"))
    assert prompts(orch.held) == [("s1", "m"), ("s1", "m")]


@pytest.mark.parametrize("marked, branches", [(("main",), {"fix/x", "main"}), ((), {"fix/x"}),
                                              (("main", "trunk"), {"fix/x"})])
def test_the_default_branch_mark_is_the_one_branch_the_view_marks_default(trig, orch, marked, branches):
    """ORC-284: `"target_default"` resolves through the view's `branches`; none or two marked: its own alone."""
    orch.polling_.set("app", default_view(*marked))
    trig.roles({"coder": {"triggers": [{"event": PASSED, "message": "m"}]}})
    trig.keep("111111", works_on="fix/x", target_default=True)
    orch.held.add("s1", "111111")
    trig.look()
    assert trig.branches("app", trig.record("111111"), {}) == branches


def test_a_record_of_no_target_and_no_view_leave_the_own_branch_alone(trig, orch):
    """ORC-284: a record created before SET-88; a default-branch mark with no view sent yet."""
    assert trig.branches("app", {"works_on": "fix/x"}, {}) == {"fix/x"}
    assert trig.branches("app", {"works_on": "fix/x", "target_default": True}, {}) == {"fix/x"}
    assert trig.branches("app", None, {"branch": "fix/m"}) == {"fix/m"}


def test_the_default_branch_is_kept_when_the_connection_is_made_anew(trig, orch):
    """ORC-284: the view as last sent outlives a new connection (a project no longer wanted) that
    cannot reach the polling service."""
    orch.polling_.set("app", default_view("main"))
    trig.roles({"coder": {"triggers": [{"event": PASSED, "message": "m"}]}})
    trig.keep("111111", works_on="fix/x", target_default=True)
    trig.keep("222222", works_on="fix/y")
    orch.held.add("s1", "111111")
    orch.held.add("s2", "222222", project="api")
    trig.look()
    assert trig.default_branch("app") == "main"
    orch.held.sessions["s2"]["exit"] = 0
    orch.polling_.down = True
    trig.look()
    assert trig.default_branch("app") == "main"


def test_where_its_own_branch_is_its_target_each_message_goes_once_and_the_run_is_told(trig, orch):
    """ORC-272: once per trigger, also where both branches are one; `sent` is told the run (ORC-285)."""
    told = []
    trig.sent = told.append
    trig.roles({"coder": {"triggers": [{"event": PASSED, "message": "one"}, {"event": PASSED, "message": "two"}]}})
    trig.keep("111111", works_on="integ/a", target="integ/a")
    orch.held.add("s1", "111111")
    trig.look()
    trig.deliver("app", ev(branch="integ/a"))
    trig.deliver("app", ev("other", branch="integ/a"))
    assert prompts(orch.held) == [("s1", "one"), ("s1", "two")] and told == ["111111"]


def test_an_ended_sessions_event_on_its_target_is_logged_and_nothing_else(trig, orch, caplog):
    """ORC-274, ORC-284."""
    trig.roles({"coder": {"triggers": [{"event": PASSED, "message": "secret text"}]}})
    trig.keep("111111", works_on="fix/x", target="integ/a")
    orch.held.add("s1", "111111")
    trig.look()
    orch.held.sessions["s1"]["exit"] = 0
    trig.deliver("app", ev(branch="integ/a"))
    assert prompts(orch.held) == []
    assert f"session s1 has ended: event {PASSED} on branch integ/a" in caplog.text and "secret text" not in caplog.text


def test_an_orchestrators_session_is_matched_on_its_own_branches_never_its_sessions(trig, orch):
    """ORC-284: the lead's session (on integ/l) gets nothing for an event on fix/c, its coder's branch."""
    trig.roles({"lead": {"triggers": [{"event": PASSED, "message": "lead"}]},
                "coder": {"triggers": [{"event": PASSED, "message": "coder"}]}})
    trig.keep("abc123", works_on="integ/l", target_default=True)
    trig.keep("111111", works_on="fix/c", target="integ/l", parent="abc123")
    orch.held.add("s0", "abc123", parent="", role="lead")
    orch.held.add("s1", "111111")
    trig.look()
    trig.deliver("app", ev(branch="fix/c"))
    assert prompts(orch.held) == [("s1", "coder")]


# --- a triggered message ends the orchestrator's open wait (ORC-285) --------------------------------

def test_end_wait_answers_the_open_wait_with_an_empty_list_and_leaves_its_changes_to_the_next(orch, quick):
    """ORC-285, ORC-98: answered [] at once; a change meanwhile is answered by the next wait."""
    orch.held.add("s1", "111111", events=1)
    settled(orch)
    answers = []
    waiting = threading.Thread(target=lambda: answers.append(ask(orch, "wait", timeout=30)))
    waiting.start()
    time.sleep(0.2)
    orch.held.sessions["s1"].update(status="idle", events=2)
    began = time.monotonic()
    orch.end_wait()
    waiting.join(5)
    assert answers == [[]] and time.monotonic() - began < 1
    assert [c["id"] for c in ask(orch, "wait", timeout=0)] == ["s1"]


def test_a_triggered_message_to_an_orchestrators_run_ends_its_wait(orch, quick):
    """ORC-285: the Delegation ends the wait of the orchestrator of the run told, not another's."""
    svc = main.Delegation(held=orch.held)
    other = main.Orchestrator(orch.held, run_id="def456", group="work", role="lead", env=orch.env)
    svc.orchestrators.update({"abc123-0f0f0f0f": orch, "def456": other})
    ended = []
    orch.end_wait, other.end_wait = (lambda: ended.append("abc123")), (lambda: ended.append("def456"))
    svc.triggered("abc123")
    svc.triggered("111111")
    assert ended == ["abc123"]
