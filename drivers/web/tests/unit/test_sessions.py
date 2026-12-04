"""drivers/web/domain/sessions.py: a session's events, prompts and picks, stop and resume, in-process, its holder stood in for."""
import base64
import json
import queue
import socket
import threading
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from domain import errors, plugins, sessions, state
from infra import paths, processes
from support.web import PNG

ATTACH, CTL = sessions.Session._attach, sessions.Session._ctl  # the real ones, which talk to a holder


class Now:
    """threading.Thread stood in for: runs its target at once."""
    def __init__(self, target, args, daemon):
        self.go = lambda: target(*args)

    def start(self):
        self.go()


@pytest.fixture(autouse=True)
def held(monkeypatch):
    """Sessions held by no holder: what they would start is noted, what they tell it kept (`ctl`)."""
    holds = []
    monkeypatch.setattr(processes, "hold", lambda folder, argv, cwd: holds.append((folder, argv, cwd)))
    monkeypatch.setattr(sessions.Session, "_attach", lambda self, start, tries=100: setattr(self, "pid", 4242))
    monkeypatch.setattr(sessions.Session, "_ctl", lambda self, message: self.__dict__.setdefault("ctl", []).append(message))
    monkeypatch.setattr(state, "sessions", {})
    monkeypatch.setattr(state, "described", {})
    return holds


def sent(s):
    """The commands a session sent its agent, in order."""
    return [json.loads(base64.b64decode(m["in"])) for m in s.__dict__.get("ctl", []) if "in" in m]


def say(s, *events):
    """What the agent's bridge says, each event a line led by RS."""
    s._data(b"".join(sessions.RS + json.dumps(e).encode() + b"\n" for e in events))


def ready(s, **offer):
    say(s, {"type": "ready", "agent": "claude", "sides": True, "model": "fable", **offer})
    return s


def start(*args, **kw):
    return sessions.start("/p", *args, **kw) if args else sessions.start("/p", "run", None, **kw)


def heard(s):
    """A page's queue of the events it is told from now on, and what it has been told so far."""
    q = queue.Queue()
    s.listeners.append(q)
    return lambda: [q.get() for _ in range(q.qsize())]


# ---- started --------------------------------------------------------------------------------------

def test_a_session_runs_under_its_holder_in_a_folder_of_its_own(held):
    s = start(task="first, please")
    assert sessions.RUN_ID.fullmatch(s.run_id) and state.sessions == {s.id: s}
    assert json.loads((s.dir / "meta.json").read_text()) == {"id": s.id, "project": "/p", "kind": "run", "run_id": s.run_id,
                                                             "started": s.started, "role": "", "branch": ""}
    assert held == [(s.dir, processes.command("/p", "run", s.run_id, ""), Path.home())]
    assert (s.status(), s.json()["title"], s.json()["waiting"]) == ("starting", "first, please", 1)  # a task is its first message


@pytest.mark.parametrize("kind, run_id, task, images", [
    ("resume", "0a1b2c", "x", None), ("run", None, 7, None), ("run", None, "  ", None), ("resume", "0a1b2c", None, [{"type": "image/png", "data": PNG}]),
    ("shell", None, None, None), ("resume", None, None, None), ("resume", "x; rm -rf", None, None),
])
def test_a_session_is_a_new_run_with_its_task_or_a_resumed_one(held, kind, run_id, task, images):
    with pytest.raises(ValueError):
        sessions.start("/p", kind, run_id, task, images)
    assert held == [] and state.sessions == {}


def test_a_session_of_only_a_picture_is_named_image(held):
    s = start(images=[{"type": "image/png", "data": PNG}])
    assert s.title == "Image" and s.events[0] == {"type": "user", "id": "u1", "text": "", "images": [{"type": "image/png", "data": PNG}], "queued": True}


def test_a_session_whose_holder_cannot_start_leaves_nothing(monkeypatch):
    def fail(*_):
        raise OSError("no python")
    monkeypatch.setattr(processes, "hold", fail)
    with pytest.raises(OSError):
        start()
    assert list(paths.STATE.iterdir()) == [] and state.sessions == {}


def test_a_run_has_one_live_session(held):
    s = start("resume", "0a1b2c")
    assert start("resume", "0a1b2c") is s and start("resume", "ffffff") is not s and len(held) == 2


