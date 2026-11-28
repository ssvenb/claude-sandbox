"""The web server's sessions (src/server/domain/sessions.py): chats on a stand-in run.sh, from boot to
their end, stopped and resumed, through a restart of the server.
"""
import json
import os
import queue
import shutil
import signal
import socket
import subprocess
import sys
import time
import pytest
from pathlib import Path
from conftest import REPO
sys.path.insert(0, str(REPO / "src/server"))
from domain import plugins  # noqa: E402
from domain import sessions  # noqa: E402
from domain import state  # noqa: E402
from domain import system  # noqa: E402
from infra import processes  # noqa: E402
from web_support import PNG, chat, restart, sent_prompts, session_folders  # noqa: E402,F401 (fixtures among them)


def test_sandbox_sessions_run_run_sh_under_an_id_the_ui_knows():
    run = [str(REPO / "run.sh"), "--project", "app"]
    assert processes.command("app", "run", "0a1b2c") == [*run, "--run-id", "0a1b2c", "--chat"]  # a chat, its task its first prompt
    assert processes.command("app", "resume", "0a1b2c") == [*run, "--resume", "0a1b2c", "--chat"]
    assert processes.command("app", "run", "0a1b2c", {"GH_AUTH": "reviewer"})[-3:] == ["--chat", "--set", "GH_AUTH=reviewer"]
    for kind, run_id, task in (("resume", "0a1b2c", "x"), ("run", None, 7),
                               ("run", None, "  ")):
        with pytest.raises(ValueError, match="a task starts a new run"):
            sessions.start("/p", kind, run_id, task)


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


def test_model_and_effort_picked_while_the_sandbox_starts_reach_the_agent_before_the_first_prompt(chat, monkeypatch):
    monkeypatch.setenv("STUB_BOOT", "0.2")
    s = chat(task="go")
    assert "models" not in s.info  # this project's agent has not said yet what it offers
    s.tell({"type": "model", "id": "haiku"})
    s.tell({"type": "model", "id": "opus"})  # the last pick wins
    s.tell({"type": "effort", "level": "high"})
    assert (s.info["model"], s.info["effort"]) == ("opus", "high")  # a page opened now shows the picks
    commands = chat.tmp / "commands"
    chat.until(s, lambda s: s.ready and commands.exists() and len(commands.read_text().splitlines()) == 3)
    assert [json.loads(line) for line in commands.read_text().splitlines()] == [
        {"type": "model", "id": "opus"}, {"type": "effort", "level": "high"}, {"type": "prompt", "text": "go"}]
    chat.until(s, lambda s: s.info["model"] == "opus" and not s.pending)
    later = chat()  # the next chat of the project offers them from the start
    assert later.status() == "starting" and [m["id"] for m in later.info["models"]][0] == "fable"
    assert later.info["efforts"] == ["low", "medium", "high"] and later.info["commands"]
    assert plugins.agent_offers()[str(chat.tmp)]["efforts"] == ["low", "medium", "high"]  # in a file: a restarted server has it


def test_a_chat_keeps_the_conversation_for_a_page_opened_later(chat):
    s = chat()
    chat.until(s, lambda s: s.ready)
    assert s.status() == "idle"
    s.prompt("change it")
    chat.until(s, lambda s: s.status() == "idle" and any(e["type"] == "turn" for e in s.events))
    snap = json.loads(json.dumps(s.snapshot()))
    kinds = [e["type"] for e in snap["events"]]
    assert "delta" not in kinds and kinds.count("user") == 1  # streamed text is folded into its block
    answer = next(e for e in snap["events"] if e["type"] == "text" and e["id"] == "a1")
    assert answer["text"].startswith("Done with “change it”.")
    edit = next(e for e in snap["events"] if e["type"] == "tool" and e["name"] == "Edit")
    assert (edit["done"], edit["error"], edit["output"]) == (True, False, "The file has been updated.")
    assert next(e for e in snap["events"] if e.get("parent"))["name"] == "Grep"  # a subagent's call, under its parent
    assert snap["todos"][-1] == {"text": "Run the tests", "status": "done"}
    told = s.json()
    assert (told["cost"], told["context"], told["status"]) == (0.1, {"used": 30000, "max": 1000000}, "idle")
    assert told["said"].endswith("for more.") and told["activity"] == ""


