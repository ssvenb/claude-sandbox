"""drivers/orchestrator/main.py: the user's orchestrator service, opening and closing each orchestrator
run's requests, and the delegation contract they follow, every request checked against the run's
project group, its role, its limit and the sessions it started."""
import json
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
def orch(tmp_path, monkeypatch):
    monkeypatch.setenv("SANDBOX_SETTINGS_DIR", str(tmp_path))  # the driver's own, by which it asks for the settings (USR-19)
    (tmp_path / "projects").mkdir()
    for name, group in (("app", "work"), ("api", "work"), ("blog", "home")):
        (tmp_path / f"projects/{name}.json").write_text(json.dumps({"group": group}))
    (tmp_path / "roles.json").write_text(json.dumps({"lead": {}, "coder": {"description": "Codes"}, "reviewer": {}}))
    env = {"SANDBOX_SETTINGS_DIR": str(tmp_path), "HOME": str(tmp_path / "home"),  # projects/ and roles.json (SET-31)
           "RUN_ID": "abc123"}
    held = Held()
    polling = Polling()  # each project's view, as a test has the polling service compose it
    asked = []
    orch = main.Orchestrator(held, run_id="abc123", group="work", role="lead", max_sessions=2, env=env,
                             polling=lambda env: asked.append(env) or polling)
    orch.polling_, orch.polling_asked = polling, asked
    return orch



def test_USR_19_the_settings_are_asked_for_with_the_drivers_own_environment_whatever_the_runs_starters_is(orch, monkeypatch, tmp_path):
    """The starter's may have another HOME, whose token proves nothing to this one's services; what the sessions run with stays the starter's."""
    asked = []
    monkeypatch.setattr(main.settings, "Settings", lambda env, made=main.settings.Settings: asked.append(env) or made(env))
    orch.env = {"HOME": str(tmp_path / "another"), "SANDBOX_SETTINGS_DIR": str(tmp_path / "another/settings")}
    assert orch.group_()["projects"] == ["api", "app"] and [r["name"] for r in orch.group_()["roles"]] == ["coder", "reviewer"]
    with pytest.raises(delegation.Refused, match="has no repo"):
        orch._provided("app", "forge.merge", {})
    orch.start("app", "coder", "x")
    assert orch.held.asked[-1][4]["env"] == orch.env and asked and all(env is None or env["HOME"] != orch.env["HOME"] for env in asked)


TOOL = {method: tool for tool, method in main.TOOLS.items()}  # an Orchestrator's method: its tool (ORC-55)


def ask(orch, op, **args):
    """A request as the run's container sends it (its tool, ORC-216): checked for its shape, then served."""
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
    """ORC-178: before anything starts, whether the service's shape check or the start says it."""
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
    """A wait within AGAIN seconds of the last answer is one the agent sent in the same message: ten times what it is (ORC-112's number is tested on
    its own), so that no machine is too slow to be within it."""
    monkeypatch.setattr(main, "AGAIN", 5.0)


def ago(orch, seconds):
    """The last answer that counts, given that much earlier."""
    at, entries = orch.answered
    orch.answered = at - seconds, entries


def settled(orch):
    """Its sessions as they are now are what the next wait compares with: as when its requests began to be taken."""
    orch.mark(orch.mine())
    return orch


def opens(orch, waiting):
    """The wait that the thread `waiting` asks for, open: whatever is asked next comes after it."""
    before = orch.waiting
    waiting.start()
    assert until(lambda: orch.waiting is not before), "the wait was never opened"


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


def test_a_change_since_its_requests_are_taken_answers_the_first_wait(orch, quick):
    """ORC-99: before the first answer, since the run's requests are taken (a session started since counts)."""
    orch.held.add("s1", "111111")
    orch.held.add("s0", "000000", parent="ffffff")  # not its own
    fresh = main.Orchestrator(orch.held, run_id="abc123", group="work", role="lead", env=orch.env, polling=lambda e: Polling())
    assert ask(fresh, "wait", timeout=0) == []
    orch.held.add("s2", "222222", status="starting")
    assert [c["id"] for c in ask(fresh, "wait", timeout=0)] == ["s2"]