def test_a_resumed_run_takes_the_ended_sessions_place_and_what_never_reached_its_agent(held):
    """Its name, the prompts and picks that never reached its agent: one session however often it is resumed."""
    s = start(task="first")
    s.prompt("second")
    s.tell({"type": "model", "id": "opus"})
    s.title = "Fix the board"
    s._end(0)
    again = start("resume", s.run_id)
    assert list(state.sessions) == [again.id] and again.title == "Fix the board" and not s.dir.exists()
    assert [e["text"] for e in again.events if e["type"] == "user"] == ["first", "second"] and again.pending == {"model": {"type": "model", "id": "opus"}}
    ready(again)
    assert sent(again) == [{"type": "model", "id": "opus"}, {"type": "prompt", "text": "first"}, {"type": "prompt", "text": "second"}]


# ---- what its bridge says --------------------------------------------------------------------------

def test_boot_output_is_one_growing_entry_of_its_last_lines():
    s = start()
    s._data(b"\x1b[1mBuilding\x1b[0m\nStep 1/2\rStep 2/2\r\n\n\x1b]8;;x\x07link\x1b]8;;\x07\nhalf a li")
    assert s.events == [{"type": "boot", "text": "Building\nStep 2/2\nlink"}]
    s._data(b"ne\n" + b"".join(b"line %d\n" % i for i in range(sessions.BOOT_LINES)))
    [boot] = s.events
    assert boot["text"].startswith("line 0\n") and len(boot["text"].splitlines()) == sessions.BOOT_LINES
    say(s, {"type": "notice", "text": "Cloned"})
    s._data(b"more\n")
    assert [e["type"] for e in s.events] == ["boot", "notice", "boot"] and s.events[-1]["text"] == "more"


def test_a_line_that_is_not_an_event_of_the_bridge_is_dropped():
    s = start()
    s._data(sessions.RS + b"not json\n" + sessions.RS + b"[1]\n" + sessions.RS + b'{"type": 1}\n')
    assert s.events == [] and s.offset == 3 + len(b"not json[1]") + len(b'{"type": 1}') + 3


def test_once_ready_the_picks_then_the_prompts_typed_meanwhile_reach_the_agent_in_order():
    s = start(task="first, please")
    s.prompt("then ask me")
    s.tell({"type": "model", "id": "haiku"})
    s.tell({"type": "model", "id": "opus"})  # the last pick wins
    s.tell({"type": "effort", "level": "high"})
    s.tell({"type": "interrupt"})  # nothing to interrupt yet
    assert (s.info["model"], s.info["effort"], sent(s)) == ("opus", "high", [])  # a page opened now shows the picks
    told = heard(s)
    ready(s, effort="low", efforts=["low", "high"], version="9")
    assert sent(s) == [{"type": "model", "id": "opus"}, {"type": "effort", "level": "high"},
                       {"type": "prompt", "text": "first, please"}, {"type": "prompt", "text": "then ask me"}]
    assert not any(e.get("queued") for e in s.events) and s.json()["waiting"] == 0 and s.status() == "working"
    assert s.info == {"agent": "claude", "sides": True, "model": "opus", "effort": "high", "efforts": ["low", "high"], "version": "9"}
    assert [e["type"] for e in told()] == ["ready", "sent", "sent", "status"]
    assert plugins.agent_offers()["/p"] == {"model": "fable", "effort": "low", "efforts": ["low", "high"]}  # what the next chat offers from the start
    assert start("resume", "ffffff").info["efforts"] == ["low", "high"]
    ready(s)
    assert len(sent(s)) == 4  # once


def test_a_prompt_typed_while_a_resumed_chat_boots_comes_after_the_replayed_conversation():
    s = start("resume", "0a1b2c")
    s.prompt("go on please")
    say(s, {"type": "user", "id": "h0", "text": "What was said before"}, {"type": "text", "id": "h1", "text": "An answer."})
    ready(s)
    assert [e.get("text") for e in s.events] == ["What was said before", "An answer.", "go on please"]


@pytest.mark.parametrize("was, said", [("working", "working on your turn"),
                                       ("question", "waiting for the user's answer to your question (ask it again)")])
def test_a_chat_stopped_mid_turn_or_mid_question_carries_on_when_resumed(was, said):
    s = ready(start())
    say(s, {"type": "status", "state": was})
    s.stop()
    s._end(-1)
    again = start("resume", s.run_id)
    ready(again)
    [carry] = sent(again)
    assert carry["text"] == f"<session-resumed>This session was stopped while you were {said}, and has been resumed. Carry on where you left off.</session-resumed>"
    assert again.resuming is None and again.status() == "working" and "carries on" in again.events[-1]["text"]