def test_a_chat_lists_what_runs_in_the_background_and_stops_one_on_request(chat):
    s = chat()
    chat.until(s, lambda s: s.ready)
    s.prompt("run it in the background")
    chat.until(s, lambda s: len(s.tasks) == 2 and s.status() == "idle")  # the turn is over, they run on
    assert s.json()["status"] == "working"  # and the dashboard shows it working while they do
    assert s.snapshot()["tasks"] == [{"id": "bg1a", "kind": "shell", "text": "npm run dev"},
                                     {"id": "bg1b", "kind": "agent", "text": "Check the callers", "note": "Reading src/app.py"}]
    assert not any(e["type"] == "tasks" for e in s.events)  # the latest set, not a log of them
    s.tell({"type": "task", "id": "bg1a"})
    chat.until(s, lambda s: [t["id"] for t in s.tasks] == ["bg1b"])
    s.stop()
    chat.until(s, lambda s: s.exit is not None)
    assert s.tasks == []  # nothing runs once it has ended


def test_a_call_the_agent_waits_on_can_be_sent_to_the_background_or_stopped(chat):
    s = chat()
    chat.until(s, lambda s: s.ready)
    s.prompt("a long one")
    chat.until(s, lambda s: any(e["type"] == "foreground" for e in s.events))
    assert [e for e in s.snapshot()["events"] if e["type"] == "foreground"] == [{"type": "foreground", "id": "b1", "task": "fg1"}]
    s.tell({"type": "background", "id": "b1"})  # the call returns, its task runs on in the background
    chat.until(s, lambda s: [t["id"] for t in s.tasks] == ["fg1"] and s.status() == "idle")
    assert next(e for e in s.events if e["type"] == "tool" and e["id"] == "b1")["done"] is True
    s.prompt("another long one")
    chat.until(s, lambda s: any(e["type"] == "foreground" and e["id"] == "b2" for e in s.events))
    s.tell({"type": "task", "id": "fg2"})  # stopped: the call ends as failed, the turn goes on
    chat.until(s, lambda s: s.status() == "idle" and next(e for e in s.events if e.get("id") == "b2")["done"])
    assert next(e for e in s.events if e["type"] == "tool" and e["id"] == "b2")["error"] is True


def test_a_prompt_sent_again_under_the_same_nonce_is_taken_once(chat):
    s = chat()
    chat.until(s, lambda s: s.ready)
    s.prompt("once", nonce="n-1")
    s.prompt("once", nonce="n-1")  # the page could not tell it arrived, and tried again
    users = [e for e in s.events if e["type"] == "user"]
    assert [(e["text"], e["nonce"]) for e in users] == [("once", "n-1")]
    with pytest.raises(ValueError):
        s.prompt("x", nonce=["not", "a", "string"])


def test_a_prompt_takes_the_images_pasted_into_it(chat, monkeypatch):
    monkeypatch.setenv("STUB_BOOT", "0.2")
    picture = {"type": "image/png", "data": PNG}
    s = sessions.start(str(chat.tmp), "run", None, images=[picture])  # a first message of only a picture
    try:
        assert s.json()["title"] == "Image" and s.events[0] == {"type": "user", "id": "u1", "text": "", "images": [picture], "queued": True}
        chat.until(s, lambda s: s.ready)
        s.prompt("and this one", [{**picture, "name": "left out"}])
        commands = chat.tmp / "commands"
        chat.until(s, lambda s: commands.exists() and len(commands.read_text().splitlines()) == 2)
        assert [json.loads(line) for line in commands.read_text().splitlines()] == [
            {"type": "prompt", "text": "", "images": [picture]}, {"type": "prompt", "text": "and this one", "images": [picture]}]
        assert any(e.get("text") == "and this one" and e["images"] == [picture] for e in s.snapshot()["events"])  # kept, for a page opened later
        for bad in ([{"type": "image/svg+xml", "data": PNG}], [{"type": "image/png", "data": "<script>"}], [picture] * 9, "x",
                    [{"type": "image/png", "data": "A" * (7 << 20)}]):
            with pytest.raises(ValueError):
                s.prompt("look", bad)
    finally:
        s.stop()
        chat.until(s, lambda s: s.exit is not None)


