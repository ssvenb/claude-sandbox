"""The web server's sessions (drivers/web/domain/sessions.py) on the session daemon: chats on a
stand-in run.sh under real holders, from boot to their end, stopped and resumed, through a restart
of the server and a machine that went down. The daemon itself, as a process of its own, is the
sandbox service's to test (src/services/sandbox/tests/integration/test_sessions.py).
"""
import json
import os
import signal
import threading
import time
from pathlib import Path

import pytest
from acceptance.services import until
from domain import errors, sessions, state
from support.demos import demo_plugin
from support.locks import Watched
from support.records import keep
from support.standins import AN_AGENT
from support.web import restart, sent_prompts

from interfaces.driver.host import config, runs
from interfaces.driver.host import sessions as held
from services.sandbox.host import sessions as service


def test_prompts_typed_while_the_sandbox_starts_wait_and_reach_the_agent_in_order(chat):
    (chat.tmp / "hold").touch()  # its agent not started until both are typed
    s = chat(task="first, please")  # a task is simply the first message
    assert (s.shown(), s.json(s.records())["title"]) == ("starting", "first, please")
    s.prompt("then ask me")
    real = chat.real(s)
    assert [(e["text"], e.get("queued")) for e in real.events if e["type"] == "user"] == [
        ("first, please", True), ("then ask me", True)]
    assert s.json(s.records())["waiting"] == 2 and not (chat.tmp / "commands").exists()  # nothing sent yet
    (chat.tmp / "hold").unlink()
    commands = chat.tmp / "commands"  # what the stand-in agent was sent, as it reads it; that it has a prompt, the daemon hears by itself
    chat.until(s, lambda r: r.ready and commands.exists() and len(commands.read_text().splitlines()) == 2 and not any(e.get("queued") for e in r.events))
    sent = [json.loads(line) for line in commands.read_text().splitlines()]
    assert sent == [{"type": "prompt", "text": "first, please"}, {"type": "prompt", "text": "then ask me"}]
    assert not any(e.get("queued") for e in real.events) and s.json(s.records())["waiting"] == 0
    chat.until(s, lambda r: r.status() == "question")
    assert s.shown() == "question" and s.json(s.records())["model"] == "fable"
    boot = "\n".join(e["text"] for e in real.events if e["type"] == "boot")  # a message typed meanwhile sits in between
    assert "🤖 Agent: " in boot and "Cloning into /workspace" in boot
    assert [c["name"] for c in s.info["commands"]][0] == "compact"


def test_a_chat_stopped_mid_turn_carries_on_when_resumed(chat):
    s = chat(task="long")
    chat.until(s, lambda r: r.status() == "working")
    s.stop()  # even the user's Stop: it carries on when resumed
    chat.until(s, lambda r: r.exit is not None)
    assert s.exit is not None and s.shown() is None
    again = chat("resume", s.run_id)
    assert list(state.sessions) == [again.id]  # a run is one session, however often it is resumed
    real = chat.until(again, lambda r: r.ready and len(sent_prompts(chat)) == 2)
    assert sent_prompts(chat)[0] == "long"
    carry = sent_prompts(chat)[1]
    assert carry.startswith("<session-resumed>") and "while you were working on your turn" in carry
    assert real.resuming is None and any(e["type"] == "notice" and "carries on" in e["text"] for e in real.events)