def test_a_chat_stopped_while_idle_resumes_idle():
    s = ready(start())
    s.stop()
    s._end(0)
    assert s.stopped_in == "idle"
    again = ready(start("resume", s.run_id))
    assert sent(again) == [] and again.status() == "idle"


def test_a_chat_stopped_with_background_tasks_tells_the_resumed_agent_they_were_stopped():
    s = ready(start())
    say(s, {"type": "tasks", "items": [{"id": "a", "text": "npm run dev"}, {"id": "b"}]})
    s.stop()
    s._end(0)
    assert (s.stopped_in, s.killed) == ("working", ["npm run dev", "b"])
    again = start("resume", s.run_id)
    again._end(-1)  # stopped again before it could carry on
    third = ready(start("resume", s.run_id))
    assert "What ran in the background was stopped with it: npm run dev; b. Start again what you still need." in sent(third)[0]["text"]


def test_the_status_is_starting_until_ready_then_what_the_bridge_says():
    s = start()
    told = heard(s)
    assert s.status() == s.shown() == "starting"
    ready(s)
    say(s, {"type": "status", "state": "working"}, {"type": "tool", "id": "t", "name": "Bash", "input": {"command": "ls"}})
    assert (s.status(), s.activity) == ("working", "Bash: ls")
    say(s, {"type": "status", "state": "question"})
    assert (s.status(), s.activity) == ("question", "")
    say(s, {"type": "status", "state": "confused"})
    assert s.status() == "question" and told()[-1] == {"type": "status", "state": "question"}
    say(s, {"type": "status", "state": "idle"}, {"type": "tasks", "items": [{"id": "a"}, "junk"]})
    assert (s.status(), s.shown(), s.tasks) == ("idle", "working", [{"id": "a"}])  # what it started in the background runs on
    say(s, {"type": "tasks", "items": "junk"})
    assert s.shown() == "idle" and not any(e["type"] == "tasks" for e in s.events)  # the latest set, not a log of them
    s._end(0)
    assert s.status() is s.shown() is None


def test_the_conversation_is_kept_folded_for_a_page_opened_later():
    s = ready(start())
    say(s, {"type": "user", "id": "u1", "text": "change it"},
        {"type": "delta", "id": "th", "kind": "thinking", "text": "Hmm"},
        {"type": "delta", "id": "a1", "kind": "text", "text": "Done "}, {"type": "delta", "id": "a1", "kind": "text", "text": "with it. "},
        {"type": "tool", "id": "s1", "name": "Agent", "input": {"description": "Check the callers"}},
        {"type": "tool", "id": "g1", "name": "Grep", "input": {"pattern": "main"}, "parent": "s1"},
        {"type": "delta", "id": "sub", "text": "inside", "parent": "s1"},
        {"type": "result", "id": "g1", "output": "src/app.py:1"},
        {"type": "todos", "items": [{"text": "Run the tests", "status": "done"}]},
        {"type": "progress", "text": "…"}, {"type": "hello", "agent": "claude"},
        {"type": "turn", "cost": 0.1, "context": {"used": 3, "max": 10}})
    assert [e["type"] for e in s.events] == ["user", "text", "text", "tool", "tool", "text", "turn"]
    grep = next(e for e in s.events if e.get("id") == "g1")
    assert (grep["parent"], grep["output"], grep["done"], grep["error"]) == ("s1", "src/app.py:1", True, False)
    told = s.json()
    assert (told["said"], told["activity"], told["cost"], told["context"]) == ("Done with it.", "Agent: Check the callers", 0.1, {"used": 3, "max": 10})
    assert told["todos"] == [{"text": "Run the tests", "status": "done"}]
    say(s, {"type": "todos", "items": "junk"}, {"type": "turn", "error": "The API did not answer.", "cost": "x"})
    assert s.todos == [] and s.cost == 0.1


def test_a_model_or_effort_the_agent_took_is_what_it_shows():
    s = ready(start())
    say(s, {"type": "model", "id": "opus"}, {"type": "effort", "level": "low"})
    assert (s.info["model"], s.info["effort"]) == ("opus", "low") and s.json()["model"] == "opus"