def test_a_prompt_takes_files_and_its_events_keep_only_their_names(chat):
    s = chat()
    try:
        chat.until(s, lambda s: s.ready)
        notes = {"name": "notes.txt", "data": "aGk="}
        s.prompt("", None, [notes])
        commands = chat.tmp / "commands"
        chat.until(s, lambda s: commands.exists())
        assert json.loads(commands.read_text().splitlines()[-1]) == {"type": "prompt", "text": "", "files": [notes]}
        [said] = [e for e in s.events if e["type"] == "user"]
        assert s.json()["title"] == "File" and said["files"] == ["notes.txt"] and "aGk=" not in str(said)
        for bad in ([{"name": "../x", "data": "aGk="}], [{"name": "x", "data": "<b>"}], [{"name": "", "data": ""}], [notes] * 9,
                    [{"name": "big", "data": "A" * (14 << 20)}], "x"):
            with pytest.raises(ValueError):
                s.prompt("look", None, bad)
    finally:
        s.stop()
        chat.until(s, lambda s: s.exit is not None)


def test_a_chat_that_ends_says_so_and_takes_no_more_prompts(chat, monkeypatch):
    s = chat(task="now exit")
    chat.until(s, lambda s: s.exit is not None)
    assert (s.exit, s.status(), s.events[-1]) == (3, None, {"type": "exit", "code": 3})
    with pytest.raises(ValueError, match="has ended"):
        s.prompt("anyone there?")
    monkeypatch.setenv("STUB_BOOT_FAILS", "1")
    failed = chat(task="never delivered")  # the boot fails: what it printed is all there is to show
    chat.until(failed, lambda s: s.exit is not None)
    assert not failed.ready and failed.exit == 1
    assert "GH_PRIVATE_KEY_FILE not found" in next(e for e in failed.events if e["type"] == "boot")["text"]
    assert [e.get("queued") for e in failed.events if e["type"] == "user"] == [True]


def test_a_resumed_chat_replays_what_was_said_before(chat):
    s = chat("resume", "0a1b2c")
    chat.until(s, lambda s: s.ready)
    assert [(e["type"], e["text"]) for e in s.events if e["type"] in ("user", "text")] == [
        ("user", "What was said before the resume"), ("text", "An earlier answer.")]
    assert chat("resume", "0a1b2c") is s  # one live session per run
    s.title = "Fix the board"
    s.stop()
    chat.until(s, lambda s: s.exit is not None)
    again = chat("resume", "0a1b2c")  # it takes the ended one's place, and its name: a run stays one session
    assert list(state.sessions) == [again.id] and again.title == "Fix the board"


def test_a_prompt_written_while_a_resumed_chat_boots_comes_after_the_replayed_conversation(chat):
    hold = chat.tmp / "hold"
    hold.touch()
    s = chat("resume", "0a1b2c")
    s.prompt("go on please")
    hold.unlink()
    chat.until(s, lambda s: s.ready and any(e["type"] == "turn" for e in s.events))
    assert [e["text"] for e in s.events if e["type"] == "user"] == ["What was said before the resume", "go on please"]


@pytest.mark.parametrize("task, said", [("long", "while you were working on your turn"),
                                        ("ask me", "waiting for the user's answer to your question (ask it again)")])
def test_a_chat_stopped_mid_turn_or_mid_question_carries_on_when_resumed(chat, task, said):
    s = chat(task=task)
    chat.until(s, lambda s: s.status() == ("working" if task == "long" else "question"))
    s.stop()  # even the user's Stop: it carries on when resumed
    chat.until(s, lambda s: s.exit is not None)
    again = chat("resume", s.run_id)
    chat.until(again, lambda s: s.ready and len(sent_prompts(chat)) == 2)
    assert sent_prompts(chat)[0] == task
    carry = sent_prompts(chat)[1]
    assert carry.startswith("<session-resumed>") and said in carry and "Carry on where you left off." in carry
    assert again.resuming is None and any(e["type"] == "notice" and "carries on" in e["text"] for e in again.events)


def test_a_chat_stopped_while_idle_resumes_idle(chat):
    s = chat(task="change it")
    chat.until(s, lambda s: s.status() == "idle" and any(e["type"] == "turn" for e in s.events))
    s.stop()
    chat.until(s, lambda s: s.exit is not None)
    assert s.stopped_in == "idle"
    again = chat("resume", s.run_id)
    chat.until(again, lambda s: s.ready)
    time.sleep(0.2)
    assert sent_prompts(chat) == ["change it"] and again.status() == "idle"


def test_a_chat_stopped_with_background_tasks_tells_the_resumed_agent_they_were_stopped(chat):
    s = chat(task="background")
    chat.until(s, lambda s: len(s.tasks) == 2)
    s.stop()
    chat.until(s, lambda s: s.exit is not None)
    assert (s.stopped_in, s.killed) == ("working", ["npm run dev", "Check the callers"])
    again = chat("resume", s.run_id)
    chat.until(again, lambda s: len(sent_prompts(chat)) == 2)
    assert "was stopped with it: npm run dev; Check the callers." in sent_prompts(chat)[1]


