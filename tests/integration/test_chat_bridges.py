"""agents/<name>/chat.mjs: each agent's SDK on one side, the sandbox's chat events on the other.

The bridges run for real, under `node`, against stand-ins for the SDKs (tests/stubs/sdk) that
replay a script of what the SDK would say and log how they were called. Skipped without node.
"""
import json
import re
import shutil
import time

import pytest

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs node")


def of(events, kind):
    return [e for e in events if e["type"] == kind]


@pytest.mark.parametrize("agent, given", [("claude", "CLAUDE_BIN"), ("copilot", "COPILOT_CLI_PATH")])
def test_a_bridge_whose_agent_has_no_cli_tells_the_page_and_ends(tmp_path, bridge, agent, given):
    bin = tmp_path / "bin"  # a PATH holding no agent
    bin.mkdir()
    for tool in ("node", "sh"):
        (bin / tool).symlink_to(shutil.which(tool))
    b = bridge(agent, tmp_path, [], PATH=str(bin), **{given: ""})
    try:
        b.until(lambda e: e == {"type": "notice", "level": "error",
                                "text": f"There is no {agent} on the PATH: the agent cannot start."})
        assert b.proc.wait(10) == 1
    finally:
        b.proc.kill()


CLAUDE_TURN = [
    {"type": "stream_event", "parent_tool_use_id": None, "event": {"type": "message_start", "message": {"id": "m1"}}},
    {"type": "stream_event", "parent_tool_use_id": None,
     "event": {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking"}}},
    {"type": "stream_event", "parent_tool_use_id": None,
     "event": {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "Hm."}}},
    {"type": "assistant", "parent_tool_use_id": None,
     "message": {"id": "m1", "content": [{"type": "thinking", "thinking": "Hm."}]}},
    {"type": "stream_event", "parent_tool_use_id": None,
     "event": {"type": "content_block_start", "index": 1, "content_block": {"type": "tool_use", "id": "t1", "name": "Bash"}}},
    {"type": "assistant", "parent_tool_use_id": None, "message": {"id": "m1", "content": [
        {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "ls"}}]}},
    {"type": "user", "parent_tool_use_id": None, "message": {"content": [
        {"type": "tool_result", "tool_use_id": "t1", "content": [{"type": "text", "text": "a\nb"}], "is_error": False}]}},
    {"type": "assistant", "parent_tool_use_id": "t1", "message": {"id": "m2", "content": [
        {"type": "tool_use", "id": "t2", "name": "TodoWrite", "input": {"todos": [{"content": "sub", "status": "pending"}]}}]}},
    {"type": "assistant", "parent_tool_use_id": None, "message": {"id": "m3", "content": [
        {"type": "tool_use", "id": "t3", "name": "TodoWrite", "input": {"todos": [
            {"content": "Do it", "activeForm": "Doing it", "status": "in_progress"},
            {"content": "Done it", "status": "completed"}]}}]}},
    {"type": "stream_event", "parent_tool_use_id": None, "event": {"type": "message_start", "message": {"id": "m4"}}},
    {"type": "stream_event", "parent_tool_use_id": None,
     "event": {"type": "content_block_start", "index": 0, "content_block": {"type": "text"}}},
    {"type": "stream_event", "parent_tool_use_id": None,
     "event": {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "All "}}},
    {"type": "stream_event", "parent_tool_use_id": None,
     "event": {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "done."}}},
    {"type": "assistant", "parent_tool_use_id": None, "message": {"id": "m4", "content": [{"type": "text", "text": "All done."}]}},
    {"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": 0.25, "duration_ms": 900, "result": "All done."},
    {"type": "prompt_suggestion", "suggestion": "Ship it"},
]


def test_claude_starts_on_the_projects_model_named_as_the_picker_names_it(tmp_path, bridge):
    b = bridge("claude", tmp_path, CLAUDE_TURN, CLAUDE_MODEL="claude-test-1")
    ready = b.until(lambda e: e["type"] == "ready")
    assert b.calls()[0]["options"]["model"] == "claude-test-1"
    assert ready["model"] == "test"