def test_an_answer_is_kept_with_its_question_for_a_page_opened_later():
    s = ready(start())
    say(s, {"type": "ask", "id": "q1", "questions": []}, {"type": "ask", "id": "q2", "questions": []})
    s.tell({"type": "answer", "id": "q1", "answers": {"Which?": "SQLite"}})
    s.tell({"type": "answer", "id": "q2", "cancel": True})
    say(s, {"type": "asked", "id": "q1"})
    assert [(e["answers"], e.get("done")) for e in s.events if e["type"] == "ask"] == [({"Which?": "SQLite"}, True), (None, None)]
    assert [c["type"] for c in sent(s)] == ["answer", "answer"]


def test_the_events_kept_are_the_latest(monkeypatch):
    monkeypatch.setattr(sessions, "EVENTS", 3)
    s = start()
    say(s, *({"type": "notice", "text": str(i)} for i in range(5)))
    assert [e["text"] for e in s.events] == ["2", "3", "4"]


# ---- prompts ---------------------------------------------------------------------------------------

def test_a_prompt_reaches_a_ready_agent_at_once_and_sets_it_working():
    s = ready(start())
    told = heard(s)
    s.prompt("hi", nonce="n-1")
    assert sent(s) == [{"type": "prompt", "text": "hi"}] and s.status() == "working" and s.title == "hi"
    assert told() == [{"type": "user", "id": "u1", "text": "hi", "nonce": "n-1"}, {"type": "status", "state": "working"}]


def test_a_prompt_sent_again_under_the_same_nonce_is_taken_once():
    s = ready(start())
    s.prompt("once", nonce="n-1")
    s.prompt("once", nonce="n-1")  # the page could not tell it arrived, and tried again
    assert [(e["text"], e["nonce"]) for e in s.events if e["type"] == "user"] == [("once", "n-1")] and len(sent(s)) == 1


@pytest.mark.parametrize("text, images, files, nonce, error", [
    ("  ", None, None, None, "a prompt is text"), (7, None, None, None, "a prompt is text"),
    ("x", None, None, ["n"], "a nonce is a short string"), ("x", None, None, "n" * 65, "a nonce"), ("x", None, None, "", "a nonce"),
    ("look", [{"type": "image/svg+xml", "data": PNG}], None, None, "PNG, JPEG"), ("look", None, [{"name": "../x", "data": "aGk="}], None, "plain name"),
])
def test_a_prompt_that_is_not_one_is_refused(text, images, files, nonce, error):
    s = ready(start())
    with pytest.raises(ValueError, match=error):
        s.prompt(text, images, files, nonce)
    assert s.events == [] and sent(s) == []


def test_a_prompt_takes_pictures_and_files_and_its_events_keep_only_the_files_names():
    s = ready(start())
    picture, notes = {"type": "image/png", "data": PNG}, {"name": "notes.txt", "data": "aGk="}
    s.prompt("", None, [notes])
    s.prompt("and this", [{**picture, "name": "left out"}])
    assert sent(s) == [{"type": "prompt", "text": "", "files": [notes]}, {"type": "prompt", "text": "and this", "images": [picture]}]
    assert [{k: e[k] for k in ("text", "files", "images") if k in e} for e in s.events] == [
        {"text": "", "files": ["notes.txt"]}, {"text": "and this", "images": [picture]}]
    assert s.title == "File"


def test_an_ended_session_takes_no_more_prompts_nor_commands():
    s = ready(start())
    told = heard(s)
    s._end(3)
    assert (s.exit, s.events[-1], told()[-2:]) == (3, {"type": "exit", "code": 3}, [{"type": "exit", "code": 3}, None])
    with pytest.raises(errors.Conflict, match="has ended"):
        s.prompt("anyone there?")
    s.tell({"type": "model", "id": "opus"})
    assert sent(s) == [] and s.pending == {}


# ---- side chats ------------------------------------------------------------------------------------

