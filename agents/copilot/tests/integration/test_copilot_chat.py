"""agents/copilot/chat.mjs: the agent's SDK on one side, the sandbox's chat events on the other. The bridge runs for real, under `node`, against the stand-in for the SDK (tests/sdk
beside this), which replays a script of what the SDK would say and logs how it was called. Skipped without node."""
import json
import shutil

import pytest

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs node")


def of(events, kind):
    return [e for e in events if e["type"] == kind]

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
    plugins = {"a-plugin": {"command": "python3", "args": ["-I", "/opt/plugins/a-plugin/bin/mcp-server"]}}
    b = bridge("copilot", tmp_path, COPILOT_TURN, AGENT_MCP_SERVERS=json.dumps(plugins))
    b.until(lambda e: e["type"] == "ready")
    assert b.calls()[1]["create"]["mcpServers"] == {"a-plugin": {
        "type": "local", "tools": ["*"], "command": "python3", "args": ["-I", "/opt/plugins/a-plugin/bin/mcp-server"]}}


def test_copilot_is_started_as_the_terminal_would_and_its_events_become_chat_events(tmp_path, bridge):
    b = bridge("copilot", tmp_path, COPILOT_TURN, AGENT_PROMPT="Brief.")
    ready = b.until(lambda e: e["type"] == "ready")
    assert b.events[0] == {"type": "hello", "agent": "copilot", "confirms": True}
    assert (ready["version"], ready["model"], ready["effort"]) == ("4.5.6", "gpt-test", "low")
    assert ready["models"] == [{"id": "gpt-test", "name": "GPT Test", "description": "1× premium requests", "efforts": ["low", "high"]}]
    assert ready["efforts"] == ["low", "high"]  # the model's own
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
    b.say(type="model", id="gpt-5")  # one it no longer offers: a warning naming it, and it stays
    assert b.until(lambda e: e["type"] == "notice" and "gpt-5" in e["text"])["text"] == \
        "The model gpt-5 is no longer offered: this session runs on gpt-other."
    assert b.until(lambda e: e["type"] == "model") == {"type": "model", "id": "gpt-other"}
    b.say(type="model", id="gpt-test")  # picked in the composer: the effort it then runs at follows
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