def test_prompts_and_picks_that_never_reached_a_stopped_chat_reach_its_resumed_one(chat):
    hold = chat.tmp / "hold"
    hold.touch()
    s = chat(task="first")
    s.prompt("second")
    s.tell({"type": "model", "id": "opus"})
    s.stop()
    chat.until(s, lambda s: s.exit is not None)
    hold.unlink()
    again = chat("resume", s.run_id)
    assert [e["text"] for e in again.events if e["type"] == "user"] == ["first", "second"] and again.json()["waiting"] == 2
    commands = chat.tmp / "commands"
    chat.until(again, lambda s: len(sent_prompts(chat)) == 2)
    assert [json.loads(line) for line in commands.read_text().splitlines()] == [
        {"type": "model", "id": "opus"}, {"type": "prompt", "text": "first"}, {"type": "prompt", "text": "second"}]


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


def test_a_session_under_a_system_unit_goes_into_a_system_scope(tmp_path, monkeypatch):
    """A system unit has no user manager to ask: its sessions must not stay in its cgroup, a restart stops that."""
    spawned = []
    monkeypatch.setattr(processes, "scoped", [])
    monkeypatch.setenv("INVOCATION_ID", "x")
    monkeypatch.setattr(shutil, "which", lambda _: "/usr/bin/systemd-run")
    monkeypatch.setattr(subprocess, "run", lambda cmd, **_: subprocess.CompletedProcess(cmd, int("--user" in cmd)))
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **_: spawned.append(cmd))
    processes.hold(tmp_path, ["true"], tmp_path)
    assert spawned[0][:2] == ["systemd-run", "--scope"]


def test_a_side_chat_is_asked_beside_the_conversation_and_kept_apart_from_it(chat):
    s = chat()
    with pytest.raises(ValueError, match="not ready"):
        s.side(None, "too early")
    chat.until(s, lambda s: s.ready)
    heard = queue.Queue()
    s.listeners.append(heard)
    first = s.side(None, "why main?")
    assert first == "1" and s.side(None, "wait long") == "2"  # each a chat of its own
    chat.until(s, lambda s: s.sides["1"]["state"] == "idle")
    assert s.sides["2"]["state"] == "working" and s.status() == "idle" and [e["type"] for e in s.events] == ["boot"]  # the run's conversation knows nothing of it
    s.tell({"type": "interrupt", "side": "2"})
    chat.until(s, lambda s: s.sides["2"]["state"] == "idle")
    s.side("1", "and then?")
    chat.until(s, lambda s: s.sides["1"]["state"] == "idle")
    snap = json.loads(json.dumps(s.snapshot()))
    assert [(c["id"], c["title"], c["state"]) for c in snap["sides"]] == [("1", "why main?", "idle"), ("2", "wait long", "idle")]
    assert [(e["type"], e.get("text")) for e in snap["sides"][0]["events"]] == [  # streamed text folded, as in the conversation
        ("user", "why main?"), ("text", "About “why main?”: it changed `main()`. "), ("turn", None),
        ("user", "and then?"), ("text", "About “and then?”: it changed `main()`. "), ("turn", None)]
    told = []
    while not heard.empty():
        told.append(heard.get())
    told = [e for e in told if e != {"type": "status", "state": "idle"}]  # the agent's own, said as it got ready
    assert told[0] == {"type": "user", "side": "1", "text": "why main?"} and all(e.get("side") in ("1", "2") for e in told)
    back = restart()[s.id]  # kept through a restart of the server
    assert [c["title"] for c in back.snapshot()["sides"]] == ["why main?", "wait long"]
    assert back.side("2", None, close=True) == "2" and list(back.sides) == ["1"]
    assert back.side(None, "a third") == "3"  # an id is not used twice
    with pytest.raises(ValueError, match="no such side chat"):
        back.side("2", "gone")
    chat.until(back, lambda s: s.sides["3"]["state"] == "idle")  # the agent has read all it was sent
    commands = [json.loads(line) for line in (chat.tmp / "commands").read_text().splitlines()]
    assert {"type": "side", "id": "2", "close": True} in commands and {"type": "interrupt", "side": "2"} in commands