def test_a_resumed_chat_runs_on_the_model_and_effort_last_picked_in_its_composer(chat, monkeypatch):
    """SET-75, WEB-216: kept with the run, told its agent ahead of anything else when it is resumed;
    one it no longer offers is a warning naming it, and it stays on its own (WEB-219)."""
    s = chat()
    chat.until(s, lambda r: r.ready)
    s.pick("effort", "high")
    s.pick("model", "opus")
    commands = chat.tmp / "commands"
    chat.until(s, lambda r: r.info.get("model") == "opus" and commands.exists() and len(commands.read_text().splitlines()) == 2)
    s.stop()
    chat.until(s, lambda r: r.exit is not None)
    commands.unlink()
    again = chat("resume", s.run_id)
    real = chat.until(again, lambda r: r.ready and commands.exists() and len(commands.read_text().splitlines()) == 2)
    assert [json.loads(line) for line in commands.read_text().splitlines()] == [
        {"type": "model", "id": "opus"}, {"type": "effort", "level": "high"}]
    assert (real.info["model"], real.info["effort"]) == ("opus", "high")
    # The model it last ran with, no longer offered by the time it is resumed.
    config.pick(dict(os.environ), s.run_id, "model", "fable-old")
    again.stop()
    chat.until(again, lambda r: r.exit is not None)
    third = chat("resume", s.run_id)
    real = chat.until(third, lambda r: any(e["type"] == "notice" and "fable-old" in e["text"] for e in r.events))
    chat.until(third, lambda r: r.info.get("model") == "fable")
    assert [e["text"] for e in real.events if e["type"] == "notice" and "fable-old" in e["text"]] == [
        "The model fable-old is no longer offered: this session runs on fable."]


def test_a_resumed_chat_whose_start_model_is_no_longer_offered_warns_and_runs_on_its_own(chat, monkeypatch):
    """WEB-219 with no pick: the model it started on (its pin, as run.sh kept it) is told its agent,
    which no longer offers it: a warning naming it, and it stays on the model it runs on."""
    s = chat()
    chat.until(s, lambda r: r.ready)
    s.stop()
    chat.until(s, lambda r: r.exit is not None)
    keep(dict(os.environ), s.run_id, {"agent": "an-agent", "profile": "", "model": "an-agent-old-1", "effort": ""})
    again = chat("resume", s.run_id)
    real = chat.until(again, lambda r: any(e["type"] == "notice" and "an-agent-old-1" in e["text"] for e in r.events))
    chat.until(again, lambda r: r.info.get("model") == "fable")
    assert [e["text"] for e in real.events if e["type"] == "notice" and "an-agent-old-1" in e["text"]] == [
        "The model an-agent-old-1 is no longer offered: this session runs on fable."]


def holder_of(sid: str) -> int:
    """The process that holds the session (holder.py HOME ADDRESSES SESSION …)."""
    for file in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            argv = file.read_bytes().split(b"\0")
        except OSError:
            continue
        if sid.encode() in argv and any(a.endswith(b"holder.py") for a in argv):
            return int(file.parent.name)
    raise AssertionError(f"session {sid} has no holder")


def test_a_chat_killed_with_the_machine_is_resumed_by_the_next_server_and_carries_on(chat):
    """WEB-37, SBX-34: the daemon that comes up with the machine shows the chat as running until it has heard that its container is gone;
    the server that came up with it resumes the chat once the daemon says that it is lost."""
    s = chat(task="long")
    chat.until(s, lambda r: r.status() == "working")
    served = chat.daemon
    after = service.Sessions(served.dir, home=served.home, starts=served._launching, absent=served._never_connected, over=served._over)
    after.restore()  # the daemon that comes up with the machine
    served.sessions = served.all = after
    state.sessions.clear()
    sessions.restore()  # and the server with it
    assert state.sessions[s.id].exit is None  # not known to be lost yet
    os.kill(holder_of(s.id), signal.SIGKILL)  # before it can say how its process ended: the container's end takes that along

    def resumed():
        with state.lock:
            return next((b for b in state.sessions.values() if b.run_id == s.run_id and b.id != s.id and b.exit is None), None)
    back = until(resumed, 20, 0.02)
    assert back is not None and back.kind == "resume" and len(state.sessions) == 1  # it took the ended one's place
    chat.until(back, lambda r: len(sent_prompts(chat)) == 2)
    assert "while you were working on your turn" in sent_prompts(chat)[1]
    back.stop()
    chat.until(back, lambda r: r.exit is not None)