def test_one_that_ended_is_a_change_too(orch, quick):
    """ORC-97."""
    orch.held.add("s1", "111111", status="working", events=2)
    settled(orch)
    orch.held.sessions["s1"].update(exit=0)
    [changed] = ask(orch, "wait", timeout=0)
    assert changed["status"] == "ended" and changed["next"] == 2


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
    opens(orch, first)
    began = time.monotonic()
    second = threading.Thread(target=lambda: answers.append(("second", ask(orch, "wait", timeout=30), time.monotonic())))
    second.start()
    first.join(5)
    assert answers and answers[0][0] == "first" and answers[0][1] == [] and answers[0][2] - began < 1
    orch.held.sessions["s1"].update(status="idle", events=2)
    second.join(5)
    assert [(who, [c["id"] for c in said]) for who, said, _ in answers] == [("first", []), ("second", ["s1"])]


def test_the_window_of_a_wait_of_the_same_message_is_half_a_second():
    """ORC-112."""
    assert main.AGAIN == 0.5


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


def test_the_half_second_counts_from_the_last_real_answer_not_from_one_given_again(orch, same_message):
    """ORC-113: however many waits answered again since, one sent more than 0.5 s after the last
    answer that told a change or the timeout's end blocks."""
    orch.held.add("s1", "111111", events=1)
    settled(orch)
    orch.held.sessions["s1"].update(status="idle", events=2)
    assert [c["id"] for c in ask(orch, "wait", timeout=0)] == ["s1"]
    ago(orch, 2)
    assert [c["id"] for c in ask(orch, "wait", timeout=30)] == ["s1"]  # answered again: the window stays
    ago(orch, 3.5)  # 5.5 s after the real answer, 3.5 s after the one given again
    began = time.monotonic()
    assert ask(orch, "wait", timeout=1) == []
    assert time.monotonic() - began >= 1


def test_the_half_second_does_not_count_from_the_answer_to_a_replaced_wait(orch, same_message):
    """ORC-113: a wait a newer one replaced answers [], which is not an answer to answer again."""
    orch.held.add("s1", "111111", events=1)
    settled(orch)
    first = threading.Thread(target=lambda: ask(orch, "wait", timeout=30))
    opens(orch, first)
    answers = []
    second = threading.Thread(target=lambda: answers.append(ask(orch, "wait", timeout=1)))
    second.start()
    first.join(5)
    assert orch.answered is None  # the replaced one's [] is not an answer to give again
    second.join(5)
    assert answers == [[]] and orch.answered is not None


def test_a_wait_replaced_while_it_answers_a_change_leaves_the_newer_waits_answer_the_last(orch, same_message, monkeypatch):
    """ORC-113: a wait that a newer one replaced in the middle of a look, and that answers the change
    it saw there, does not become the answer the 0.5 s count from: the newer wait's answer does."""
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
    opens(orch, second)  # replacing the first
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



# --- the driver on the delegation service (ORC-295, ORC-298..ORC-300) ----------------------------------

class Service:
    """The delegation service as the driver reaches it: `.say(event)` on the stream open now, `.end()` that
    stream; `.answers` what it answered, by request; `.refuse` the errors the next connections get."""

    def __init__(self, *runs):
        self.runs, self.answers, self.refuse, self.streams = list(runs), {}, [], []
        self.answered = threading.Condition()

    def requests(self):
        if self.refuse:
            raise self.refuse.pop(0)
        said = queue.Queue()
        said.put({"ok": {"runs": list(self.runs)}})

        class Stream:
            def __iter__(self):
                while (one := said.get()) is not None:
                    yield one

            def close(self):
                said.put(None)
        self.streams.append(said)
        return Stream()

    def say(self, **event):
        self.streams[-1].put({"event": event})

    def ask(self, id, op, /, run="abc123-0f0f0f0f", **args):
        self.say(request={"id": id, "run": run, "op": op, "args": delegation.check(op, args)})

    def end(self):
        self.streams[-1].put(None)

    def answer(self, request, answer):
        with self.answered:
            self.answers[request] = answer
            self.answered.notify_all()

    def said(self, request, within=5):
        with self.answered:
            assert self.answered.wait_for(lambda: request in self.answers, within), f"{request} was never answered"
            return self.answers[request]