def test_a_resumed_chat_has_the_side_chats_its_agent_kept(chat):
    s = chat("resume", "0a1b2c")
    chat.until(s, lambda s: s.ready)
    assert [(c["id"], c["title"], [e["type"] for e in c["events"]]) for c in s.snapshot()["sides"]] == [
        ("1", "What was asked beside it", ["user", "text"])]
    assert s.side(None, "another") == "2"  # counted on from the ones it has


def test_sync_pulls_installs_and_restarts_only_under_systemd(monkeypatch):
    ran, spawned = [], []
    monkeypatch.setattr(subprocess, "run", lambda step, **_: ran.append(step) or subprocess.CompletedProcess(step, 0, "", ""))
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **_: spawned.append(cmd))
    monkeypatch.delenv("INVOCATION_ID", raising=False)
    assert system.sync() == {"restarting": False} and not spawned
    assert ran[0][-4:] == ["pull", "--ff-only", "origin", "main"] and ran[1][0].endswith("install.sh")
    system.sync("claude-box.netbird.cloud")  # a service bound elsewhere stays bound there
    assert ran[-1][-2:] == ["--bind", "claude-box.netbird.cloud"] and "--bind" not in ran[1]
    monkeypatch.setenv("INVOCATION_ID", "x")
    assert system.sync() == {"restarting": True} and system.SERVICE in spawned[0][-1]
    monkeypatch.setattr(subprocess, "run", lambda step, **_: subprocess.CompletedProcess(step, 1, "", "not a fast-forward"))
    with pytest.raises(ValueError, match="not a fast-forward"):
        system.sync()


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


@pytest.mark.parametrize("was", [{"kind": "shell", "run_id": None}, {"ui": "terminal"}])
def test_a_shell_or_terminal_left_from_before_is_ended_not_taken_back(tmp_path, monkeypatch, was):
    """An older server's host shell (never again drivable from the page), or an agent's TUI in a
    terminal (there are none any more): ended, running or not, rather than taken back."""
    monkeypatch.setattr(processes, "command", lambda *_: ["/bin/sh"])
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    (tmp_path / "docker").write_text("#!/bin/sh\n")
    (tmp_path / "docker").chmod(0o755)
    s = sessions.start("", "resume", "0a1b2c")
    meta = s.dir / "meta.json"
    meta.write_text(json.dumps({**json.loads(meta.read_text()), **was}))
    try:
        assert s.id not in restart()
        for _ in range(100):
            if not s.dir.exists():
                break
            time.sleep(0.05)
        assert not s.dir.exists()  # its holder ended it, and what it held is let go of
    finally:
        state.sessions.clear()


def test_a_plugin_starts_a_session_once_per_key_and_it_goes_when_its_agent_has_finished(chat, monkeypatch):
    """autostart(): what web_start asked for, as a run with its settings (`run.sh --set`) — not
    while a session of its `after_run` is listed, and never twice. The session is removed once
    its agent's turn is over; one whose turn failed stays to be read."""
    from types import SimpleNamespace as NS
    project = str(chat.tmp)
    want = lambda key, task: {"starts": [{"plugin": "pr-review", "key": key, "task": task,  # noqa: E731
                                           "env": {"GH_AUTH": "reviewer"}, "after_run": "0a1b2c"}]}
    monkeypatch.setitem(state.sessions, "x", NS(id="x", project=project, run_id="0a1b2c", kind="run", exit=0))
    plugins.autostart(project, want("#3@c3", "review it"))
    assert list(state.sessions) == ["x"]  # the run that opened it is still listed: its work is not over
    del state.sessions["x"]
    plugins.autostart(project, want("#3@c3", "review it"))
    [s] = state.sessions.values()
    assert s.once and s.title == "review it"
    assert processes.command(s.project, s.kind, s.run_id, s.sets)[-5:] == ["--chat", "--set", "GH_AUTH=reviewer", "--set", "SANDBOX_STARTED_BY=pr-review"]
    chat.until(s, lambda s: s.id not in state.sessions and s.exit is not None)  # reviewed: gone, container and all
    plugins.autostart(project, want("#3@c3", "review it"))
    assert not state.sessions  # once per key, however often the project is described
    plugins.autostart(project, want("#3@c4", "fail"))  # a new commit is a new key
    [s] = state.sessions.values()
    chat.until(s, lambda s: s.state == "idle" and any(e["type"] == "turn" for e in s.events))
    time.sleep(0.2)
    assert s.id in state.sessions and s.exit is None  # its turn failed: it stays
    s.stop()
    chat.until(s, lambda s: s.exit is not None)