def test_claude_is_started_as_the_terminal_would_and_its_messages_become_chat_events(tmp_path, bridge):
    b = bridge("claude", tmp_path, CLAUDE_TURN, AGENT_PROMPT="Brief.", CLAUDE_EFFORT="high")
    ready = b.until(lambda e: e["type"] == "ready")
    assert b.events[0] == {"type": "hello", "agent": "claude", "confirms": True}
    assert (ready["version"], ready["effort"], ready["account"]) == ("1.2.3", "high", "someone@example.com")
    assert ready["models"] == [{"id": "test", "name": "Test", "description": "Test 1 · Everyday"}]  # no `default` row
    assert ready["efforts"] == ["low", "medium", "high", "xhigh", "max"]  # the composer's dropdowns (WEB-213, WEB-214)
    assert ready["model"] == "claude-opus-5-5"  # none set: Opus, not Claude Code's own default (it cannot see the plan)
    assert ready["commands"] == [{"name": "compact", "description": "Summarise", "hint": "[instructions]"}]
    options = b.calls()[0]["options"]
    assert options | {"cwd": ""} == {  # every permission granted, the run's own conversation, the briefing appended
        "cwd": "", "pathToClaudeCodeExecutable": "/opt/claude", "permissionMode": "bypassPermissions",
        "allowDangerouslySkipPermissions": True, "includePartialMessages": True,
        "agentProgressSummaries": True, "effort": "high", "model": "claude-opus-5-5", "canUseTool": "function", "stderr": "function",
        "systemPrompt": {"type": "preset", "preset": "claude_code", "append": "Brief."},
        "sessionId": "5a4db0c0-0000-4000-8000-0000000a1b2c",
        "env": ["CLAUDE_CODE_EMIT_SESSION_STATE_EVENTS"]}  # or it never says a turn is over
    assert options["cwd"].endswith("/work")

    b.say(type="prompt", text="do it")
    b.until(lambda e: e == {"type": "status", "state": "idle"})
    events = b.events[b.events.index(ready) + 1:]
    assert {"prompt": "do it"} in b.calls()
    assert of(events, "model") == [{"type": "model", "id": "test"}]
    thought, said = of(events, "text")
    assert (thought["kind"], thought["text"]) == ("thinking", "Hm.") and (said["kind"], said["text"]) == ("text", "All done.")
    deltas = of(events, "delta")
    assert [d["text"] for d in deltas] == ["Hm.", "All ", "done."]
    assert deltas[0]["id"] == thought["id"] and deltas[1]["id"] == deltas[2]["id"] == said["id"]  # the block they streamed into
    tools = of(events, "tool")
    assert [(t["id"], t["name"], t["input"], t.get("parent")) for t in tools] == [
        ("t1", "Bash", None, None), ("t1", "Bash", {"command": "ls"}, None),   # announced, then with its input
        ("t2", "TodoWrite", {"todos": [{"content": "sub", "status": "pending"}]}, "t1"),  # a subagent's, under its call
        ("t3", "TodoWrite", tools[3]["input"], None)]
    assert of(events, "result") == [{"type": "result", "id": "t1", "output": "a\nb", "error": False}]
    assert of(events, "todos") == [{"type": "todos", "items": [  # the main agent's plan only
        {"text": "Doing it", "status": "active"}, {"text": "Done it", "status": "done"}]}]
    assert of(events, "turn") == [{"type": "turn", "cost": 0.25, "duration": 900, "context": {"used": 1200, "max": 200000}}]
    assert [e["state"] for e in of(events, "status")] == ["working", "working", "idle"]
    assert of(events, "suggestion") == []  # the next prompt the SDK would offer is not asked for, nor passed on

    b.say(type="interrupt")
    b.say(type="model", id="haiku")  # one it no longer offers (WEB-219): a warning naming it, and it stays
    assert b.until(lambda e: e["type"] == "notice")["text"] == "The model haiku is no longer offered: this session runs on test."
    assert b.until(lambda e: e["type"] == "model") == {"type": "model", "id": "test"}
    b.say(type="model", id="claude-test-1")  # picked in the composer (WEB-216): by its id or its alias
    b.say(type="effort", level="max")  # picked, or the effort a session is started at (ORC-84)
    b.say(type="effort", level="bogus")  # not a level: ignored
    b.until(lambda e: e["type"] == "effort")
    assert b.calls()[-3:] == [{"interrupt": True}, {"model": "claude-test-1"}, {"settings": {"effortLevel": "max"}}]
    assert of(b.events, "model")[-1] == {"type": "model", "id": "test"}
    b.close()


PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="  # one pixel


def test_claudes_background_tasks_are_listed_whole_each_time_and_one_can_be_stopped(tmp_path, bridge):
    shell = {"task_id": "s1", "task_type": "local_bash", "description": "npm run dev"}
    agent = {"task_id": "a1", "task_type": "local_agent", "subagent_type": "Explore", "description": "Check the callers"}
    b = bridge("claude", tmp_path, [
        {"type": "system", "subtype": "background_tasks_changed", "tasks": [
            shell, agent, {"task_id": "w1", "task_type": "local_bash", "description": "a watcher", "ambient": True}]},
        {"type": "system", "subtype": "task_progress", "task_id": "a1", "tool_use_id": "t9", "description": "Check the callers",
         "summary": "Reading src/app.py"},
        {"type": "system", "subtype": "task_progress", "task_id": "gone", "description": "x", "summary": "Not listed"},
        {"type": "system", "subtype": "background_tasks_changed", "tasks": [shell]},
        {"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": 0, "duration_ms": 1, "result": ""}])
    b.until(lambda e: e["type"] == "ready")
    b.say(type="prompt", text="start them")
    b.until(lambda e: e["type"] == "turn")
    assert [e["items"] for e in of(b.events, "tasks")] == [
        [{"id": "s1", "kind": "shell", "text": "npm run dev"}, {"id": "a1", "kind": "agent", "text": "Check the callers"}],  # no housekeeping
        [{"id": "s1", "kind": "shell", "text": "npm run dev"},
         {"id": "a1", "kind": "agent", "text": "Check the callers", "note": "Reading src/app.py"}],  # what it is at
        [{"id": "s1", "kind": "shell", "text": "npm run dev"}]]
    assert {"type": "progress", "id": "t9", "text": "Reading src/app.py"} in b.events  # and on the call that started it
    b.say(type="task", id="s1")
    b.say(type="effort", level="low")
    b.until(lambda e: e["type"] == "effort")
    assert b.calls()[-2:] == [{"stopTask": "s1"}, {"settings": {"effortLevel": "low"}}]
    b.close()


