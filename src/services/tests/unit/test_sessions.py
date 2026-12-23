"""src/services/sandbox/host/sessions.py: a session's events, prompts and picks, stop and resume,
in-process, its holder stood in for; and all of them (Sessions): started, taken back, listed."""
import base64
import json
import os
import queue
import secrets
import socket
import threading
from types import SimpleNamespace as NS

import pytest
from support.locks import Watched
from support.web import PNG

from common.host import Die
from services.sandbox.host import sandbox, sessions
from storage import files

ATTACH, CTL = sessions.Session._attach, sessions.Session._ctl  # the real ones, which talk to a holder


class Now:
    """threading.Thread stood in for: runs its target at once."""
    def __init__(self, target, args, daemon):
        self.go = lambda: target(*args)

    def start(self):
        self.go()


@pytest.fixture(autouse=True)
def held(monkeypatch, tmp_path):
    """Sessions held by no holder: what they would start is noted, what they tell it kept (`ctl`).
    `held.all` is all of them, in a HOME of this test's (what is kept of them lies there)."""
    class Holds(list):
        pass
    holds = Holds()
    monkeypatch.setenv("HOME", str(tmp_path))
    holds.all = sessions.Sessions(tmp_path / ".local/state/claude-sandbox/sessions")
    monkeypatch.setattr(sessions, "hold", lambda home, folder, argv, cwd, env=None, size=None: holds.append((folder, argv, cwd)))
    monkeypatch.setattr(sessions.Session, "_attach", lambda self, start, tries=100: setattr(self, "pid", 4242))
    monkeypatch.setattr(sessions.Session, "_ctl", lambda self, message: self.__dict__.setdefault("ctl", []).append(message))
    global ALL
    ALL = holds.all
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


def start(kind="run", run_id=None, task=None, images=None, meta=None, **kw):
    """A session of the run `run_id` of /p (a new one without), as a driver starts it: its task,
    if it has one, as its first prompt."""
    run_id = run_id or secrets.token_hex(3)
    s, _ = ALL.start(argv=["run.sh", kind, run_id], cwd="/", run_id=run_id, key=f"/p/{run_id}",
                     meta={"project": "/p", "kind": kind, **(meta or {})}, prompt={"text": task or "", "images": images} if task or images else None, **kw)
    return s


def bind(holder, folder):
    """The socket bound as `folder`/sock, whatever its path's length (an AF_UNIX one is at most 108 bytes)."""
    fd = os.open(folder, os.O_PATH)
    try:
        holder.bind(f"/proc/self/fd/{fd}/sock")
    finally:
        os.close(fd)


def restored(s, meta=None, saved=None):
    """`s` as the next daemon takes it back from its folder (or from this meta and saved state)."""
    meta = json.loads((s.dir / "meta.json").read_text()) if meta is None else meta
    saved = (json.loads((s.dir / "state.json").read_text()) if (s.dir / "state.json").exists() else {}) if saved is None else saved
    return sessions.Session.restore(ALL, meta, saved)


def heard(s):
    """A client's queue of the events it is told from now on, and what it has been told so far."""
    q = queue.Queue()
    s.listeners.append(q)
    return lambda: [q.get() for _ in range(q.qsize())]


def test_a_session_of_only_a_picture_is_named_image(held):
    s = start(images=[{"type": "image/png", "data": PNG}])
    assert s.title == "Image" and s.events[0] == {"type": "user", "id": "u1", "text": "", "images": [{"type": "image/png", "data": PNG}], "queued": True}


def test_a_session_whose_holder_cannot_start_leaves_nothing(monkeypatch):
    def fail(*_):
        raise OSError("no python")
    monkeypatch.setattr(sessions, "hold", fail)
    with pytest.raises(OSError):
        start()
    assert list(ALL.dir.iterdir()) == [] and ALL.sessions == {}


def test_a_run_has_one_live_session(held):
    s = start("resume", "0a1b2c")
    assert start("resume", "0a1b2c") is s and start("resume", "ffffff") is not s and len(held) == 2


def test_a_resumed_run_takes_the_ended_sessions_place_and_what_never_reached_its_agent(held):
    """Its name, the prompts and the effort that never reached its agent: one session however often it is resumed."""
    s = start(task="first", effort="high")
    s.prompt("second")
    s.title = "Fix the board"
    s._end(0)
    again = start("resume", s.run_id)
    assert list(ALL.sessions) == [again.id] and again.title == "Fix the board" and not s.dir.exists()
    assert [e["text"] for e in again.events if e["type"] == "user"] == ["first", "second"] and again.pending == {"effort": {"type": "effort", "level": "high"}}
    ready(again)
    assert sent(again) == [{"type": "effort", "level": "high"}, {"type": "prompt", "text": "first"}, {"type": "prompt", "text": "second"}]


# ---- the locks a session holds while it runs: a branch's demo (DEV-80) -------------------------------

DEMO = {"demo app branch fix/x": "The demo of branch fix/x of app"}


def test_a_start_that_would_take_a_lock_a_running_session_holds_is_refused_naming_it_and_starts_nothing(held):
    """DEV-83, DEV-84: the error names what is held, and the holder's run, role and title."""
    holder = start(locks=DEMO, meta={"project": "app", "role": "coder"})
    holder.title = "Fix the board"
    with pytest.raises(sessions.Conflict) as refused:
        start(locks=DEMO)
    assert str(refused.value).startswith(f"The demo of branch fix/x of app is held by another session: run {holder.run_id}, role coder, “Fix the board”")
    assert list(ALL.sessions) == [holder.id] and len(held) == 1 and len(list(ALL.dir.iterdir())) == 1