def test_a_side_chat_is_asked_beside_the_conversation_and_kept_apart_from_it():
    s = start()
    with pytest.raises(errors.Conflict, match="not ready"):
        s.side(None, "too early")
    ready(s, sides=False)
    with pytest.raises(errors.Conflict, match="takes no side chats"):
        s.side(None, "x")
    ready(s, sides=True)
    told = heard(s)
    assert (s.side(None, "why  main?"), s.side(None, "wait long")) == ("1", "2")  # each a chat of its own
    say(s, {"type": "delta", "side": "1", "id": "x", "text": "Because "}, {"type": "delta", "side": "1", "id": "x", "text": "it is."},
        {"type": "progress", "side": "1"}, {"type": "turn", "side": "1"}, {"type": "status", "side": "1", "state": "idle"},
        {"type": "status", "side": "2", "state": "odd"})
    assert s.side("1", "and then?") == "1"
    assert [(c["id"], c["title"], c["state"]) for c in s.snapshot()["sides"]] == [("1", "why main?", "working"), ("2", "wait long", "idle")]
    assert [(e["type"], e.get("text")) for e in s.sides["1"]["events"]] == [
        ("user", "why  main?"), ("text", "Because it is."), ("turn", None), ("user", "and then?")]
    assert s.events == [] and s.status() == "idle"  # the run's conversation knows nothing of it
    assert sent(s) == [{"type": "side", "id": "1", "text": "why  main?"}, {"type": "side", "id": "2", "text": "wait long"},
                       {"type": "side", "id": "1", "text": "and then?"}]
    assert told()[0] == {"type": "user", "side": "1", "text": "why  main?"}
    assert s.side("2", None, close=True) == "2" and list(s.sides) == ["1"] and sent(s)[-1] == {"type": "side", "id": "2", "close": True}
    assert s.side(None, "a third") == "3"  # an id is not used twice
    for sid, text, close in (("2", "gone", False), ("2", None, True)):
        with pytest.raises(errors.NotFound, match="no such side chat"):
            s.side(sid, text, close)
    with pytest.raises(ValueError, match="a question is text"):
        s.side(None, " ")
    s._end(0)
    assert {c["state"] for c in s.sides.values()} == {"idle"}
    with pytest.raises(errors.Conflict, match="has ended"):
        s.side("1", "x")
    s.side("1", None, close=True)  # closed, with no agent to tell
    assert sent(s)[-1]["id"] == "3"


def test_a_resumed_chat_has_the_side_chats_its_agent_kept():
    s = start("resume", "0a1b2c")
    say(s, {"type": "user", "side": "4", "text": "Asked beside it"}, {"type": "text", "side": "4", "id": "a", "text": "Answered."},
        {"type": "status", "side": "5", "state": "idle"}, {"type": "user", "side": "x", "text": "not one of ours"})
    ready(s)
    assert [(c["id"], c["title"], [e["type"] for e in c["events"]]) for c in s.snapshot()["sides"]] == [
        ("4", "Asked beside it", ["user", "text"])]
    assert s.side(None, "another") == "5"  # counted on from the ones it has


# ---- stopped, ended, saved and taken back ------------------------------------------------------------

def test_a_stopped_session_hangs_up_its_sandbox_and_removes_its_container(monkeypatch):
    killed, spawned = [], []
    monkeypatch.setattr(sessions.os, "killpg", lambda pid, sig: killed.append((pid, sig)))
    monkeypatch.setattr(sessions, "remove_container", spawned.append)
    s = ready(start())
    monkeypatch.setattr(sessions, "threading", NS(Thread=Now, Lock=sessions.threading.Lock))
    say(s, {"type": "status", "state": "working"})
    s.stop()
    assert s.ctl[-1] == {"eof": True} and killed == [(4242, sessions.signal.SIGHUP)]
    assert spawned == [s.run_id] and s.stopped_in == "working"
    say(s, {"type": "status", "state": "idle"})  # its bridge's last words
    s._end(0)
    assert s.stopped_in == "working"
    s.stop()  # ended: nothing more to do
    assert len(spawned) == 1


def test_a_session_whose_sandbox_has_gone_stops_all_the_same(monkeypatch):
    def gone(*_):
        raise ProcessLookupError
    monkeypatch.setattr(sessions.os, "killpg", gone)
    monkeypatch.setattr(sessions, "remove_container", lambda name: None)
    start().stop()


def test_removing_a_container_is_the_driver_interfaces_and_says_what_failed(monkeypatch, capsys):
    """The server never reaches the host's Docker itself: a run's container is the driver interface's to remove."""
    removed = []

    def remove(run_id):
        removed.append(run_id)
        if run_id == "bad000":
            raise sessions.Die("refused: no")
    monkeypatch.setattr(sessions.runs, "remove", remove)
    sessions.remove_container("0a1b2c")
    sessions.remove_container("bad000")
    assert removed == ["0a1b2c", "bad000"]
    assert "could not remove sandbox-bad000: refused: no" in capsys.readouterr().err