STARTER = {"HOME": "/s"}  # a run's starter's environment, as open_run handed it over (ORC-67)


def opened(run="abc123-0f0f0f0f", max_sessions=2, roles=(), **env):
    """A run as the delegation service tells the driver of it."""
    return {"run": run, "env": {"SANDBOX_GROUP": "work", "SANDBOX_ROLE": "lead", "RUN_ID": run.split("-")[0], "HOME": "/h", **env},
            "starter": STARTER, "max_sessions": max_sessions, "roles": list(roles)}


@pytest.fixture
def connected(quick, monkeypatch, tmp_path):
    """`connected(*runs, held=…)`: a Connection serving in a thread, over a stand-in service (.service)."""
    monkeypatch.setattr(main, "AGAIN_IN", 0.05)
    triggers = []

    class Triggers:
        def __init__(self, held, env, sent):
            self.on = None

        def start(self):
            self.on = True
            triggers.append(self)
            return self

        def stop(self):
            self.on = False
    monkeypatch.setattr(main, "Triggers", Triggers)
    made = []

    def go(*runs, held=None, refuse=()):
        c = main.Connection(held or Held(), {"HOME": str(tmp_path)})
        c.service, c.triggers = Service(*runs), triggers
        c.service.refuse = list(refuse)
        c.ended = []
        c.thread = threading.Thread(target=lambda: c.ended.append(c.serve()), daemon=True)
        c.thread.start()
        made.append(c)
        return c
    yield go
    for c in made:
        c.stop()
        c.thread.join(5)


def until(test, within=5):
    end = time.monotonic() + within
    while time.monotonic() < end:
        if test():
            return True
        time.sleep(0.01)
    return False


def test_a_run_is_served_as_it_was_opened(monkeypatch):
    """Its group, role, own branch (RUN_BRANCH, ORC-180) and limits; its sessions run with its starter's
    environment (ORC-67), their parent its RUN_ID, not its id on the services."""
    monkeypatch.delenv(main.environment.ADDRESSES, raising=False)
    orch = main.orchestrator_of(Held(), opened(roles=["coder"], RUN_BRANCH="lead/20261210-abc123"))
    assert (orch.run_id, orch.group, orch.role, orch.max, orch.allowed, orch.env, orch.branch_name) == \
        ("abc123", "work", "lead", 2, ("coder",), STARTER, "lead/20261210-abc123")
    assert main.orchestrator_of(Held(), {**opened("def456"), "env": {}}).run_id == "def456"  # none of its own


def test_ORC_76_SVC_71_a_runs_services_are_asked_where_this_driver_finds_them_not_where_its_starter_did(monkeypatch):
    """Regression: started from run.sh a run has no address of theirs, and `list_sessions` was refused in the driver's container."""
    monkeypatch.setenv(main.environment.ADDRESSES, "sandbox=sandbox:17810")
    for theirs in ({}, {main.environment.ADDRESSES: "sandbox=127.0.0.1:1"}):
        run = {**opened(), "starter": {**STARTER, **theirs}}
        assert main.orchestrator_of(Held(), run).env == {**STARTER, main.environment.ADDRESSES: "sandbox=sandbox:17810"}
    monkeypatch.delenv(main.environment.ADDRESSES)
    assert main.orchestrator_of(Held(), {**opened(), "starter": {**STARTER, main.environment.ADDRESSES: "x"}}).env == STARTER