@pytest.mark.parametrize("holds, asks", [
    ({"demo app run 0a1b2c": "The demo of branch c/20261209-0a1b2c of app"}, {"demo app run 0a1b2c": ""}),
    ({"demo app run 0a1b2c": ""}, {"demo app run 0a1b2c": "The demo of branch c/20261209-0a1b2c of app"}),
])
def test_a_refusal_says_what_is_held_as_whichever_of_the_two_can(held, holds, asks):
    """DEV-84 either way round: a run on a branch of its own, not known when it is started, and a
    session started on that branch once it is pushed."""
    holder = start(locks=holds, meta={"role": "coder"})
    holder.title = "Fix the board"
    with pytest.raises(sessions.Conflict) as refused:
        start(locks=asks)
    assert str(refused.value).startswith(
        f"The demo of branch c/20261209-0a1b2c of app is held by another session: run {holder.run_id}, role coder, “Fix the board”")


def test_a_lock_is_held_only_while_its_session_runs(held):
    """DEV-90, DEV-91: an ended session (stopped, failed, its holder gone with the machine) holds nothing."""
    first = start(locks=DEMO)
    first._end(0)
    second = start(locks=DEMO)
    assert second.exit is None and len(held) == 2
    second._end(-1)
    assert start(locks=DEMO).exit is None


def test_sessions_without_a_lock_or_with_others_are_never_refused_for_one(held):
    """DEV-89: a session without a demo starts on any branch, and holds nothing."""
    start(locks=DEMO)
    plain = start()
    other = start(locks={"demo app branch main": "The demo of branch main of app"})
    assert plain.locks == {} and other.exit is None and len(held) == 3


def test_the_live_session_of_the_same_run_is_handed_back_rather_than_refused(held):
    s = start("resume", "0a1b2c", locks=DEMO)
    assert start("resume", "0a1b2c", locks=DEMO) is s


def test_a_refused_resume_leaves_the_ended_session_of_its_run_as_it_was(held):
    ended = start("resume", "0a1b2c")
    ended._end(0)
    start(locks=DEMO)
    with pytest.raises(sessions.Conflict):
        start("resume", "0a1b2c", locks=DEMO)
    assert ALL.sessions[ended.id] is ended and ended.dir.exists()


def test_of_two_starts_at_once_that_would_take_one_lock_one_wins(held, monkeypatch):
    """DEV-88: the check and the start are one step, under the sessions' lock. The first start is held
    in the making of its session until the second has either found the sessions' lock held (as it
    must) or got past the check to make a session of its own (as it would if the two were apart):
    only then does the first go on. So the test does not depend on how the threads are scheduled."""
    entered, arrived, go = threading.Event(), threading.Event(), threading.Event()
    monkeypatch.setattr(ALL, "lock", Watched(ALL.lock, arrived))
    real = sessions.Session.__init__

    def making(self, *a, **kw):
        if entered.is_set():  # the second start, past the check
            arrived.set()
        else:
            entered.set()
            assert go.wait(5)
        real(self, *a, **kw)
    monkeypatch.setattr(sessions.Session, "__init__", making)
    results = []

    def one():
        try:
            results.append(start(locks=DEMO))
        except sessions.Conflict as e:
            results.append(e)
        arrived.set()  # refused at once, or started: either way it has been
    first, second = threading.Thread(target=one), threading.Thread(target=one)
    first.start()
    assert entered.wait(5)
    second.start()
    assert arrived.wait(5)
    go.set()
    for t in (first, second):
        t.join(5)
    assert [type(r).__name__ for r in results] == ["Session", "Conflict"] and len(held) == 1
    assert str(results[1]).startswith(f"The demo of branch fix/x of app is held by another session: run {results[0].run_id}")


def test_a_sessions_locks_are_taken_back_with_it(held):
    s = start(locks=DEMO)
    back = restored(s)
    assert back.locks == DEMO
    ALL.sessions = {back.id: back}
    with pytest.raises(sessions.Conflict):
        start(locks=DEMO)


@pytest.mark.parametrize("locks", ["demo", {"demo": 1}, ["demo"]])
def test_locks_that_are_not_names_and_what_each_is_are_refused(held, locks):
    with pytest.raises(ValueError, match="locks"):
        start(locks=locks)
    assert held == []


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


def test_once_ready_the_picks_and_effort_it_was_started_at_then_the_prompts_typed_meanwhile_reach_the_agent_in_order():
    """A model or an effort picked before its agent is ready waits for it (WEB-216), the last pick
    winning over start's effort; the model goes first, as an effort is the model's."""
    s = start(task="first, please", effort="high")
    s.prompt("then ask me")
    s.tell({"type": "effort", "level": "low"})
    s.tell({"type": "model", "id": "opus"})
    s.tell({"type": "interrupt"})  # nothing to interrupt yet
    assert (s.info, sent(s)) == ({"effort": "low", "model": "opus"}, [])  # a page opened now shows the picks
    told = heard(s)
    ready(s, effort="medium", version="9")
    assert sent(s) == [{"type": "model", "id": "opus"}, {"type": "effort", "level": "low"},
                       {"type": "prompt", "text": "first, please"}, {"type": "prompt", "text": "then ask me"}]
    assert not any(e.get("queued") for e in s.events) and s.summary()["waiting"] == 0 and s.status() == "working"
    assert s.info == {"agent": "claude", "sides": True, "model": "opus", "effort": "low", "version": "9"}
    assert [e["type"] for e in told()] == ["ready", "sent", "sent", "status"]
    # What its agent offered the last time is its starter's to hand a new one, shown until it says so itself.
    assert start("resume", "ffffff", info={"commands": []}).info == {"commands": []}
    ready(s)
    assert len(sent(s)) == 4  # once