@pytest.fixture
def roles(monkeypatch):
    """The roles coder and reviewer, in that order: any project may be started as either."""
    monkeypatch.setattr(sessions.projects.scopes, "load_roles", lambda env: {"coder": {}, "reviewer": {}})


def test_a_new_run_takes_the_role_asked_for_or_the_first(held, roles):
    s = start(task="review it", role="reviewer")
    assert s.role == "reviewer" and held[-1][1][-2:] == ["--role", "reviewer"]
    assert json.loads((s.dir / "meta.json").read_text())["role"] == "reviewer"
    assert start(task="code it").role == "coder"  # named, so its resume takes the same
    with pytest.raises(ValueError, match=r"No role 'admin' in .* \(it has: coder, reviewer\)"):
        start(task="x", role="admin")


def test_a_resumed_run_keeps_its_role(held, roles):
    s = start(task="review it", role="reviewer")
    s._end(0)
    again = start("resume", s.run_id)
    assert again.role == "reviewer" and held[-1][1][-2:] == ["--role", "reviewer"]
    assert start("resume", "0a1b2c").role == ""  # one this server never saw: run.sh takes the first


def test_a_session_taken_back_after_a_restart_keeps_its_role(held, roles, monkeypatch):
    s = start(task="review it", role="reviewer")
    meta = json.loads((s.dir / "meta.json").read_text())
    monkeypatch.setattr(sessions.Session, "_resume_from", lambda self: 0)
    back = sessions.Session.restore(s.dir, meta, {})
    assert back.role == "reviewer"
    assert sessions.Session.restore(s.dir, {k: v for k, v in meta.items() if k != "role"}, {}).role == ""


def test_a_new_run_on_a_branch_keeps_it_when_resumed_and_restored(held, monkeypatch):
    s = start(task="review it", branch="fix/login")
    assert s.branch == "fix/login" and held[-1][1][-2:] == ["--branch", "fix/login"]
    meta = json.loads((s.dir / "meta.json").read_text())
    assert meta["branch"] == "fix/login"
    s._end(0)
    again = start("resume", s.run_id)
    assert again.branch == "fix/login" and held[-1][1][-2:] == ["--branch", "fix/login"]
    monkeypatch.setattr(sessions.Session, "_resume_from", lambda self: 0)
    assert sessions.Session.restore(s.dir, {k: v for k, v in meta.items() if k != "branch"}, {}).branch == ""


def test_a_run_of_its_own_branch_runs_without_one(held):
    assert start(task="x").branch == "" and "--branch" not in held[-1][1]


@pytest.mark.parametrize("kind, branch", [("run", "-rf"), ("run", "a..b"), ("run", "a b"), ("run", ""), ("run", 7),
                                          ("resume", "fix/x")])
def test_a_branch_is_a_branchs_name_and_starts_a_new_run(held, kind, branch):
    with pytest.raises(ValueError, match="a branch starts a new run"):
        start(kind, "0a1b2c", branch=branch)
    assert held == []


def test_a_deleted_session_is_forgotten_and_what_it_held_let_go_of_once_it_has_ended(monkeypatch):
    monkeypatch.setattr(sessions.Session, "stop", lambda self: None)
    s = start()
    sessions.remove(s)
    assert state.sessions == {} and s.dir.exists()  # still running: its pump lets go once it ends
    ended = start()
    ended._end(0)
    sessions.remove(ended)
    assert not ended.dir.exists()
    ended.save()  # nowhere to save it any more: nothing to do
    sessions.drop(ended)  # forgotten already


def test_a_sessions_holder_is_heard_until_it_says_how_it_ended():
    s = start()
    ours, holders = socket.socketpair()
    s.sock = ours
    out = sessions.RS + b'{"type": "notice", "text": "hi"}\n'
    holders.sendall(b"".join(json.dumps(m).encode() + b"\n" for m in (
        {"from": 7}, {"o": base64.b64encode(b"booting\n" + out).decode()}, {"exit": 3}, {"o": "after"})))
    s._pump()
    assert s.offset == 7 + len(b"booting\n") + len(out) and s.exit == 3
    assert [e["type"] for e in s.events] == ["boot", "notice", "exit"]
    assert json.loads((s.dir / "state.json").read_text())["exit"] == 3  # saved for the next server