def test_a_run_started_on_a_project_is_served_with_it_and_its_kept_own_branch(tmp_path):
    """ORC-180 (ORC-231, SET-78): the run's SANDBOX_PROJECT and RUN_BRANCH, and its own branch's name as kept
    with the run in its HOME's runs directory."""
    kept = tmp_path / ".local/state/claude-sandbox/runs/abc123.json"
    kept.parent.mkdir(parents=True)
    kept.write_text(json.dumps({"branch": "lead/20261210-abc123"}))
    orch = main.orchestrator_of(Held(), opened(RUN_BRANCH="feature/x", SANDBOX_PROJECT="app", HOME=str(tmp_path)))
    assert (orch.branch_name, orch.started_on, orch.own_branch) == ("feature/x", "app", "lead/20261210-abc123")


def test_ORC_295_a_request_is_answered_with_its_result_or_its_errors_kind_and_message(connected):
    c = connected(opened())
    c.service.ask("r1", "group")
    assert c.service.said("r1")["ok"]["group"] == "work"
    c.service.ask("r2", "read_session", id="s9")
    assert c.service.said("r2")["error"]["kind"] == "not_found"
    c.service.ask("r3", "group", run="def456")  # its requests taken no longer meanwhile
    assert c.service.said("r3") == {"error": {"kind": "refused", "message": "the run's requests are not taken any more"}}
    c.service.say(open=opened("def456", max_sessions=5))
    c.service.ask("r4", "group", run="def456")
    assert c.service.said("r4")["ok"]["max"] == 5
    c.service.say(close="def456")
    c.service.ask("r5", "group", run="def456")
    assert c.service.said("r5")["error"]["kind"] == "refused"


def test_what_breaks_while_a_request_is_done_is_answered_failed(connected, monkeypatch):
    c = connected(opened())
    monkeypatch.setattr(main.Orchestrator, "group_", lambda self: 1 / 0)
    c.service.ask("r1", "group")
    assert c.service.said("r1")["error"] == {"kind": "failed", "message": "ZeroDivisionError: division by zero"}


def test_ORC_108_a_wait_whose_asker_is_gone_leaves_its_change_to_the_next(connected):
    held = Held()
    held.add("s1", "111111", status="working", events=3)
    c = connected(opened(), held=held)
    c.service.ask("r1", "wait_sessions", timeout=0)
    c.service.said("r1")
    c.service.ask("r2", "wait_sessions", timeout=30)
    time.sleep(0.2)
    c.service.say(gone="r2")
    assert c.service.said("r2") == {"ok": []}
    held.sessions["s1"].update(status="idle", events=4)
    c.service.ask("r3", "wait_sessions", timeout=2)
    assert [s["id"] for s in c.service.said("r3")["ok"]] == ["s1"]


def test_ORC_300_events_are_delivered_while_it_is_connected_alone_and_it_connects_again(connected):
    c = connected(opened(), refuse=[delegation.Error("failed", "it does not answer")] * 2)
    assert until(lambda: len(c.triggers) == 1 and c.triggers[0].on and c.orchestrators)  # connected, and told of its runs
    c.service.ask("r1", "wait_sessions", timeout=60)
    before = c.orchestrators["abc123-0f0f0f0f"]
    c.service.refuse = [delegation.Error("failed", "it restarts")] * 3
    c.service.end()
    assert until(lambda: len(c.triggers) == 2 and c.triggers[1].on) and c.triggers[0].on is False
    assert c.service.said("r1") == {"ok": []}  # ended: the service told its asker that it may have been carried out
    assert c.orchestrators["abc123-0f0f0f0f"] is before  # opened as it was: what it has seen stays


def test_ORC_299_another_driver_connected_ends_it_with_status_1(connected):
    c = connected(refuse=[delegation.Error("conflict", "another orchestrator driver is connected already")])
    c.thread.join(5)
    assert c.ended == [1] and c.triggers == []


def test_stopped_it_ends_with_status_0(connected):
    c = connected(opened())
    assert until(lambda: c.triggers)
    c.stop()
    c.thread.join(5)
    assert c.ended == [0] and c.triggers[0].on is False


def test_it_takes_no_arguments(capsys):
    assert main.main(["--root", "/x"]) == 2
    assert "takes no arguments" in capsys.readouterr().err


def test_STK_06_it_is_connected_from_the_services_first_word_until_the_connection_ends(connected):
    c = connected(opened())
    until(c.connected.is_set)
    c.stop()
    until(lambda: not c.connected.is_set())