def test_a_resumed_chat_is_told_the_model_and_effort_it_last_ran_with_model_first():
    """SET-75: what its starter says it last ran with reaches its agent ahead of its first message."""
    s = start("resume", "abc123", effort="high", model="sonnet")
    assert (s.info["model"], s.info["effort"]) == ("sonnet", "high")
    ready(s, model="opus", effort="medium")
    assert sent(s)[:2] == [{"type": "model", "id": "sonnet"}, {"type": "effort", "level": "high"}]


@pytest.mark.parametrize("model, ui", [("", "chat"), ("a\nb", "chat"), ("x" * 201, "chat"), (3, "chat"), ("opus", "terminal")])
def test_a_model_that_is_none_or_a_terminals_is_refused(model, ui):
    with pytest.raises(ValueError, match="model"):
        start(model=model, ui=ui)


def test_a_chat_started_at_an_effort_has_its_agent_take_it_ahead_of_its_first_message():
    """ORC-84: in one start, so no session runs without the effort it was started at; over the pick a
    resumed one carried over, as the last pick wins."""
    s = start(task="hard one", effort="high")
    assert (s.info["effort"], s.pending) == ("high", {"effort": {"type": "effort", "level": "high"}})
    ready(s, effort="medium")
    assert sent(s) == [{"type": "effort", "level": "high"}, {"type": "prompt", "text": "hard one"}]
    s.tell({"type": "effort", "level": "low"})
    s._end(0)
    again = start("resume", s.run_id, effort="xhigh")
    assert again.pending == {"effort": {"type": "effort", "level": "xhigh"}}


@pytest.mark.parametrize("effort, ui", [("", "chat"), ("High", "chat"), ("x" * 21, "chat"), (3, "chat"), ("high", "terminal")])
def test_an_effort_that_is_none_or_a_terminals_is_refused(effort, ui):
    with pytest.raises(ValueError, match="effort"):
        start(effort=effort, ui=ui)
    assert ALL.sessions == {}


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
    assert (s.status(), s.tool) == ("working", {"name": "Bash", "input": {"command": "ls"}})
    say(s, {"type": "status", "state": "question"})
    assert (s.status(), s.tool) == ("question", None)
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
    told = s.summary()
    assert (told["said"], told["tool"], told["cost"], told["context"]) == (
        "Done with it.", {"name": "Agent", "input": {"description": "Check the callers"}}, 0.1, {"used": 3, "max": 10})
    assert told["todos"] == [{"text": "Run the tests", "status": "done"}]
    assert told["events"] == 7  # how many it keeps: what an orchestrator's wait_sessions sees grow (ORC-97)
    say(s, {"type": "todos", "items": "junk"}, {"type": "turn", "error": "The API did not answer.", "cost": "x"})
    assert s.todos == [] and s.cost == 0.1


def test_a_model_or_effort_the_agent_took_is_what_it_shows():
    s = ready(start())
    say(s, {"type": "model", "id": "opus"}, {"type": "effort", "level": "low"})
    assert (s.info["model"], s.info["effort"]) == ("opus", "low") and s.summary()["info"]["model"] == "opus"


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
    with pytest.raises(sessions.Conflict, match="has ended"):
        s.prompt("anyone there?")
    s.tell({"type": "interrupt"})
    assert sent(s) == [] and s.pending == {}


# ---- side chats ------------------------------------------------------------------------------------

def test_a_side_chat_is_asked_beside_the_conversation_and_kept_apart_from_it():
    s = start()
    with pytest.raises(sessions.Conflict, match="not ready"):
        s.side(None, "too early")
    ready(s, sides=False)
    with pytest.raises(sessions.Conflict, match="takes no side chats"):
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
        with pytest.raises(sessions.NotFound, match="no such side chat"):
            s.side(sid, text, close)
    with pytest.raises(ValueError, match="a question is text"):
        s.side(None, " ")
    s._end(0)
    assert {c["state"] for c in s.sides.values()} == {"idle"}
    with pytest.raises(sessions.Conflict, match="has ended"):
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


def test_a_deleted_session_is_forgotten_and_what_it_held_let_go_of_once_it_has_ended(monkeypatch):
    monkeypatch.setattr(sessions.Session, "stop", lambda self: None)
    s = start()
    ALL.remove(s)
    assert ALL.sessions == {} and s.dir.exists()  # still running: its pump lets go once it ends
    ended = start()
    ended._end(0)
    ALL.remove(ended)
    assert not ended.dir.exists()
    ended.save()  # nowhere to save it any more: nothing to do
    ALL.drop(ended)  # forgotten already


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
    del ALL.sessions[s.id]
    s._pump()
    assert s.exit == -1 and s.events[0]["text"] == "half a line" and not s.dir.exists()