def test_a_chat_runs_on_through_a_restart_of_the_server(chat):
    s = chat(task="change it")
    chat.until(s, lambda r: r.ready)
    back = restart()[s.id]  # perhaps mid-turn: the session is the daemon's, the server only asks again
    assert back is not s and (back.title, back.project, back.run_id) == ("change it", str(chat.tmp), s.run_id)
    real = chat.until(back, lambda r: r.status() == "idle" and any(e["type"] == "turn" for e in r.events))
    assert (back.title, back.ready, back.exit) == ("change it", True, None)
    assert [e["type"] for e in real.events].count("user") == 1 and [e["type"] for e in real.events].count("turn") == 1
    back.prompt("ask me")  # and it takes prompts as before
    chat.until(back, lambda r: r.status() == "question")
    for _ in range(250):  # the server follows the daemon: what it shows comes by itself
        with state.lock:
            if back.shown() == "question":
                break
        time.sleep(0.02)
    assert back.shown() == "question"
    back.stop()
    chat.until(back, lambda r: r.exit is not None)
    again = restart()[s.id]  # an ended one stays listed, to read and resume
    assert again.exit is not None and again.title == "change it"
    first, following, stream = again.events()
    assert first["events"][-1]["type"] == "exit" and list(following) == [{"end": True}]
    stream.close()


def test_a_project_groups_session_runs_as_a_projects_does(chat):
    """An orchestrator: run.sh is given the group instead of a project, and the chat goes on as any."""
    s = sessions.start("", "run", None, "split it up", group="work")
    real = chat.until(s, lambda r: r.ready and len(sent_prompts(chat)) == 1)
    assert (real.key, real.meta["group"]) == (f"@work/{s.run_id}", "work") and sent_prompts(chat) == ["split it up"]
    assert (s.json(s.records())["project"], s.json(s.records())["group"], s.json(s.records())["workspace"], s.json(s.records())["plugins"]) == ("", "work", None, [])
    s.stop()
    chat.until(s, lambda r: r.exit is not None)


# --- one demo per branch ----------------------------------------------------------------------------

@pytest.fixture
def demos(chat, monkeypatch):
    """Project app (group work), whose plugin with-demo has a demo port; roles coder (`demo` on) and reviewer."""
    demo_plugin(chat.tmp / "plugins", monkeypatch)
    tmp = Path(os.environ["HOME"], ".config/claude-sandbox")  # in the place of the services that keep it (support/entered.py)
    (tmp / "projects").mkdir(parents=True)
    (tmp / "projects/app.json").write_text(json.dumps({"group": "work", "plugins": {
        "with-demo": {"enabled": True, "command": "npm run dev -- --host 0.0.0.0", "port": 5173}}}))
    (tmp / "groups").mkdir()
    (tmp / "groups/work.json").write_text(json.dumps({"agent": AN_AGENT}))
    (tmp / "settings.json").write_text(json.dumps({"groups": ["work"]}))
    (tmp / "roles.json").write_text(json.dumps({"coder": {"label": "Coder", "demo": True}, "reviewer": {"label": "Reviewer"}}))
    monkeypatch.setattr(runs, "plan_of", chat.plans.real)  # it is a project there is
    return chat


def test_DEV_89_DEV_90_a_branch_has_one_running_session_with_a_demo_until_it_ends(demos):
    """Started on the branch, a second coder there is refused
    (nothing of it started, nothing listed), a reviewer (no demo) is not, and once the first has ended the
    branch is free again."""
    first = sessions.start("app", "run", None, "build it", role="coder", branch="fix/x")
    real = demos.until(first, lambda r: r.ready)
    assert real.meta["demo"] is True
    first.taken(real.summary())
    with pytest.raises(errors.Conflict) as refused:
        sessions.start("app", "run", None, "build it again", role="coder", branch="fix/x")
    assert str(refused.value).startswith(
        f"The demo of branch fix/x of app is held by another session: run {first.run_id}, role coder, “build it”")
    assert [s.id for s in state.sessions.values()] == [first.id] and len(demos.daemon.all.sessions) == 1
    review = sessions.start("app", "run", None, "review it", role="reviewer", branch="fix/x")  
    other = sessions.start("app", "run", None, "build that", role="coder", branch="fix/y")  # another branch
    assert "demo" not in demos.real(review).meta and demos.real(other).meta["demo"] is True
    first.stop()
    demos.until(first, lambda r: r.exit is not None)
    again = sessions.start("app", "run", None, "build it again", role="coder", branch="fix/x")
    assert demos.until(again, lambda r: r.exit is None).meta["branch"] == "fix/x"