def test_a_holder_that_goes_without_a_word_ended_its_session_and_a_deleted_one_is_let_go_of():
    s = start()
    ours, holders = socket.socketpair()
    s.sock = ours
    holders.sendall(b'{"o": "' + base64.b64encode(b"half a line").decode().encode() + b'"}\nnot json\n')
    holders.close()
    del state.sessions[s.id]
    s._pump()
    assert s.exit == -1 and s.events[0]["text"] == "half a line" and not s.dir.exists()


def test_a_session_talks_to_its_holder_on_its_socket(monkeypatch, tmp_path):
    monkeypatch.setattr(sessions.Session, "_attach", ATTACH)
    monkeypatch.setattr(sessions.Session, "_ctl", CTL)
    s = sessions.Session.__new__(sessions.Session)
    s.id, s.project, s.run_id, s.dir = "x", "/p", "0a1b2c", tmp_path / "s/x"
    s._fresh()
    s.dir.mkdir(parents=True)
    with pytest.raises(FileNotFoundError):
        s._attach(0, tries=1)
    holder = socket.socket(socket.AF_UNIX)
    holder.bind(str(s.dir / "sock"))
    holder.listen()
    (s.dir / "pid").write_text("99")
    s._attach(-5)
    c, _ = holder.accept()
    f = c.makefile("rb")
    assert (s.pid, json.loads(f.readline())) == (99, {"from": -5})
    s.exit = None
    ready_line = sessions.RS + b'{"type": "ready"}\n'
    c.sendall(json.dumps({"o": base64.b64encode(ready_line).decode()}).encode() + b"\n")
    for _ in range(100):
        if s.ready:
            break
        threading.Event().wait(0.02)
    s.prompt("hi")
    assert json.loads(base64.b64decode(json.loads(f.readline())["in"])) == {"type": "prompt", "text": "hi"}
    f.close()
    c.close()
    for _ in range(100):
        if s.exit is not None:
            break
        threading.Event().wait(0.02)
    assert s.exit == -1
    s._ctl({"eof": True})  # its holder is gone: nothing to tell
    holder.close()


def test_a_saved_session_is_taken_back_as_it_was():
    s = ready(start("resume", "0a1b2c"))
    say(s, {"type": "text", "id": "a", "text": "Hi"}, {"type": "tool", "id": "t", "name": "Bash"},
        {"type": "user", "side": "1", "text": "Why?"}, {"type": "text", "side": "1", "id": "x", "text": "Because"})
    s._data(b"booting\n")
    s.title = "Keep me"
    s.save()
    meta, saved = json.loads((s.dir / "meta.json").read_text()), json.loads((s.dir / "state.json").read_text())
    back = sessions.Session.restore(s.dir, meta, saved)
    assert (back.id, back.title, back.ready, back.exit, back.pid) == (s.id, "Keep me", True, None, 4242)
    assert back.snapshot() == json.loads(json.dumps(s.snapshot()))
    say(back, {"type": "delta", "id": "a", "text": " there"}, {"type": "result", "id": "t", "output": "ok"},
        {"type": "delta", "side": "1", "id": "x", "text": " it is"})
    back._data(b"still\n")
    assert [e.get("text") for e in back.events if e["type"] == "text"] == ["Hi there"]
    assert next(e for e in back.events if e["type"] == "tool")["output"] == "ok"
    assert back.events[-1] == {"type": "boot", "text": "booting\nstill"} and back.sides["1"]["events"][-1]["text"] == "Because it is"


def test_a_waiting_prompt_taken_back_is_the_very_event_the_page_shows():
    s = start(task="first")
    s.save()
    back = sessions.Session.restore(s.dir, json.loads((s.dir / "meta.json").read_text()), json.loads((s.dir / "state.json").read_text()))
    ready(back)
    assert "queued" not in back.events[0] and sent(back) == [{"type": "prompt", "text": "first"}]


def test_a_session_whose_holder_went_with_the_server_is_ended_from_what_it_left(monkeypatch):
    def gone(self, start, tries=100):
        raise ConnectionRefusedError
    s = start("resume", "0a1b2c")
    monkeypatch.setattr(sessions.Session, "_attach", gone)
    s._data(b"seen\n")
    s.save()
    meta, saved = json.loads((s.dir / "meta.json").read_text()), (s.dir / "state.json").read_text()
    (s.dir / "out").write_bytes(b"seen\nmissed\n")
    back = sessions.Session.restore(s.dir, meta, json.loads(saved))
    assert (back.exit, back.revive, back.events[0]["text"]) == (-1, True, "seen\nmissed")  # killed with the machine: resumed
    (s.dir / "exit").write_text("3")
    back = sessions.Session.restore(s.dir, meta, json.loads(saved))
    assert (back.exit, back.revive) == (3, False)  # it ended by itself, saying how: it stays ended
    ended = sessions.Session.restore(s.dir, meta, {"exit": 0})
    assert ended.exit == 0 and not hasattr(ended, "revive")