def test_a_session_talks_to_its_holder_on_its_socket(monkeypatch, tmp_path):
    monkeypatch.setattr(sessions.Session, "_attach", ATTACH)
    monkeypatch.setattr(sessions.Session, "_ctl", CTL)
    s = sessions.Session.__new__(sessions.Session)
    s.all, s.lock = ALL, ALL.lock
    s.id, s.ui, s.run_id, s.dir = "x", "chat", "0a1b2c", ALL.dir / "x"
    s._fresh()
    s.dir.mkdir(parents=True)
    with pytest.raises(FileNotFoundError):
        s._attach(0, tries=1)
    holder = socket.socket(socket.AF_UNIX)
    bind(holder, s.dir)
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
    back = sessions.Session.restore(ALL, meta, saved)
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
    back = sessions.Session.restore(ALL, json.loads((s.dir / "meta.json").read_text()), json.loads((s.dir / "state.json").read_text()))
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
    back = sessions.Session.restore(ALL, meta, json.loads(saved))
    assert (back.exit, back.revive, back.events[0]["text"]) == (-1, True, "seen\nmissed")  # killed with the machine: resumed
    (s.dir / "exit").write_text("3")
    back = sessions.Session.restore(ALL, meta, json.loads(saved))
    assert (back.exit, back.revive) == (3, False)  # it ended by itself, saying how: it stays ended
    ended = sessions.Session.restore(ALL, meta, {"exit": 0})
    assert ended.exit == 0 and ended.revive is False


@pytest.mark.parametrize("left", [b"", b"\xff\xfe"], ids=["empty", "unreadable"])
def test_a_session_whose_holder_was_killed_writing_its_exit_file_is_kept_ended_at_minus_one(monkeypatch, left):
    """WEB-240: an exit file left empty (or not a number) still says the process ended: the session
    is taken back ended, with exit status -1, not dropped and not resumed (WEB-37)."""
    def gone(self, start, tries=100):
        raise ConnectionRefusedError
    s = start("resume", "0a1b2d")
    s.save()
    (s.dir / "exit").write_bytes(left)
    monkeypatch.setattr(sessions.Session, "_attach", gone)
    after = sessions.Sessions(ALL.dir)
    after.restore()
    back = after.sessions[s.id]
    assert (back.exit, back.revive) == (-1, False)
    assert {r["run_id"]: (r["exit"], r["lost"]) for r in after.list()}["0a1b2d"] == (-1, False)


def test_the_next_daemon_takes_back_every_session_the_last_one_left(monkeypatch, capsys):
    running, ended, broken = (start("resume", r) for r in ("000001", "000002", "000003"))
    ended._end(0)
    ALL.save()  # what a daemon does as it leaves
    (broken.dir / "meta.json").write_text("{")

    def gone(self, start, tries=100):
        if self.run_id == "000001":
            raise ConnectionRefusedError
        self.pid = 1
    monkeypatch.setattr(sessions.Session, "_attach", gone)
    after = sessions.Sessions(ALL.dir)
    after.restore()
    assert sorted(s.run_id for s in after.sessions.values()) == ["000001", "000002"]
    # The one whose holder went without a word (a reboot) is ended and lost: for its starter to resume.
    assert {s["run_id"]: (s["exit"], s["lost"]) for s in after.list()} == {"000001": (-1, True), "000002": (0, False)}
    assert f"could not take back session {broken.id}: record.list: sessions {broken.id}: what is kept is no JSON" in capsys.readouterr().err
    assert [s.run_id for s in after.live()] == []


def test_a_daemon_that_goes_as_it_saves_a_session_leaves_what_it_saved_before(monkeypatch):
    """Regression (#276): a daemon that leaves exits while its pump still saves the end of a session,
    which stops the save where it is. state.json was rewritten in place: emptied, then never
    written, and the next daemon could not read it and forgot the session."""
    s = start("resume", "0a1b2c")
    s.title = "Keep me"
    s.save()

    class Gone(BaseException):
        """The process ends here."""

    def dies_as_it_writes(fd, data):  # its file made, and nothing in it
        raise Gone
    s._end(3)
    with monkeypatch.context() as m, pytest.raises(Gone):
        m.setattr(files, "_write", dies_as_it_writes)
        s.save()
    after = sessions.Sessions(ALL.dir)
    after.restore()
    assert [(x["title"], x["exit"]) for x in after.list()] == [("Keep me", None)]  # as saved before: its holder says the rest