def test_claudes_foreground_tasks_say_which_call_they_hold_and_one_can_be_sent_to_the_background(tmp_path, bridge):
    b = bridge("claude", tmp_path, [
        {"type": "assistant", "parent_tool_use_id": None, "message": {"id": "m1", "content": [
            {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "npm test"}}]}},
        {"type": "system", "subtype": "task_started", "task_id": "s1", "tool_use_id": "t1", "description": "npm test",
         "task_type": "local_bash", "is_backgrounded": False},
        {"type": "system", "subtype": "task_started", "task_id": "s2", "tool_use_id": "t2", "description": "npm run dev",
         "task_type": "local_bash", "is_backgrounded": True},  # in the background from the start: nothing to hold
        {"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": 0, "duration_ms": 1, "result": ""}])
    b.until(lambda e: e["type"] == "ready")
    b.say(type="prompt", text="test it")
    b.until(lambda e: e["type"] == "turn")
    assert of(b.events, "foreground") == [{"type": "foreground", "id": "t1", "task": "s1"}]
    b.say(type="background", id="t1")
    b.say(type="effort", level="low")
    b.until(lambda e: e["type"] == "effort")
    assert b.calls()[-2:] == [{"backgroundTasks": "t1"}, {"settings": {"effortLevel": "low"}}]
    b.close()


def test_images_pasted_into_a_prompt_reach_each_agent_as_its_sdk_takes_them(tmp_path, bridge):
    picture = {"type": "image/png", "data": PNG}
    turn = [{"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": 0, "duration_ms": 1, "result": ""}]
    b = bridge("claude", tmp_path, turn)
    b.until(lambda e: e["type"] == "ready")
    b.say(type="prompt", text="what is this?", images=[picture])
    b.until(lambda e: e["type"] == "turn")
    b.say(type="prompt", text="", images=[picture])
    b.until(lambda e: e["type"] == "turn" and len(of(b.events, "turn")) == 2)
    image = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": PNG}}
    assert [c["prompt"] for c in b.calls() if "prompt" in c] == [  # no empty text
        [image, {"type": "text", "text": "what is this?"}], [image]]
    b.close()

    (tmp_path / "c").mkdir()
    c = bridge("copilot", tmp_path / "c", [])
    c.until(lambda e: e["type"] == "ready")
    c.say(type="prompt", text="what is this?", images=[picture])
    c.until(lambda e: e["type"] == "status" and e["state"] == "idle" and any("send" in x for x in c.calls()))
    assert {"send": {"prompt": "what is this?", "attachments": [
        {"type": "blob", "data": PNG, "mimeType": "image/png", "displayName": "image 1"}]}} in c.calls()
    c.close()


def test_files_attached_to_a_prompt_are_saved_in_the_sandbox_and_named_in_it(tmp_path, bridge):
    turn = [{"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": 0, "duration_ms": 1, "result": ""}]
    (tmp_path / "tmp").mkdir()
    b = bridge("claude", tmp_path, turn, TMPDIR=str(tmp_path / "tmp"))
    b.until(lambda e: e["type"] == "ready")
    b.say(type="prompt", text="read it", files=[{"name": "notes.txt", "data": "aGk="}])
    b.until(lambda e: e["type"] == "turn")
    [saved] = (tmp_path / "tmp").glob("uploads-*/*")
    assert saved.read_text() == "hi"
    assert [c["prompt"] for c in b.calls() if "prompt" in c] == [f"read it\n\nAttached files:\n- {saved}"]
    b.close()


def test_a_claude_that_does_not_report_its_state_is_idle_once_its_turn_ends(tmp_path, bridge):
    b = bridge("claude", tmp_path, CLAUDE_TURN, FAKE_STATELESS="1")
    b.until(lambda e: e["type"] == "ready")
    b.say(type="prompt", text="do it")
    b.until(lambda e: e["type"] == "turn")
    assert b.until(lambda e: e["type"] == "status") == {"type": "status", "state": "idle"}
    b.close()