def test_a_resumed_session_takes_its_branchs_demo_lock_and_is_refused_where_another_holds_it(demos):
    """An ended session on a branch is not resumed while another session holds its demo."""
    first = sessions.start("app", "run", None, "build it", role="coder", branch="fix/x")
    demos.until(first, lambda r: r.ready)
    first.stop()
    demos.until(first, lambda r: r.exit is not None)
    holder = sessions.start("app", "run", None, "take over", role="coder", branch="fix/x")
    with pytest.raises(errors.Conflict, match=f"branch fix/x of app is held by another session: run {holder.run_id}"):
        sessions.start("app", "resume", first.run_id)
    assert state.sessions[first.id].exit is not None  # the ended one stays, to resume later
    holder.stop()
    demos.until(holder, lambda r: r.exit is not None)
    assert demos.until(sessions.start("app", "resume", first.run_id), lambda r: r.exit is None).meta["kind"] == "resume"


def test_a_session_on_a_branch_of_its_own_holds_it_once_it_carries_its_runs_id(demos):
    """A session started on another's per-run branch contends with that session."""
    own = sessions.start("app", "run", None, "build it", role="coder")
    demos.until(own, lambda r: r.ready)
    pushed = f"a-prefix/20261209-{own.run_id}"
    with pytest.raises(errors.Conflict) as refused:
        sessions.start("app", "run", None, "help", role="coder", branch=pushed)
    assert str(refused.value).startswith(f"The demo of branch {pushed} of app is held by another session: run {own.run_id}, role coder")
    sessions.start("app", "run", None, "a branch of mine", role="coder")  # its own branch: refused nothing


def test_a_run_of_its_own_branch_resumed_while_another_session_holds_that_branch_is_refused_naming_it(demos):
    """The other way round: the resumed run does not know its branch; the holder, started on it, does."""
    own = sessions.start("app", "run", None, "build it", role="coder")
    demos.until(own, lambda r: r.ready)
    own.stop()
    demos.until(own, lambda r: r.exit is not None)
    pushed = f"a-prefix/20261209-{own.run_id}"
    helper = sessions.start("app", "run", None, "help", role="coder", branch=pushed)
    with pytest.raises(errors.Conflict) as refused:
        sessions.start("app", "resume", own.run_id)
    assert str(refused.value).startswith(
        f"The demo of branch {pushed} of app is held by another session: run {helper.run_id}, role coder, “help”")


def test_DEV_88_of_a_web_start_and_another_drivers_at_once_on_one_branch_one_starts(demos, monkeypatch):
    """Across drivers: the web UI's start and one of another driver (an orchestrator's, run.sh's:
    the driver interface's own client of the daemon), which the web server's lock does not order. The
    web's is held as its container is to be started until the other has found the daemon's lock held (or got
    past the check, as it would if the check and the start were apart); then it goes on."""
    entered, arrived, go = threading.Event(), threading.Event(), threading.Event()
    demos.daemon.all.lock = Watched(demos.daemon.all.lock, arrived)
    starts = demos.daemon.all.starts

    def starting(*a):
        if entered.is_set():
            arrived.set()
        else:
            entered.set()
            assert go.wait(10)
        return starts(*a)
    monkeypatch.setattr(demos.daemon.all, "starts", starting)
    results = {}

    def web():
        results["web"] = sessions.start("app", "run", None, "build it", role="coder", branch="fix/x")

    def other():
        try:
            results["other"] = held.connect().run("app", "run", "fedcba", role="coder", branch="fix/x", task="me too")
        except held.Conflict as e:
            results["other"] = e
        arrived.set()
    first, second = threading.Thread(target=web), threading.Thread(target=other)
    first.start()
    assert entered.wait(10)
    second.start()
    assert arrived.wait(10)
    go.set()
    for t in (first, second):
        t.join(20)
    assert isinstance(results["web"], sessions.Session) and isinstance(results["other"], held.Conflict)
    assert str(results["other"]).startswith(f"The demo of branch fix/x of app is held by another session: run {results['web'].run_id}")
    assert [s.run_id for s in demos.daemon.all.live()] == [results["web"].run_id]