def test_a_wait_whose_asker_is_gone_ends_unanswered_and_keeps_its_changes_for_the_next(orch, quick):
    """ORC-108."""
    orch.held.add("s1", "111111", status="working", events=3)
    settled(orch)
    orch.held.sessions["s1"].update(status="idle", events=4)
    began = time.monotonic()
    assert orch.handle("wait", {"timeout": 30}, gone=lambda: True) == []
    assert time.monotonic() - began < 1
    assert [c["id"] for c in ask(orch, "wait", timeout=0)] == ["s1"]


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
    """ORC-186, ORC-190: the base is its run's record's, never the request's."""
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


def test_ORC_270_while_nobody_can_read_the_roles_no_triggers_are_kept_and_the_next_look_takes_them(trig, orch, monkeypatch):
    """USR-19: the user's executor is away: a session is not taken for one without triggers. A roles file that is none is one without any."""
    trig.roles({"coder": {"triggers": [{"event": PASSED, "message": "m"}]}})
    trig.keep("111111", works_on="fix/x")
    orch.held.add("s1", "111111", parent="")

    def away(*_):
        raise main.Die("the user's job executor is not connected")
    with monkeypatch.context() as m:
        m.setattr(main.settings, "read", away)
        with pytest.raises(main.Die):
            trig.look()
    assert "triggers" not in trig.record("111111")
    trig.look()
    assert trig.record("111111")["triggers"]["list"] == [{"event": PASSED, "message": "m"}]
    trig.roles([])
    trig.keep("222222", works_on="fix/x")
    assert trig.triggers(orch.held.add("s2", "222222", parent="")) == []


def test_USR_19_a_session_whose_role_cannot_be_read_now_keeps_no_other_from_its_events(trig, orch, monkeypatch, caplog):
    """ORC-271, ORC-272: the user's executor is away: the first session's triggers are not taken yet; the project of the other, whose record has them, is wanted, and
    the event on both their branch reaches it."""
    trig.roles({"coder": {"triggers": [{"event": PASSED, "message": "m"}]}})
    trig.keep("222222", works_on="fix/x")
    orch.held.add("s2", "222222", parent="", project="app")
    assert trig.triggers(orch.held.sessions["s2"])  # kept in its record
    trig.keep("111111", works_on="fix/x")
    orch.held.sessions = {"s1": orch.held.add("s1", "111111", parent="", project="app"), **orch.held.sessions}  # the first that is looked at
    orch.held.sessions["s1"]["started"] = -1

    def away(*_):
        raise main.Die("the user's job executor is not connected")
    monkeypatch.setattr(main.settings, "read", away)
    with pytest.raises(main.Die, match="is not connected"):  # which the looking says, once
        trig.look()
    assert orch.polling_.open() == [[("app", None, None, None)]]
    trig.deliver("app", ev())
    assert [sid for sid, _ in prompts(orch.held)] == ["s2"]
    assert "session s1" in caplog.text and "is not connected" in caplog.text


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
    opens(orch, waiting)
    orch.held.sessions["s1"].update(status="idle", events=2)
    began = time.monotonic()
    orch.end_wait()
    waiting.join(5)
    assert answers == [[]] and time.monotonic() - began < 1
    assert [c["id"] for c in ask(orch, "wait", timeout=0)] == ["s1"]


def test_a_triggered_message_to_an_orchestrators_run_ends_its_wait(orch, quick):
    """ORC-285: the wait of the orchestrator of the run told ends, not another's."""
    connection = main.Connection(orch.held, {"HOME": "/nowhere"})
    other = main.Orchestrator(orch.held, run_id="def456", group="work", role="lead", env=orch.env)
    connection.orchestrators.update({"abc123-0f0f0f0f": ({}, orch), "def456": ({}, other)})
    ended = []
    orch.end_wait, other.end_wait = (lambda: ended.append("abc123")), (lambda: ended.append("def456"))
    connection.triggered("abc123")
    connection.triggered("111111")
    assert ended == ["abc123"]