@pytest.mark.parametrize("fails", ["write", "replace"])
def test_a_save_that_fails_leaves_the_state_saved_before_and_nothing_else(monkeypatch, fails):
    """A save the daemon lives through but cannot finish (a full disk, a folder it may not write
    in): state.json as it was, and no file of the attempt left in the session's folder."""
    s = start("resume", "0a1b2c")
    s.title = "Keep me"
    s.save()
    before = sorted(p.name for p in s.dir.iterdir())

    def cut_short(fd, data):
        files.os.write(fd, data[:len(data) // 2])
        raise OSError(28, "no space left")
    s.title = "Lost"
    with monkeypatch.context() as m:
        if fails == "write":
            m.setattr(files, "_write", cut_short)
        else:
            m.setattr(files.os, "replace", lambda *a, **kw: (_ for _ in ()).throw(OSError(13, "not here")))
        s.save()
    assert sorted(p.name for p in s.dir.iterdir()) == before
    assert json.loads((s.dir / "state.json").read_text())["title"] == "Keep me"


def test_a_prompt_kept_as_it_was_typed_is_not_sent_to_a_holder_that_is_gone(monkeypatch):
    """Regression: a prompt is saved as it is typed; taken back after the machine went down, the
    replay of what the session printed reached `ready` and sent it to a holder that was no more,
    which kept the daemon from starting at all."""
    monkeypatch.setattr(sessions.Session, "_ctl", CTL)  # the real one
    s = start(task="long")
    assert json.loads((s.dir / "state.json").read_text())["waiting"][0][1] == {"type": "prompt", "text": "long"}
    (s.dir / "out").write_bytes(sessions.RS + b'{"type": "ready", "agent": "claude"}\n' + sessions.RS + b'{"type": "status", "state": "working"}\n')

    def gone(self, start, tries=100):
        raise ConnectionRefusedError
    monkeypatch.setattr(sessions.Session, "_attach", gone)
    after = sessions.Sessions(ALL.dir)
    after.restore()
    [back] = after.sessions.values()
    # Its agent was ready and took it before the machine went: not waiting, and it was working.
    assert (back.exit, back.revive, back.waiting, back.title, back.stopped_in) == (-1, True, [], "long", "working")
    assert [e["text"] for e in back.events if e["type"] == "user"] == ["long"]


def test_a_session_the_web_server_wrote_before_they_were_the_daemons_is_taken_back(held):
    """Regression: meta.json named its project, role and branch itself; an update must not lose a session."""
    s = start("resume", "0a1b2c")
    old = {"id": s.id, "project": "/p", "kind": "resume", "run_id": "0a1b2c", "started": 5.0, "role": "reviewer", "branch": "fix/x"}
    back = restored(s, meta=old, saved={"title": "Kept", "activity": "Bash: ls"})
    assert (back.id, back.ui, back.run_id, back.started, back.key, back.title) == (s.id, "chat", "0a1b2c", 5.0, "/p/0a1b2c", "Kept")
    assert back.meta == {"project": "/p", "kind": "resume", "role": "reviewer", "branch": "fix/x"}
    assert start("resume", "0a1b2c") is s  # the same run as one started now: its key is the same


def test_a_snapshot_is_everything_a_page_draws_the_session_from():
    s = ready(start())
    snap = s.snapshot()
    assert set(snap) == {"type", "events", "info", "todos", "tasks", "sides", "ready", "status", "session"}
    assert (snap["type"], snap["ready"], snap["status"], snap["session"]["id"]) == ("snapshot", True, "idle", s.id)


# ---- all of them: what a driver may ask ------------------------------------------------------------

@pytest.mark.parametrize("bad, error", [
    ({"ui": "shell"}, "a session is one of: chat"), ({"argv": []}, "its argv"), ({"argv": "run.sh"}, "its argv"),
    ({"argv": ["run.sh", 7]}, "its argv"), ({"run_id": "x; rm -rf"}, "a run id is 6 hex chars"),
    ({"key": 7}, "key is text"), ({"meta": "p"}, "meta and info objects"), ({"info": []}, "meta and info objects"),
    ({"env": {"A": 1}}, "names and values"), ({"env": "A=1"}, "names and values"),
    ({"prompt": "hi"}, "a prompt is text"), ({"prompt": {"text": 7}}, "a prompt is text"), ({"prompt": {"text": "  "}}, "a prompt is text"),
    ({"prompt": {"text": "look", "images": [{"type": "image/svg+xml", "data": PNG}]}}, "PNG, JPEG"),
])
def test_a_session_that_is_not_one_is_refused_and_starts_nothing(held, bad, error):
    with pytest.raises(ValueError, match=error):
        ALL.start(**{"argv": ["run.sh"], "cwd": "/", **bad})
    assert held == [] and ALL.sessions == {}


def test_a_session_runs_under_its_holder_in_a_folder_of_its_own_with_its_starters_environment(monkeypatch):
    started = []
    monkeypatch.setattr(sessions, "hold", lambda home, folder, argv, cwd, env=None, size=None: started.append((folder, argv, cwd, env)))
    s, new = ALL.start(argv=["run.sh", "--chat"], cwd="/home/me", env={"SANDBOX_WEB_BIND": "127.0.0.1"}, run_id="0a1b2c",
                       key="/p/0a1b2c", meta={"project": "/p", "role": "coder"})
    assert new and ALL.sessions == {s.id: s} and s.dir == ALL.dir / s.id
    # Its environment is its starter's, not the daemon's: whoever asked first started the daemon.
    assert started == [(s.dir, ["run.sh", "--chat"], "/home/me", {"SANDBOX_WEB_BIND": "127.0.0.1"})]
    assert json.loads((s.dir / "meta.json").read_text()) == {"id": s.id, "ui": "chat", "run_id": "0a1b2c", "key": "/p/0a1b2c",
                                                             "started": s.started, "meta": {"project": "/p", "role": "coder"}, "locks": {}}
    assert s.summary() == {"id": s.id, "ui": "chat", "run_id": "0a1b2c", "key": "/p/0a1b2c", "meta": {"project": "/p", "role": "coder"},
                           "started": s.started, "exit": None, "status": "starting", "ready": False, "title": "", "tool": None,
                           "said": "", "cost": None, "context": None, "waiting": 0, "todos": [], "info": {}, "lost": False,
                           "events": 0}


def test_sessions_without_a_key_are_never_the_same_run():
    a, _ = ALL.start(argv=["x"], cwd="/")
    b, new = ALL.start(argv=["x"], cwd="/")
    assert new and a is not b and len(ALL.sessions) == 2


def test_a_session_there_is_not_is_not_found():
    with pytest.raises(sessions.NotFound, match="no such session"):
        ALL.get("nope")
    s = start()
    assert ALL.get(s.id) is s


def test_a_tool_calls_brief_is_the_first_line_of_each_of_its_texts():
    assert sessions.brief({"command": "  ls -la\nrm x", "content": "x" * 1000, "timeout": 5, "empty": " "}) == {
        "command": "ls -la", "content": "x" * sessions.BRIEF}
    assert sessions.brief("junk") == sessions.brief(None) == {}


def test_a_listener_gets_the_conversation_so_far_then_each_event_and_the_end():
    s = ready(start())
    s.prompt("hi")
    first, q = ALL.listen(s)
    assert first["type"] == "snapshot" and [e["text"] for e in first["events"]] == ["hi"] and first["session"]["id"] == s.id
    say(s, {"type": "notice", "text": "one"})
    s._end(0)
    assert [q.get_nowait() for _ in range(q.qsize())] == [{"type": "notice", "text": "one"}, {"type": "exit", "code": 0}, None]
    ALL.unlisten(s, q)
    assert s.listeners == []
    _, ended = ALL.listen(s)  # an ended one: its conversation, and that is all
    assert ended.get_nowait() is None and s.listeners == []
    assert ALL.listen_once(s)["events"][-1] == {"type": "exit", "code": 0}


def test_a_watcher_is_told_which_sessions_changed_and_which_went():
    first, q = ALL.watch()
    assert first == []
    s = start(effort="high")

    def told():
        return {q.get_nowait() for _ in range(q.qsize())}
    assert told() == {s.id} and ALL.summary(s.id)["info"] == {"effort": "high"}  # started, at the effort it was started at
    ready(s)
    s.prompt("hi")
    say(s, {"type": "delta", "id": "a", "text": "Done."})
    assert told() == {s.id} and ALL.summary(s.id)["said"] == "Done."
    s._end(0)
    assert told() == {s.id} and ALL.summary(s.id)["exit"] == 0
    with ALL.lock:
        ALL.drop(s)
    assert told() == {s.id} and ALL.summary(s.id) is None  # gone
    ALL.unwatch(q)
    start()
    assert told() == set() and ALL.watchers == []


def test_removing_a_container_is_the_sandbox_services_and_says_what_failed(monkeypatch, capsys):
    removed = []

    def remove(run_id):
        removed.append(run_id)
        if run_id == "bad000":
            raise Die("refused: no")
    monkeypatch.setattr(sandbox, "remove", remove)
    sessions.remove_container("0a1b2c")
    sessions.remove_container("bad000")
    assert removed == ["0a1b2c", "bad000"]
    assert "could not remove sandbox-bad000: refused: no" in capsys.readouterr().err


def test_a_session_that_is_no_runs_has_no_container_to_remove(monkeypatch):
    removed = []
    monkeypatch.setattr(sessions.os, "killpg", lambda pid, sig: None)
    monkeypatch.setattr(sessions, "remove_container", removed.append)
    monkeypatch.setattr(sessions, "threading", NS(Thread=Now, Lock=sessions.threading.Lock))
    s, _ = ALL.start(argv=["x"], cwd="/")
    s.stop()
    assert removed == []


def test_what_is_kept_of_the_sessions_follows_home_alone(tmp_path, monkeypatch):
    """INST-141: under this process's HOME, whatever XDG_STATE_HOME says; under another where one is named."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg"))
    s = start()
    assert (tmp_path / ".local/state/claude-sandbox/sessions" / s.id / "meta.json").is_file() and not (tmp_path / "xdg").exists()
    (tmp_path / "other").mkdir()
    assert sessions.Sessions(ALL.dir, home=tmp_path / "other").store.ask("record.list", {"collection": "sessions"}) == []


@pytest.fixture
def spawned(tmp_path, monkeypatch):
    """What subprocess.Popen was asked to start by the real hold(), and the scope words the user's
    systemd answers with (the service interface's job runner asks it: jobs.scopes; None: no systemd)."""
    from services.interface.server import jobs
    started, scope = [], {"words": None}
    monkeypatch.undo()  # the real hold()
    monkeypatch.setattr(jobs, "scopes", lambda environ=None: scope["words"])
    monkeypatch.setattr(jobs, "bus", lambda environ=None: {"XDG_RUNTIME_DIR": "/run/user/7"})
    monkeypatch.setattr(sessions.subprocess, "Popen", lambda cmd, **kw: started.append((cmd, kw)))
    return started, scope


def test_a_session_is_held_by_holder_py_in_a_session_of_its_own_with_its_environment(spawned, tmp_path):
    sessions.hold("/home/me", tmp_path, ["run.sh", "--chat"], "/home", {"A": "1"})
    [(cmd, kw)] = spawned[0]
    assert cmd == [sessions.sys.executable, str(sessions.HOLDER), "/home/me", tmp_path.name, "--", "run.sh", "--chat"]
    assert sessions.HOLDER.name == "holder.py" and sessions.HOLDER.is_file()
    assert (kw["cwd"], kw["env"]) == ("/home", {"A": "1"}) and kw["start_new_session"] and kw["stdin"] == sessions.subprocess.DEVNULL
    assert (tmp_path / "log").exists()


def test_a_session_goes_into_a_scope_of_the_users_systemd_where_it_answers(spawned, tmp_path):
    """SVC-38: the holder in a systemd scope of its own, outside the sandbox service's unit, whatever
    the daemon runs under (a unit or not), with what systemd-run needs to reach the user's systemd."""
    spawned[1]["words"] = ["systemd-run", "--user", "--scope", "--quiet", "--collect"]
    sessions.hold("/home/me", tmp_path, ["true"], tmp_path, {"A": "1"})
    [(cmd, kw)] = spawned[0]
    assert cmd[:6] == ["systemd-run", "--user", "--scope", "--quiet", "--collect", sessions.sys.executable]
    assert kw["env"] == {"XDG_RUNTIME_DIR": "/run/user/7", "A": "1"}


def test_a_session_being_stopped_is_not_stopped_again_as_it_is_removed(monkeypatch):
    """Regression: deleting a running session (stop, then remove) removed its container twice."""
    removed = []
    monkeypatch.setattr(sessions.os, "killpg", lambda pid, sig: None)
    monkeypatch.setattr(sessions, "remove_container", removed.append)
    monkeypatch.setattr(sessions, "threading", NS(Thread=Now, Lock=sessions.threading.Lock))
    s = start("resume", "0a1b2c")
    s.stop()
    ALL.remove(s)
    assert removed == ["0a1b2c"] and ALL.sessions == {}
    other = start("resume", "ffffff")
    ALL.remove(other)  # still running: stopped first
    assert removed == ["0a1b2c", "ffffff"]


def test_a_first_message_is_there_before_anything_the_session_prints_and_only_a_new_ones(monkeypatch):
    """Regression: sent after the session was started, it came after the first lines of its boot,
    which then showed as two entries with the message in between."""
    order = []

    def attach(self, start, tries=100):  # its holder says something the moment it is attached
        self.pid = 4242
        threading.Thread(target=lambda: (self._data(b"Building\n"), order.append("printed"))).start()
    monkeypatch.setattr(sessions.Session, "_attach", attach)
    s, new = ALL.start(argv=["x"], cwd="/", key="k", prompt={"text": "first, please"})
    for _ in range(200):
        if order:
            break
        threading.Event().wait(0.01)
    assert new and [e["type"] for e in s.events] == ["user", "boot"] and s.title == "first, please"
    same, new = ALL.start(argv=["x"], cwd="/", key="k", prompt={"text": "not for a run that is live"})
    assert same is s and not new and [e["type"] for e in s.events].count("user") == 1


# ---- a run on a terminal of its own -----------------------------------------------------------------

def terminal(**kw):
    s, _ = ALL.start(**{"argv": ["run.sh"], "cwd": "/", "ui": "terminal", "run_id": "0a1b2c", "key": "/p/0a1b2c", **kw})
    return s


def test_a_terminal_session_runs_on_a_terminal_of_its_size_and_is_named_by_its_title(held, monkeypatch):
    sized = []
    monkeypatch.setattr(sessions, "hold", lambda home, folder, argv, cwd, env=None, size=None: sized.append(size))
    s = terminal(title="  fix\n the board ", size=[30, 100])
    assert sized == [(30, 100)] and s.summary()["ui"] == "terminal"
    assert (s.title, s.status(), s.shown(), s.summary()["ready"]) == ("fix the board", "working", "working", False)
    terminal(key="other")  # one not told its size: a terminal's usual
    assert sized[-1] == sessions.SIZE
    start()  # a chat is on pipes
    assert sized[-1] is None


@pytest.mark.parametrize("bad, error", [
    ({"size": [0, 80]}, "rows and columns"), ({"size": [24]}, "rows and columns"), ({"size": "24x80"}, "rows and columns"),
    ({"size": [24, 80.5]}, "rows and columns"), ({"title": 7}, "a terminal session has a title"),
    ({"prompt": {"text": "hi"}}, "a terminal session has a title"),
])
def test_a_terminal_session_that_is_not_one_is_refused(held, bad, error):
    with pytest.raises(ValueError, match=error):
        terminal(**bad)
    assert held == []


def test_what_a_terminal_session_prints_goes_to_whoever_is_attached_and_nothing_is_kept(held):
    s = terminal()
    (s.dir / "out").write_bytes(b"printed before anyone attached, ")  # as its holder keeps it
    s._data(b"printed before anyone attached, ")
    first, q = ALL.listen(s)
    assert first == {"type": "terminal", "printed": base64.b64encode(b"printed before anyone attached, ").decode(),
                     "offset": 32, "session": s.summary()}
    with open(s.dir / "out", "ab") as out:
        out.write(sessions.RS + b'{"type": "ready"}\n\x1b[2J')
    s._data(sessions.RS + b'{"type": "ready"}\n\x1b[2J')  # bytes, whatever they are: nothing of them is understood
    assert q.get_nowait() == sessions.RS + b'{"type": "ready"}\n\x1b[2J' and s.events == [] and s.ready is False
    assert s.offset == len((s.dir / "out").read_bytes())
    assert base64.b64decode(ALL.listen(s, 5)[0]["printed"]) == b"\n\x1b[2J"  # the last of it
    assert base64.b64decode(ALL.listen(s, None)[0]["printed"]).startswith(b"printed before")  # or all of it
    with open(s.dir / "out", "ab") as out:
        out.write(b"written by its holder, not handed on yet")
    assert len(base64.b64decode(ALL.listen(s, None)[0]["printed"])) == s.offset  # not a byte ahead of what follows
    # Someone attaching anew, who saw its first 32 bytes: the rest, whatever `most` says.
    again = ALL.listen(s, 3, since=32)[0]
    assert base64.b64decode(again["printed"]) == sessions.RS + b'{"type": "ready"}\n\x1b[2J' and again["offset"] == s.offset
    assert ALL.listen(s, since=10 ** 9)[0]["printed"] == "" and ALL.listen(s, since=-5)[0]["offset"] == s.offset
    s._end(3)
    assert [q.get_nowait() for _ in range(q.qsize())] == [{"type": "exit", "code": 3}, None] and s.status() is None


def test_what_is_typed_and_the_terminals_size_go_to_its_holder(held):
    s = terminal()
    s.type(b"ls\r\x03")
    s.resize(40, 120)
    s.resize(0, 120)  # not a size
    s.resize("40", 120)
    assert s.ctl == [{"in": base64.b64encode(b"ls\r\x03").decode()}, {"size": [40, 120]}]
    s._end(0)
    s.type(b"x")
    s.resize(40, 120)
    assert len(s.ctl) == 2  # ended: nobody to tell
    chat = start()
    chat.type(b"x")
    chat.resize(40, 120)
    assert "ctl" not in chat.__dict__  # a chat takes prompts, not keys


def test_a_terminal_session_takes_nothing_of_a_chat():
    s = terminal()
    for ask in (lambda: s.prompt("hi"), lambda: s.tell({"type": "interrupt"}), lambda: s.side(None, "why?")):
        with pytest.raises(sessions.Conflict, match="runs in a terminal"):
            ask()
    assert "ctl" not in s.__dict__ and s.events == []


def test_a_run_resumed_the_other_way_takes_over_the_name_and_nothing_of_a_conversation():
    """Regression: a terminal run always shows as working, so a chat that resumed one told its
    agent it had been stopped mid-turn; and a terminal that resumed a chat was refused its prompts."""
    was = terminal(title="in a terminal")
    was._end(0)
    chat = ready(start("resume", "0a1b2c"))
    assert (chat.title, chat.resuming, sent(chat)) == ("in a terminal", None, [])
    chat.prompt("typed, never sent")
    other = start("resume", "ffffff", task="waiting")
    other._end(0)
    again = terminal(run_id="ffffff", key="/p/ffffff")
    assert again.title == "waiting" and again.waiting == [] and "ctl" not in again.__dict__


def test_a_terminal_session_is_taken_back_as_one_by_the_next_daemon(held):
    s = terminal(title="kept")
    s._data(b"x" * 10)
    ALL.save()
    after = sessions.Sessions(ALL.dir)
    after.restore()
    [back] = after.sessions.values()
    assert (back.ui, back.title, back.offset, back.status()) == ("terminal", "kept", 10, "working")


def test_a_terminals_holder_is_asked_for_a_terminal_of_that_size(spawned, tmp_path, monkeypatch):
    monkeypatch.delenv("INVOCATION_ID", raising=False)
    sessions.hold("/home/me", tmp_path, ["run.sh"], "/home", size=(30, 100))
    [(cmd, _)] = spawned[0]
    assert cmd == [sessions.sys.executable, str(sessions.HOLDER), "/home/me", tmp_path.name, "--pty", "30x100", "--", "run.sh"]


def test_a_holder_that_went_without_telling_left_how_it_ended_written_down(monkeypatch, tmp_path):
    """Regression: a holder that told another client and left was taken for killed (-1)."""
    monkeypatch.setattr(sessions.Session, "_attach", ATTACH)
    s = sessions.Session.__new__(sessions.Session)
    s.all, s.lock = ALL, ALL.lock
    s.id, s.ui, s.run_id, s.dir = "x", "chat", "0a1b2c", ALL.dir / "x"
    s._fresh()
    s.dir.mkdir(parents=True)
    holder = socket.socket(socket.AF_UNIX)
    bind(holder, s.dir)
    holder.listen()
    (s.dir / "pid").write_text("99")
    s.exit = None
    ALL.sessions[s.id] = s
    s._attach(0)
    c, _ = holder.accept()
    (s.dir / "exit").write_text("6")
    c.close()  # gone, without a word to us
    for _ in range(200):
        if s.exit is not None:
            break
        threading.Event().wait(0.02)
    assert s.exit == 6
    holder.close()


def test_a_pick_once_ready_reaches_the_agent_and_shows_at_once():
    """WEB-216: its next turn runs on it, as the agent takes commands in order; the effort a page
    checks next is then the picked model's."""
    s = ready(start())
    s.tell({"type": "model", "id": "opus"})
    s.tell({"type": "effort", "level": "max"})
    assert sent(s) == [{"type": "model", "id": "opus"}, {"type": "effort", "level": "max"}]
    assert (s.info["model"], s.info["effort"], s.pending) == ("opus", "max", {})
    s._end(0)
    s.tell({"type": "model", "id": "haiku"})  # an ended one takes none
    assert s.info["model"] == "opus"


@pytest.fixture
def systemd(monkeypatch):
    """systemd-run on the PATH, answering each manager with the exit codes given; scope() asked anew."""
    units = {"--user": 0, "": 0}
    monkeypatch.setattr(sessions, "scoped", [])
    monkeypatch.setattr(sessions.shutil, "which", lambda _: "/usr/bin/systemd-run")
    monkeypatch.setattr(sessions.subprocess, "run", lambda cmd, **_: NS(returncode=units["--user" if "--user" in cmd else ""]))
    return units


def test_what_runs_under_a_unit_starts_outside_it_in_a_scope_of_its_manager(systemd, monkeypatch, capsys):
    """scope(), what the polling service's client starts it with (a driver's unit: its own scope, the user's
    manager, else the system's; none outside a unit, and none where neither answers, said)."""
    monkeypatch.delenv("INVOCATION_ID", raising=False)
    assert sessions.scope() == []
    monkeypatch.setattr(sessions, "scoped", [])
    monkeypatch.setenv("INVOCATION_ID", "x")
    assert sessions.scope() == ["systemd-run", "--user", "--scope", "--quiet", "--collect", "--"]
    monkeypatch.setattr(sessions, "scoped", [])
    systemd["--user"] = 1
    assert sessions.scope()[:2] == ["systemd-run", "--scope"]
    monkeypatch.setattr(sessions, "scoped", [])
    systemd[""] = 1
    assert sessions.scope() == [] and "KillMode=process" in capsys.readouterr().err