def test_claudes_question_waits_for_the_pages_answer(tmp_path, bridge):
    question = {"questions": [{"question": "Red or blue?", "header": "Colour", "multiSelect": False,
                               "options": [{"label": "Red", "description": "Warm"}, {"label": "Blue", "description": "Cool"}]}]}
    b = bridge("claude", tmp_path, [{"ask": question}])
    b.until(lambda e: e["type"] == "ready")
    b.say(type="prompt", text="ask")
    asked = b.until(lambda e: e["type"] == "ask")
    assert asked["questions"] == [{"question": "Red or blue?", "header": "Colour", "multi": False,
                                   "options": [{"label": "Red", "description": "Warm"}, {"label": "Blue", "description": "Cool"}]}]
    assert b.until(lambda e: e["type"] == "status")["state"] == "question"
    b.say(type="answer", id=asked["id"], answers={"Red or blue?": "Blue"})
    decided = json.loads(b.until(lambda e: e["type"] == "result")["output"])
    assert decided == {"behavior": "allow", "updatedInput": {**question, "answers": {"Red or blue?": "Blue"}}}
    assert {"type": "asked", "id": asked["id"]} in b.events

    b.say(type="prompt", text="ask again")
    again = b.until(lambda e: e["type"] == "ask" and e["id"] != asked["id"])
    b.say(type="answer", id=again["id"], cancel=True)  # dismissed: Claude is told so, not left waiting
    assert json.loads(b.until(lambda e: e["type"] == "result" and e is not None and "dismissed" in e["output"])["output"])["behavior"] == "deny"
    b.close()