def test_the_next_server_takes_back_every_session_the_last_one_left(monkeypatch, capsys):
    revived = []
    monkeypatch.setattr(sessions, "threading", NS(Thread=Now))
    monkeypatch.setattr(sessions, "revive", revived.append)
    running, ended, broken = (start("resume", r) for r in ("000001", "000002", "000003"))
    ended._end(0)
    for s in (running, ended):
        s.save()
    (broken.dir / "meta.json").write_text("{")

    def gone(self, start, tries=100):
        if self.run_id == "000001":
            raise ConnectionRefusedError
        self.pid = 1
    monkeypatch.setattr(sessions.Session, "_attach", gone)
    state.sessions.clear()
    sessions.restore()
    assert sorted(s.run_id for s in state.sessions.values()) == ["000001", "000002"]
    assert [[s.run_id for s in r] for r in revived] == [["000001"]]
    assert f"could not take back the session in {broken.dir}" in capsys.readouterr().err


def test_sessions_that_went_with_the_machine_are_resumed_once_docker_answers(monkeypatch, capsys):
    asked, resumed = [], []
    def ready():
        asked.append("info")
        return len(asked) >= 3  # not up yet after a boot
    monkeypatch.setattr(sessions.runs, "docker_ready", ready)
    monkeypatch.setattr(sessions.time, "sleep", lambda _: None)

    def resume(project, kind, run_id, role=None):
        if run_id == "bad":
            raise ValueError("no such run")
        resumed.append((project, kind, run_id, role))
    monkeypatch.setattr(sessions, "start", resume)
    a, b, gone = NS(id="a", project="/p", run_id="r1", role="reviewer"), NS(id="b", project="/p", run_id="bad", role=""), NS(id="c")
    state.sessions.update(a=a, b=b, c=NS())  # c: resumed or deleted meanwhile
    sessions.revive([a, b, gone])
    assert asked == ["info"] * 3 and resumed == [("/p", "resume", "r1", "reviewer")]
    assert "could not resume session b (/p bad): no such run" in capsys.readouterr().err


def test_a_session_is_drawn_from_what_it_and_its_projects_plugins_say(monkeypatch, tmp_path):
    state.described["/p"] = {"plugins": ["git-workspace"], "checkout": f"{tmp_path}/*-{{run_id}}"}
    good = {"url": "http://{host}:3000/", "title": "Port 3000", "run_id": "0a1b2c"}
    monkeypatch.setattr(plugins, "live_items", lambda project, run_id: [good, {"run_id": run_id, "url": "no title"}])
    monkeypatch.setattr(plugins, "answering", lambda item: {**item, "up": True})
    (tmp_path / "x-0a1b2c").mkdir()
    s = start("resume", "0a1b2c")
    got = s.json()
    assert (got["plugins"], got["workspace"], got["items"]) == (["git-workspace"], str(tmp_path / "x-0a1b2c"), [{**good, "up": True}])
    s._end(0)
    assert s.json()["items"] == [] and s.json()["exit"] == 0  # an ended one shows none


def test_a_snapshot_is_everything_a_page_draws_the_session_from():
    s = ready(start())
    snap = s.snapshot()
    assert set(snap) == {"type", "events", "info", "todos", "tasks", "sides", "ready", "status", "session"}
    assert (snap["type"], snap["ready"], snap["status"], snap["session"]["id"]) == ("snapshot", True, "idle", s.id)


def test_forgetting_a_run_says_what_failed_and_a_refusal_too(monkeypatch):
    """forget_run(): the driver interface's agents.forget_run, a refusal (a Die) one more failure."""
    from interfaces.driver.host import Die, agents
    monkeypatch.setattr(agents, "forget_run", lambda run_id: [f"claude: {run_id} busy"])
    assert sessions.forget_run("0a1b2c") == ["claude: 0a1b2c busy"]

    def refuse(run_id):
        raise Die("not a run id: 'x'")
    monkeypatch.setattr(agents, "forget_run", refuse)
    assert sessions.forget_run("x") == ["not a run id: 'x'"]
