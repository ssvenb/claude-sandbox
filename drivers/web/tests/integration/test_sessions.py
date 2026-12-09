"""The web server's sessions (drivers/web/domain/sessions.py) on the session daemon: chats on a
stand-in run.sh under real holders, from boot to their end, stopped and resumed, through a restart
of the server and a machine that went down. The daemon itself, as a process of its own, is the
sandbox service's to test (src/services/tests/integration/test_sessions.py).
"""
import json
import os
import signal
import threading
import time
from pathlib import Path

import pytest
from domain import errors, sessions, state
from support.web import restart, sent_prompts

from services.sandbox.host import sessions as service


def test_prompts_typed_while_the_sandbox_starts_wait_and_reach_the_agent_in_order(chat, monkeypatch):
    monkeypatch.setenv("STUB_BOOT", "0.2")
    s = chat(task="first, please")  # a task is simply the first message
    assert (s.shown(), s.json()["title"]) == ("starting", "first, please")
    s.prompt("then ask me")
    real = chat.real(s)
    assert [(e["text"], e.get("queued")) for e in real.events if e["type"] == "user"] == [
        ("first, please", True), ("then ask me", True)]
    assert s.json()["waiting"] == 2 and not (chat.tmp / "commands").exists()  # nothing sent yet
    commands = chat.tmp / "commands"  # what the stand-in agent was sent, as it reads it
    chat.until(s, lambda r: r.ready and commands.exists() and len(commands.read_text().splitlines()) == 2)
    sent = [json.loads(line) for line in commands.read_text().splitlines()]
    assert sent == [{"type": "prompt", "text": "first, please"}, {"type": "prompt", "text": "then ask me"}]
    assert not any(e.get("queued") for e in real.events) and s.json()["waiting"] == 0
    chat.until(s, lambda r: r.status() == "question")
    assert s.shown() == "question" and s.json()["model"] == "fable"
    boot = "\n".join(e["text"] for e in real.events if e["type"] == "boot")  # a message typed meanwhile sits in between
    assert "🤖 Agent: claude" in boot and "Cloning into /workspace" in boot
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


def test_a_chat_killed_with_the_machine_is_resumed_by_the_next_server_and_carries_on(chat):
    s = chat(task="long")
    real = chat.until(s, lambda r: r.status() == "working")
    with chat.daemon.all.lock:  # a reboot: the daemon, the holder and the sandbox go at once, without a word
        real._data = real._end = real.save = real.close = lambda *_: None
        real.sock.shutdown(service.socket.SHUT_RDWR)
        holder = int(Path(f"/proc/{real.pid}/stat").read_text().rsplit(")", 1)[1].split()[1])  # its child's parent
        os.kill(holder, signal.SIGKILL)  # first, so it cannot say how its child ended
        os.killpg(real.pid, signal.SIGKILL)  # the sandbox: a group of its own
    for _ in range(100):
        try:
            os.kill(real.pid, 0)
            time.sleep(0.02)
        except ProcessLookupError:
            break
    assert not (real.dir / "exit").exists()
    after = service.Sessions(chat.daemon.dir)  # the daemon that comes up with the machine
    after.restore()
    chat.daemon.sessions = chat.daemon.all = after
    assert [(x["exit"], x["lost"]) for x in after.list()] == [(-1, True)]
    state.sessions.clear()
    sessions.restore()  # and the server after it: it resumes what was lost
    for _ in range(250):
        with state.lock:
            back = next((b for b in state.sessions.values() if b.run_id == s.run_id and b.exit is None), None)
        if back:
            break
        time.sleep(0.02)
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
    assert (s.json()["project"], s.json()["group"], s.json()["workspace"], s.json()["plugins"]) == ("", "work", None, [])
    s.stop()
    chat.until(s, lambda r: r.exit is not None)


# --- one demo per branch (DEV-80..DEV-92) -----------------------------------------------------------

@pytest.fixture
def demos(chat, monkeypatch):
    """Project app (group work), whose dev-server has a demo port; roles coder (`demo` on) and reviewer."""
    tmp = chat.tmp
    (tmp / "projects").mkdir()
    (tmp / "projects/app.json").write_text(json.dumps({"group": "work", "plugins": {
        "dev-server": {"enabled": True, "command": "npm run dev -- --host 0.0.0.0", "port": 5173}}}))
    (tmp / "settings.json").write_text(json.dumps({"groups": ["work"]}))
    (tmp / "roles.json").write_text(json.dumps({"coder": {"label": "Coder", "demo": True}, "reviewer": {"label": "Reviewer"}}))
    for name, value in (("SANDBOX_PROJECTS_DIR", tmp / "projects"), ("SANDBOX_SETTINGS_FILE", tmp / "settings.json"),
                        ("SANDBOX_ROLES_FILE", tmp / "roles.json"), ("SANDBOX_GROUPS_DIR", tmp / "groups")):
        monkeypatch.setenv(name, str(value))
    return chat


def test_a_branch_has_one_running_session_with_a_demo_until_it_ends(demos):
    """DEV-80, DEV-81, DEV-83, DEV-84, DEV-89, DEV-90: started on the branch, a second coder there is refused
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
    review = sessions.start("app", "run", None, "review it", role="reviewer", branch="fix/x")  # DEV-89
    other = sessions.start("app", "run", None, "build that", role="coder", branch="fix/y")  # another branch
    assert "demo" not in demos.real(review).meta and demos.real(other).meta["demo"] is True
    first.stop()
    demos.until(first, lambda r: r.exit is not None)
    again = sessions.start("app", "run", None, "build it again", role="coder", branch="fix/x")
    assert demos.until(again, lambda r: r.exit is None).meta["branch"] == "fix/x"


def test_a_resumed_session_takes_its_branchs_demo_lock_and_is_refused_where_another_holds_it(demos):
    """DEV-81, DEV-83: an ended session on a branch is not resumed while another session holds its demo."""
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
    """DEV-82: a session started on another's per-run branch contends with that session."""
    own = sessions.start("app", "run", None, "build it", role="coder")
    demos.until(own, lambda r: r.ready)
    with pytest.raises(errors.Conflict, match=f"run {own.run_id}, role coder"):
        sessions.start("app", "run", None, "help", role="coder", branch=f"claude-code/20261209-{own.run_id}")
    sessions.start("app", "run", None, "a branch of mine", role="coder")  # its own branch: refused nothing


def test_of_two_sessions_with_a_demo_started_on_one_branch_at_once_one_starts(demos):
    """DEV-88."""
    results = []

    def one(task):
        try:
            results.append(sessions.start("app", "run", None, task, role="coder", branch="fix/x"))
        except errors.Conflict as e:
            results.append(e)
    threads = [threading.Thread(target=one, args=(f"build {n}",)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(20)
    started = [r for r in results if isinstance(r, sessions.Session)]
    assert len(results) == 4 and len(started) == 1 and len(demos.daemon.all.sessions) == 1