def test_a_resumed_claude_run_replays_its_transcript_and_resumes_the_conversation(tmp_path, bridge):
    session = "5a4db0c0-0000-4000-8000-0000000a1b2c"
    transcripts = tmp_path / ".claude/projects" / str(tmp_path / "work").replace("/", "-").replace("_", "-").replace(".", "-")
    transcripts.mkdir(parents=True)
    (transcripts / f"{session}.jsonl").write_text("{}\n")
    history = [
        {"type": "user", "parent_tool_use_id": None, "message": {"content": "Fix the bug"}},
        {"type": "user", "parent_tool_use_id": None, "message": {"content": "<system-reminder>not the user's</system-reminder>"}},
        {"type": "user", "parent_tool_use_id": None, "message": {"content": [
            {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": PNG}}, {"type": "text", "text": "Like this"}]}},
        {"type": "user", "parent_tool_use_id": None,
         "message": {"content": "<command-name>/compact</command-name><command-args>briefly</command-args>"}},
        {"type": "assistant", "parent_tool_use_id": None, "message": {"content": [
            {"type": "text", "text": "Looking."}, {"type": "tool_use", "id": "t1", "name": "Read", "input": {"file_path": "a"}}]}},
        {"type": "user", "parent_tool_use_id": None, "message": {"content": [
            {"type": "tool_result", "tool_use_id": "t1", "content": "contents", "is_error": False}]}}]
    b = bridge("claude", tmp_path, [], RESUME="1", FAKE_HISTORY=json.dumps(history))
    b.until(lambda e: e["type"] == "ready")
    replayed = [e for e in b.events if e["type"] not in ("hello", "ready")]
    assert [(e["type"], e.get("text") or e.get("name") or e.get("output")) for e in replayed] == [
        ("user", "Fix the bug"), ("user", "Like this"), ("user", "/compact briefly"), ("text", "Looking."), ("tool", "Read"), ("result", "contents")]
    assert [e.get("images") for e in of(replayed, "user")] == [None, [{"type": "image/png", "data": PNG}], None]  # with what was pasted into it
    options = next(c["options"] for c in b.calls() if "options" in c)
    assert options["resume"] == session and "sessionId" not in options
    b.close()

    fresh = bridge("claude", tmp_path, [], RESUME="1", HOME=str(tmp_path / "elsewhere"))  # no transcript kept: a new conversation
    fresh.until(lambda e: e["type"] == "ready")
    assert next(c["options"] for c in fresh.calls() if "options" in c)["sessionId"] == session
    fresh.close()


def test_a_side_chat_is_a_second_claude_that_only_reads_and_is_told_what_the_run_said(tmp_path, bridge):
    main, side = "5a4db0c0-0000-4000-8000-0000000a1b2c", "5a4db0c0-0000-4000-8001-0000020a1b2c"
    history = [
        {"type": "user", "parent_tool_use_id": None, "message": {"content": "Fix the bug"}},
        {"type": "assistant", "parent_tool_use_id": None, "message": {"content": [
            {"type": "text", "text": "Looking."}, {"type": "tool_use", "id": "t1", "name": "Read", "input": {"file_path": "a"}}]}},
        {"type": "user", "parent_tool_use_id": None, "message": {"content": [
            {"type": "tool_result", "tool_use_id": "t1", "content": "contents", "is_error": False}]}},
        {"type": "assistant", "parent_tool_use_id": "t1", "message": {"content": [{"type": "text", "text": "a subagent's"}]}}]
    b = bridge("claude", tmp_path, CLAUDE_TURN[-7:-1], FAKE_HISTORY=json.dumps(history))
    assert b.until(lambda e: e["type"] == "ready")["sides"] is True  # it says it can
    b.say(type="side", id="2", text="Why that file?")
    b.until(lambda e: e == {"type": "status", "state": "idle", "side": "2"})
    mine = [e for e in b.events if e.get("side") == "2"]
    assert mine == [e for e in b.events if e["type"] not in ("hello", "ready", "model")]  # the run's own conversation heard nothing of it
    assert [(e["type"], e.get("text")) for e in mine] == [
        ("delta", "All "), ("delta", "done."), ("text", "All done."), ("turn", None), ("status", None)]
    options = [c["options"] for c in b.calls() if "options" in c][-1]
    assert options["sessionId"] == side and options["tools"] == ["Read", "Grep", "Glob"]  # a conversation of its own, which only reads
    assert "permissionMode" not in options and "main conversation" in options["systemPrompt"]["append"]
    said, question = b.calls()[-1]["prompt"]  # what the run said, apart from the question
    assert question == {"type": "text", "text": "Why that file?"}
    assert said["text"] == ("<main-conversation>\nUser: Fix the bug\n\nAgent: Looking.\n\n"
                            'Agent ran Read: {"file_path":"a"}\n\nResult: contents\n</main-conversation>')
    assert {"history": main, "dir": str(tmp_path / "work")} in b.calls()

    b.say(type="side", id="2", text="And now?")  # nothing new was said: the question alone
    b.until(lambda e: e["type"] == "status" and len(of(b.events, "turn")) == 2)
    assert b.calls()[-1] == {"prompt": [{"type": "text", "text": "And now?"}]}
    b.say(type="interrupt", side="2")
    b.say(type="side", id="2", close=True)  # closed: its turn is stopped where it is, its transcript goes
    b.close()
    assert b.calls()[-2:] == [{"interrupt": True}, {"deleted": side}]


def test_a_resumed_claude_run_has_its_side_chats_again(tmp_path, bridge):
    transcripts = tmp_path / ".claude/projects" / str(tmp_path / "work").replace("/", "-").replace("_", "-").replace(".", "-")
    transcripts.mkdir(parents=True)
    for name in ("5a4db0c0-0000-4000-8000-0000000a1b2c", "5a4db0c0-0000-4000-8001-0000030a1b2c", "5a4db0c0-0000-4000-8001-000003ffffff"):
        (transcripts / f"{name}.jsonl").write_text("{}\n")  # the run's, a side chat of it, one of another run
    history = [
        {"type": "user", "parent_tool_use_id": None, "message": {"content": [
            {"type": "text", "text": "<main-conversation>\nUser: Fix the bug\n</main-conversation>"}, {"type": "text", "text": "Why?"}]}},
        {"type": "assistant", "parent_tool_use_id": None, "message": {"content": [{"type": "text", "text": "Because."}]}}]
    b = bridge("claude", tmp_path, CLAUDE_TURN[-7:-1], RESUME="1", FAKE_HISTORY=json.dumps(history))
    b.until(lambda e: e.get("text") == "Because.")
    b.until(lambda e: e["type"] == "model")  # the run's own conversation is up
    assert [(e["type"], e["text"]) for e in b.events if e.get("side") == "3"] == [("user", "Why?"), ("text", "Because.")]
    assert {e.get("side") for e in b.events if e["type"] != "ready"} == {None, "3"}
    b.say(type="side", id="3", text="Go on")  # and it goes on where it was
    b.until(lambda e: e == {"type": "status", "state": "idle", "side": "3"})
    assert [c["options"] for c in b.calls() if "options" in c][-1]["resume"] == "5a4db0c0-0000-4000-8001-0000030a1b2c"
    b.close()


COPILOT_TURN = [
    {"type": "assistant.turn_start", "data": {}},
    {"type": "assistant.reasoning_delta", "data": {"reasoningId": "r1", "deltaContent": "Hm."}},
    {"type": "assistant.reasoning", "data": {"reasoningId": "r1", "content": "Hm."}},
    {"type": "tool.execution_start", "data": {"toolCallId": "t1", "toolName": "bash", "arguments": {"command": "ls"}}},
    {"type": "tool.execution_partial_result", "data": {"toolCallId": "t1", "partialOutput": "a"}},
    {"type": "tool.execution_complete", "data": {"toolCallId": "t1", "success": True, "result": {"content": "a b", "detailedContent": "a\nb"}}},
    {"type": "tool.execution_start", "data": {"toolCallId": "t2", "toolName": "view", "arguments": "{\"path\": \"x\"}", "parentToolCallId": "t1"}},
    {"type": "tool.execution_complete", "data": {"toolCallId": "t2", "success": False, "error": {"message": "No such file"}}},
    {"type": "session.todos_changed", "data": {}},
    {"type": "session.usage_info", "data": {"currentTokens": 500, "tokenLimit": 64000}},
    {"type": "assistant.message_delta", "data": {"messageId": "m1", "deltaContent": "All "}},
    {"type": "assistant.message", "data": {"messageId": "m1", "content": "All done."}},
    {"type": "session.warning", "data": {"message": "Careful."}},
    {"type": "session.model_change", "data": {"newModel": "gpt-other"}},
]


def test_copilot_chat_is_given_the_plugins_mcp_servers_as_its_terminal_is(tmp_path, bridge):
    """$AGENT_MCP_SERVERS: the session's mcpServers, local ones with every tool, as launch.sh's flag."""
    plugins = {"dev-server": {"command": "python3", "args": ["-I", "/opt/plugins/dev-server/bin/mcp-server"]}}
    b = bridge("copilot", tmp_path, COPILOT_TURN, AGENT_MCP_SERVERS=json.dumps(plugins))
    b.until(lambda e: e["type"] == "ready")
    assert b.calls()[1]["create"]["mcpServers"] == {"dev-server": {
        "type": "local", "tools": ["*"], "command": "python3", "args": ["-I", "/opt/plugins/dev-server/bin/mcp-server"]}}


def test_copilot_is_started_as_the_terminal_would_and_its_events_become_chat_events(tmp_path, bridge):
    b = bridge("copilot", tmp_path, COPILOT_TURN, AGENT_PROMPT="Brief.")
    ready = b.until(lambda e: e["type"] == "ready")
    assert b.events[0] == {"type": "hello", "agent": "copilot", "confirms": True}
    assert (ready["version"], ready["model"], ready["effort"]) == ("4.5.6", "gpt-test", "low")
    assert ready["models"] == [{"id": "gpt-test", "name": "GPT Test", "description": "1× premium requests", "efforts": ["low", "high"]}]
    assert ready["efforts"] == ["low", "high"]  # the model's own (WEB-214)
    assert ready["commands"] == [{"name": "compact", "description": "Summarise", "hint": "focus"}]
    client, create = b.calls()[0]["client"], b.calls()[1]["create"]
    assert client == {"connection": {"kind": "stdio", "path": "/opt/copilot"}}
    assert create | {"workingDirectory": ""} == {  # every permission granted, the run's own session, the briefing appended
        "streaming": True, "workingDirectory": "", "systemMessage": {"mode": "append", "content": "Brief."},
        "onPermissionRequest": True, "onUserInputRequest": "function", "onExitPlanModeRequest": "function",
        "onEvent": "function", "sessionId": "sandbox-0a1b2c", "name": "sandbox-0a1b2c"}

    b.say(type="prompt", text="do it")
    b.until(lambda e: e["type"] == "todos")  # read from the runtime once it says they changed
    events = b.events[b.events.index(ready) + 1:]
    assert {"send": {"prompt": "do it"}} in b.calls()
    assert [(e["kind"], e["text"]) for e in of(events, "text")] == [("thinking", "Hm."), ("text", "All done.")]
    assert [(e["id"], e["text"]) for e in of(events, "delta")] == [("r1", "Hm."), ("m1", "All ")]
    assert [(t["id"], t["name"], t["input"], t.get("parent")) for t in of(events, "tool")] == [
        ("t1", "bash", {"command": "ls"}, None), ("t2", "view", {"path": "x"}, "t1")]
    assert of(events, "result") == [
        {"type": "result", "id": "t1", "output": "a", "partial": True},  # while it runs
        {"type": "result", "id": "t1", "error": False, "output": "a\nb"},
        {"type": "result", "id": "t2", "error": True, "output": "No such file"}]
    assert of(events, "todos") == [{"type": "todos", "items": [
        {"text": "First", "status": "done"}, {"text": "Second", "status": "active"}]}]
    assert of(events, "notice") == [{"type": "notice", "level": "warning", "text": "Careful."}]
    assert of(events, "model") == [{"type": "model", "id": "gpt-other"}]
    [turn] = of(events, "turn")
    assert turn["context"] == {"used": 500, "max": 64000} and turn["duration"] >= 0

    b.say(type="prompt", text="/compact now")  # a slash command is the runtime's to run
    assert b.until(lambda e: e["type"] == "notice" and e["level"] == "info")["text"] == "Compacted."
    b.say(type="prompt", text="/usage")
    assert b.until(lambda e: e["type"] == "text" and "usage" in e["text"])["text"] == "```\nusage\n```"
    b.say(type="interrupt")
    b.say(type="model", id="gpt-5")  # one it no longer offers (WEB-219): a warning naming it, and it stays
    assert b.until(lambda e: e["type"] == "notice" and "gpt-5" in e["text"])["text"] == \
        "The model gpt-5 is no longer offered: this session runs on gpt-other."
    assert b.until(lambda e: e["type"] == "model") == {"type": "model", "id": "gpt-other"}
    b.say(type="model", id="gpt-test")  # picked in the composer (WEB-216): the effort it then runs at follows
    assert b.until(lambda e: e["type"] == "effort") == {"type": "effort", "level": "low"}
    b.say(type="effort", level="max")  # not one of gpt-test's: a warning, and nothing set
    assert "offers no reasoning effort max" in b.until(lambda e: e["type"] == "notice" and "max" in e["text"])["text"]
    b.say(type="effort", level="high")
    assert b.until(lambda e: e["type"] == "effort" and e["level"] == "high")
    assert b.calls()[-5:] == [{"invoke": {"name": "compact", "input": "now"}}, {"invoke": {"name": "usage"}},
                              {"abort": True}, {"model": "gpt-test"}, {"effort": {"reasoningEffort": "high"}}]
    b.close()


def test_copilot_says_when_its_models_cannot_be_listed_and_runs_on(tmp_path, bridge):
    b = bridge("copilot", tmp_path, COPILOT_TURN, FAKE_MODELS_ERROR="offline")
    ready = b.until(lambda e: e["type"] == "ready")
    assert {"type": "notice", "level": "warning", "text": "Could not list Copilot's models: offline"} in b.events
    assert ready["models"] == [] and ready["model"] == "gpt-test"
    b.say(type="prompt", text="do it")
    assert b.until(lambda e: e["type"] == "turn")
    b.close()


def test_copilots_question_waits_for_the_pages_answer(tmp_path, bridge):
    b = bridge("copilot", tmp_path, [{"ask": {"question": "Red or blue?", "choices": ["Red", "Blue"]}}])
    b.until(lambda e: e["type"] == "ready")
    b.say(type="prompt", text="ask")
    asked = b.until(lambda e: e["type"] == "ask")
    assert asked["questions"] == [{"question": "Red or blue?", "header": "", "multi": False, "freeform": True,
                                   "options": [{"label": "Red", "description": ""}, {"label": "Blue", "description": ""}]}]
    b.say(type="answer", id=asked["id"], answers={"Red or blue?": "Green"})
    answered = b.until(lambda e: e["type"] == "text" and e["id"] == "answered")
    assert json.loads(answered["text"]) == {"answer": "Green", "wasFreeform": True}  # not one of its choices
    b.close()


def test_a_resumed_copilot_run_replays_its_session_or_starts_a_new_one(tmp_path, bridge):
    history = [{"type": "user.message", "data": {"content": "Fix the bug"}},
               {"type": "assistant.turn_start", "data": {}},
               {"type": "assistant.message", "data": {"messageId": "m0", "content": "Fixed."}},
               {"type": "session.idle", "data": {}},
               {"type": "user.message", "data": {"content": "<session-resumed>Carry on.</session-resumed>"}}]  # the host's, not the user's
    b = bridge("copilot", tmp_path, [], RESUME="1", FAKE_HISTORY=json.dumps(history))
    b.until(lambda e: e["type"] == "ready")
    assert [(e["type"], e.get("text")) for e in b.events if e["type"] not in ("hello", "ready")] == [
        ("user", "Fix the bug"), ("text", "Fixed.")]  # no turn, no status: that was then
    assert {"resume": "sandbox-0a1b2c"} in b.calls() and not any("create" in c for c in b.calls())
    b.close()

    fresh = bridge("copilot", tmp_path, [], RESUME="1")  # no session by that name: a new one, under it
    fresh.until(lambda e: e["type"] == "ready")
    assert [next(iter(c)) for c in fresh.calls()] == ["client", "resume", "create"]
    fresh.close()


def test_a_turn_the_api_failed_is_tried_again_until_the_user_steps_in(tmp_path, bridge):
    failed = [{"type": "assistant", "parent_tool_use_id": None, "error": "server_error",
               "message": {"id": "m1", "content": [{"type": "text", "text": "API Error: 529 Overloaded."}]}},
              {"type": "result", "subtype": "success", "is_error": True, "total_cost_usd": 0, "duration_ms": 1, "result": "API Error"}]
    b = bridge("claude", tmp_path, failed, API_RETRY_SECONDS="1")
    b.until(lambda e: e["type"] == "ready")
    b.say(type="prompt", text="do it")
    b.until(lambda e: len(of(b.events, "turn")) == 2)  # the prompt, then a retry on its own
    b.say(type="interrupt")  # a stop, a second before the next retry, ends the retrying
    time.sleep(1.5)
    b.close()
    prompts = [c["prompt"] for c in b.calls() if "prompt" in c]
    assert prompts == ["do it", prompts[1]] and prompts[1].startswith("<api-retry>")
    assert any(e["type"] == "notice" and re.fullmatch(r"The API failed; trying again in [12] min, at \d\d:\d\d UTC\.", e["text"])
               for e in b.events)


@pytest.mark.parametrize("stateless", ["", "1"], ids=["Claude Code reports its state", "it does not"])
def test_a_pending_retry_shows_as_working_and_a_stop_ending_it_as_idle(tmp_path, bridge, stateless):
    # AGT-72, AGT-73: not the idle of the failed turn's end, so nothing takes the session for finished.
    failed = [{"type": "assistant", "parent_tool_use_id": None, "error": "server_error",
               "message": {"id": "m1", "content": [{"type": "text", "text": "API Error: 529 Overloaded."}]}},
              {"type": "result", "subtype": "success", "is_error": True, "total_cost_usd": 0, "duration_ms": 1, "result": "API Error"}]
    b = bridge("claude", tmp_path, failed, API_RETRY_SECONDS="60", FAKE_STATELESS=stateless)
    b.until(lambda e: e["type"] == "ready")
    b.say(type="prompt", text="do it")
    b.until(lambda e: e["type"] == "turn")
    b.say(type="model", id="haiku")  # its notice marks the end of what the turn's end said
    b.until(lambda e: e["type"] == "notice" and "haiku" in e["text"])
    states = [e["state"] for e in of(b.events, "status")]
    assert states and set(states) == {"working"}
    b.say(type="interrupt")
    for _ in range(250):
        if {"interrupt": True} in b.calls():
            break
        time.sleep(0.02)
    time.sleep(0.2)
    b.say(type="model", id="haiku")
    b.until(lambda e: e["type"] == "notice" and len([n for n in of(b.events, "notice") if "haiku" in n["text"]]) == 2)
    assert [e["state"] for e in of(b.events, "status")] == states + ["idle"]
    b.close()
    assert [c["prompt"] for c in b.calls() if "prompt" in c] == ["do it"]  # the stop cancelled the retry


def limited(text, info=None):
    """A turn a usage limit ended: Claude Code's rate_limit_event (when given), then the failed message."""
    event = [{"type": "rate_limit_event", "rate_limit_info": info}] if info else []
    return event + [{"type": "assistant", "parent_tool_use_id": None, "error": "rate_limit",
                     "message": {"id": "m1", "content": [{"type": "text", "text": text}]}},
                    {"type": "result", "subtype": "success", "is_error": True, "total_cost_usd": 0, "duration_ms": 1, "result": text}]


def retried(b, prompt="do it"):
    """Sends a prompt and waits for the bridge's own retry; when the turn ended and when the retry came, in time.time()."""
    b.until(lambda e: e["type"] == "ready")
    b.say(type="prompt", text=prompt)
    b.until(lambda e: e["type"] == "turn")
    ended = time.time()
    b.until(lambda e: e["type"] == "turn")
    return ended, time.time()


def test_a_usage_limit_with_a_reset_time_is_tried_again_a_minute_after_it_resets(tmp_path, bridge):
    resets = int(time.time()) + 3  # seconds since the epoch, as Claude Code reports it
    info = {"status": "rejected", "rateLimitType": "five_hour", "resetsAt": resets}
    b = bridge("claude", tmp_path, limited("You've hit your limit · resets 3pm", info),
               API_RETRY_SECONDS="1", USAGE_LIMIT_RETRY_SECONDS="1", USAGE_LIMIT_MARGIN_SECONDS="1")
    _, came = retried(b)
    b.close()
    assert came >= resets + 1  # not the 2 or 30 minutes, which the test set to a second
    prompts = [c["prompt"] for c in b.calls() if "prompt" in c]
    assert prompts[:2] == ["do it", "<api-retry>The five-hour usage limit was reached, so your last turn ended early;"
                                    " carry on where you left off.</api-retry>"]
    notice = next(e["text"] for e in b.events if e["type"] == "notice" and e["level"] == "warning")
    assert re.fullmatch(r"The five-hour usage limit was reached; trying again in [12] min, at \d\d:\d\d UTC\.", notice)


@pytest.mark.parametrize("info", [None, {"status": "rejected", "rateLimitType": "seven_day", "resetsAt": 1000}],
                         ids=["no reset time", "a reset time gone by"])
def test_a_usage_limit_with_no_reset_time_ahead_is_tried_again_after_the_usage_limit_wait(tmp_path, bridge, info):
    b = bridge("claude", tmp_path, limited("You've hit your limit", info), API_RETRY_SECONDS="5", USAGE_LIMIT_RETRY_SECONDS="1")
    ended, came = retried(b)
    b.close()
    assert came - ended < 4  # the usage-limit wait, not the API's
    notice = next(e["text"] for e in b.events if e["type"] == "notice" and e["level"] == "warning")
    assert re.search(r"usage limit was reached; trying again in [12] min, at \d\d:\d\d UTC\.$", notice)


def test_a_passing_rate_limit_is_tried_again_after_the_api_wait(tmp_path, bridge):
    info = {"status": "allowed_warning", "rateLimitType": "five_hour", "resetsAt": int(time.time()) + 3600}
    b = bridge("claude", tmp_path, limited("API Error: 429 rate limited", info), API_RETRY_SECONDS="1", USAGE_LIMIT_RETRY_SECONDS="5")
    ended, came = retried(b)
    b.close()
    assert came - ended < 4  # the API's wait, not the usage limit's
    assert any(e["type"] == "notice" and e["text"].startswith("The API failed; trying again") for e in b.events)


def test_a_prompt_or_a_stop_cancels_a_pending_usage_limit_retry(tmp_path, bridge):
    b = bridge("claude", tmp_path, limited("You've hit your limit"), USAGE_LIMIT_RETRY_SECONDS="2")
    b.until(lambda e: e["type"] == "ready")
    b.say(type="prompt", text="do it")
    b.until(lambda e: len(of(b.events, "turn")) == 1)
    b.say(type="prompt", text="later")  # its turn fails too, and sets a retry of its own
    b.until(lambda e: len(of(b.events, "turn")) == 2)
    b.say(type="interrupt")
    time.sleep(3)
    b.close()
    assert [c["prompt"] for c in b.calls() if "prompt" in c] == ["do it", "later"]
