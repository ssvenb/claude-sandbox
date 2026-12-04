"""The web server's sessions (drivers/web/domain/sessions.py): chats on a stand-in run.sh, from boot to
their end, stopped and resumed, through a restart of the server.
"""
import json
import os
import signal
import socket
import time
from pathlib import Path

from domain import (
    sessions,
    state,
)
from support.web import restart, sent_prompts


def test_prompts_typed_while_the_sandbox_starts_wait_and_reach_the_agent_in_order(chat, monkeypatch):
    monkeypatch.setenv("STUB_BOOT", "0.2")
    s = chat(task="first, please")  # a task is simply the first message
    assert (s.status(), s.json()["title"]) == ("starting", "first, please")
    s.prompt("then ask me")
    assert [(e["text"], e.get("queued")) for e in s.events if e["type"] == "user"] == [
        ("first, please", True), ("then ask me", True)]
    assert s.json()["waiting"] == 2 and not (chat.tmp / "commands").exists()  # nothing sent yet
    commands = chat.tmp / "commands"  # what the stand-in agent was sent, as it reads it
    chat.until(s, lambda s: s.ready and commands.exists() and len(commands.read_text().splitlines()) == 2)
    sent = [json.loads(line) for line in commands.read_text().splitlines()]
    assert sent == [{"type": "prompt", "text": "first, please"}, {"type": "prompt", "text": "then ask me"}]
    assert not any(e.get("queued") for e in s.events) and s.json()["waiting"] == 0
    chat.until(s, lambda s: s.status() == "question")
    boot = next(e for e in s.events if e["type"] == "boot")
    assert "🤖 Agent: claude" in boot["text"] and "Cloning into /workspace" in boot["text"]  # one entry, every line
    assert s.info["model"] == "fable" and [c["name"] for c in s.info["commands"]][0] == "compact"


def test_a_chat_stopped_mid_turn_carries_on_when_resumed(chat):
    s = chat(task="long")
    chat.until(s, lambda s: s.status() == "working")
    s.stop()  # even the user's Stop: it carries on when resumed
    chat.until(s, lambda s: s.exit is not None)
    again = chat("resume", s.run_id)
    assert list(state.sessions) == [again.id]  # a run is one session, however often it is resumed
    chat.until(again, lambda s: s.ready and len(sent_prompts(chat)) == 2)
    assert sent_prompts(chat)[0] == "long"
    carry = sent_prompts(chat)[1]
    assert carry.startswith("<session-resumed>") and "while you were working on your turn" in carry
    assert again.resuming is None and any(e["type"] == "notice" and "carries on" in e["text"] for e in again.events)


def test_a_chat_killed_with_the_machine_is_resumed_by_the_next_server_and_carries_on(chat):
    s = chat(task="long")
    chat.until(s, lambda s: s.status() == "working")
    with state.lock:  # a reboot: the server, the holder and the sandbox go at once, without a word
        s.save()
        s._data = s._end = s.save = s.close = lambda *_: None
        s.sock.shutdown(socket.SHUT_RDWR)
        holder = int(Path(f"/proc/{s.pid}/stat").read_text().rsplit(")", 1)[1].split()[1])  # its child's parent
        os.kill(holder, signal.SIGKILL)  # first, so it cannot say how its child ended
        os.killpg(s.pid, signal.SIGKILL)  # the sandbox: a group of its own
        state.sessions.clear()
    for _ in range(100):
        try:
            os.kill(s.pid, 0)
            time.sleep(0.02)
        except ProcessLookupError:
            break
    assert not (s.dir / "exit").exists()
    s.exit = -1  # what the old server knew of it is gone with it
    sessions.restore()
    for _ in range(250):
        with state.lock:
            back = next((b for b in state.sessions.values() if b.run_id == s.run_id and b.exit is None), None)
        if back:
            break
        time.sleep(0.02)
    assert back is not None and back.kind == "resume" and len(state.sessions) == 1  # it took the ended one's place
    chat.until(back, lambda s: len(sent_prompts(chat)) == 2)
    assert "while you were working on your turn" in sent_prompts(chat)[1]
    back.stop()
    chat.until(back, lambda s: s.exit is not None)


def test_a_chat_that_ended_by_itself_while_no_server_listened_stays_ended(chat):
    s = chat(task="now exit")
    with state.lock:
        s.save()
        s._data = s._end = s.save = s.close = lambda *_: None
        s.sock.shutdown(socket.SHUT_RDWR)
        state.sessions.clear()
    for _ in range(250):
        if (s.dir / "exit").exists():
            break
        time.sleep(0.02)
    sessions.restore()
    time.sleep(0.3)
    assert [(b.id, b.exit) for b in state.sessions.values()] == [(s.id, 3)]


def test_a_chat_runs_on_through_a_restart_of_the_server(chat):
    s = chat(task="change it")
    chat.until(s, lambda s: s.ready)
    s.title = "Keep me"
    back = restart()[s.id]  # perhaps mid-turn: what it said meanwhile is caught up on, once
    chat.until(back, lambda s: s.status() == "idle" and any(e["type"] == "turn" for e in s.events))
    assert (back.title, back.ready, back.exit) == ("Keep me", True, None)
    assert [e["type"] for e in back.events].count("user") == 1 and [e["type"] for e in back.events].count("turn") == 1
    assert next(e for e in back.events if e.get("id") == "a1")["text"].startswith("Done with “change it”.")
    back.prompt("ask me")  # and it takes prompts as before
    chat.until(back, lambda s: s.status() == "question")
    back.stop()
    chat.until(back, lambda s: s.exit is not None)
    again = restart()[s.id]  # an ended one stays listed, to read and resume
    assert again.exit is not None and again.title == "Keep me" and again.events[-1]["type"] == "exit"
