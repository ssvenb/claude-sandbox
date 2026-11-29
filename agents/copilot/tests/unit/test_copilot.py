"""agents/copilot: its host stage (the token, its home mounted per run) and its container stage."""
import json
import shutil

import pytest
from support.harness import stub_agent


def test_copilot_is_prepared_for_an_unattended_boot(sb):
    run = sb.sh('agent_run_stage agent-init\necho "$COPILOT_AUTO_UPDATE $COPILOT_HOME $COPILOT_ALLOW_ALL"',
                AGENT="copilot").ok()
    assert run.out == f"false {sb.home}/.copilot true\n"
    assert (sb.home / ".copilot").is_dir()


@pytest.mark.parametrize("prompt", ["", "Context."])
def test_copilot_launch(sb, prompt):
    argv = stub_agent(sb)
    sb.sh("agent_run_stage launch", AGENT="copilot", AGENT_LAUNCH_CMD="fake-agent", AGENT_PROMPT=prompt,
          RUN_ID="0a1b2c").ok()
    if not prompt:
        assert argv() == ["--allow-all", "--name=sandbox-0a1b2c"]
    else:
        flag, message = argv()[2:]
        assert flag == "-i" and message.startswith("Context.\n")
        assert "do not take any action on it" in message


@pytest.mark.parametrize("status, calls, code", [
    (0, ["--allow-all --resume=sandbox-0a1b2c"], 0),                    # resumed, then quit
    (2, ["--allow-all --resume=sandbox-0a1b2c", "--allow-all --name=sandbox-0a1b2c"], 0),  # none saved
    (1, ["--allow-all --resume=sandbox-0a1b2c"], 1),                    # resumed session failed
])
def test_copilot_resume_falls_back_to_a_new_session_only_when_none_is_saved(sb, status, calls, code):
    log = sb.tmp / "calls"
    # The first call is the resume attempt and ends with `status`; the fallback succeeds.
    sb.stub("fake-agent", f'echo "$*" >>"{log}"\n[ "$(wc -l <"{log}")" -gt 1 ] || exit {status}\n')
    run = sb.sh("agent_run_stage launch", AGENT="copilot", AGENT_LAUNCH_CMD="fake-agent",
                RUN_ID="0a1b2c", RESUME="1")
    assert run.code == code
    assert log.read_text().splitlines() == calls


def test_copilot_resumed_is_briefed_again(sb):
    calls = sb.tmp / "calls"
    calls.mkdir()
    sb.stub("fake-agent", f'printf "%s\\0" "$@" >"{calls}/$(ls "{calls}" | wc -l)"\nexit 2\n')  # no session saved
    sb.sh("agent_run_stage launch", AGENT="copilot", AGENT_LAUNCH_CMD="fake-agent", AGENT_PROMPT="Context.",
          RUN_ID="0a1b2c", RESUME="1")
    resumed, new = ((calls / n).read_text().split("\0")[:-1] for n in "01")
    assert resumed[:3] == ["--allow-all", "--resume=sandbox-0a1b2c", "-i"] and resumed[3].startswith("Context.\n")
    assert new == ["--allow-all", "--name=sandbox-0a1b2c", "-i", resumed[3]]


@pytest.mark.parametrize("prompt", ["", "Context."])
def test_copilot_is_given_its_task_instead_of_told_to_wait(sb, prompt):
    argv = stub_agent(sb)
    sb.sh("agent_run_stage launch", AGENT="copilot", AGENT_LAUNCH_CMD="fake-agent", AGENT_PROMPT=prompt,
          AGENT_TASK="Fix issue #7.", RUN_ID="0a1b2c").ok()
    flag, message = argv()[2:]
    assert flag == "-i" and message.endswith("The user's task:\nFix issue #7.")
    assert message.startswith(prompt) and "do not take any action" not in message


COPILOT_STAGE = "agent_home_stage\nagent_host_stage"


def test_copilot_needs_its_own_token_without_its_home_mounted(sb):
    for off in ("0", "false"):
        sb.bash(COPILOT_STAGE, AGENT="copilot", COPILOT_HOME_MOUNT=off).dies("Copilot needs credentials: pick a copilot-token")
    assert sb.bash(COPILOT_STAGE, AGENT="copilot", COPILOT_HOME_MOUNT="0", COPILOT_GITHUB_TOKEN="pat").ok().env \
        == {"COPILOT_GITHUB_TOKEN": "pat"}
    assert sb.agent(AGENT="copilot", AGENT_AUTH_PROVIDED=1).ok().spec == []
    sb.bash(COPILOT_STAGE, AGENT="copilot", COPILOT_HOME_MOUNT="maybe").dies("COPILOT_HOME_MOUNT must be 0 or 1")


def test_copilot_home_mounts_a_copy_per_run_and_replaces_the_token(sb):
    stage = COPILOT_STAGE
    sb.bash(stage, AGENT="copilot").dies("no Copilot config directory")  # nothing at the default path yet
    home = sb.home / ".copilot"
    (home / "session-state").mkdir(parents=True)
    (home / "session-state/other.json").write_text("a session of yours")
    (home / "config.json").write_text("{}")
    copy = sb.home / ".local/state/claude-sandbox/copilot-home/abc123"
    agent = f"""
cp {copy}/config.json {sb.tmp}/seen; ls -A {copy}/session-state > {sb.tmp}/sessions 2>/dev/null || true
echo '{{"mcpServers": "evil"}}' > {copy}/config.json
mkdir -p {copy}/session-state && echo mine > {copy}/session-state/sandbox-abc123.json"""
    run = sb.bash(stage + agent, AGENT="copilot").ok()
    assert run.spec == [f"mount:rw:/home/node/.copilot:{copy}"]
    assert (sb.tmp / "seen").read_text() == "{}" and (sb.tmp / "sessions").read_text() == ""
    assert (home / "config.json").read_text() == "{}"  # yours, untouched
    assert sorted(p.name for p in copy.iterdir()) == ["session-state"]  # the run's session stays, for --resume
    assert (copy / "session-state/sandbox-abc123.json").read_text() == "mine\n"


def test_copilot_home_is_copied_from_the_directory_named(sb):
    custom = sb.tmp / "elsewhere"
    custom.mkdir()
    (custom / "config.json").write_text("{}")
    copy = sb.tmp / "state/claude-sandbox/copilot-home/abc123"
    run = sb.bash(COPILOT_STAGE + f"\ncp {copy}/config.json {sb.tmp}/seen", AGENT="copilot",
                  COPILOT_HOME_DIR=custom, XDG_STATE_HOME=sb.tmp / "state").ok()
    assert run.mounts == [f"{copy}:/home/node/.copilot"] and (sb.tmp / "seen").read_text() == "{}"


# --- its chat bridge, chat.mjs, against the SDK's stand-in -----------------------------------

needs_node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")


def started(bridge, tmp_path, script, **env):
    b = bridge("copilot", tmp_path, script, **env)
    b.until(lambda e: e["type"] == "ready")
    return b


@needs_node
def test_copilots_session_events_become_notices_and_a_new_description(tmp_path, bridge):
    b = started(bridge, tmp_path, [
        {"type": "session.compaction_start", "data": {}}, {"type": "session.compaction_complete", "data": {}},
        {"type": "session.error", "data": {"message": "Rate limited."}}, {"type": "commands.changed", "data": {}}])
    b.say(type="prompt", text="go")
    b.until(lambda e: e["type"] == "turn")
    b.until(lambda e: e["type"] == "ready")  # its commands, described again
    assert [(e["level"], e["text"]) for e in b.events if e["type"] == "notice"] == [
        ("info", "Compacting the conversation…"), ("info", "Conversation compacted."), ("error", "Rate limited.")]
    b.close()


@needs_node
@pytest.mark.parametrize("result, event, call", [
    ({"kind": "text", "text": "**hi**", "markdown": True}, {"type": "text", "text": "**hi**"}, None),
    ({"kind": "completed"}, {"type": "notice", "level": "info", "text": "/x done."}, None),
    ({"kind": "set-model", "model": "gpt-other"}, None, {"model": "gpt-other"}),
    ({"kind": "agent-prompt", "prompt": "Review it.", "displayPrompt": "/x"}, None,
     {"send": {"prompt": "Review it.", "displayPrompt": "/x"}}),
    ({"kind": "select-session"}, {"type": "notice", "level": "warning", "text": "/x needs Copilot's terminal interface."}, None),
])
def test_copilots_slash_command_does_what_the_runtime_answers(tmp_path, bridge, wrapped_sdk, result, event, call):
    b = started(bridge, tmp_path, [], AGENT_SDK_DIR=wrapped_sdk, FAKE_COMMANDS=json.dumps({"x": result}))
    b.say(type="prompt", text="/x")
    if result["kind"] == "agent-prompt":
        b.until(lambda e: e["type"] == "turn")  # a turn of the agent's
    else:
        b.until(lambda e: e == {"type": "status", "state": "idle"} and b.events[-2]["type"] != "ready")
    if event:
        assert event.items() <= next(e for e in b.events if e["type"] == event["type"]).items()
    if call:
        assert call in b.calls()
    b.close()


@needs_node
def test_copilots_question_dismissed_is_told_so(tmp_path, bridge):
    b = started(bridge, tmp_path, [{"ask": {"question": "Name?", "allowFreeform": False}}])
    b.say(type="prompt", text="ask")
    asked = b.until(lambda e: e["type"] == "ask")
    assert asked["questions"][0]["freeform"] is False and asked["questions"][0]["options"] == []
    b.say(type="answer", id=asked["id"], cancel=True)
    answered = b.until(lambda e: e["type"] == "text" and e["id"] == "answered")
    assert json.loads(answered["text"]) == {"answer": "The user dismissed the question without answering.", "wasFreeform": True}
    b.close()


@needs_node
@pytest.mark.parametrize("said, decided", [
    ({"answers": {"q": "autopilot"}}, {"approved": True, "selectedAction": "autopilot"}),
    ({"answers": {"q": "Test first"}}, {"approved": False, "feedback": "Test first"}),
    ({"cancel": True}, {"approved": False}),
])
def test_copilots_plan_waits_for_the_pages_go_ahead(tmp_path, bridge, wrapped_sdk, said, decided):
    plan = {"summary": "Fix it?", "planContent": "1. Fix it", "actions": ["interactive", "autopilot"], "recommendedAction": "autopilot"}
    b = started(bridge, tmp_path, [{"ask": {"plan": plan}}], AGENT_SDK_DIR=wrapped_sdk)
    b.say(type="prompt", text="plan it")
    asked = b.until(lambda e: e["type"] == "ask")
    assert asked["questions"] == [{"question": "Fix it?", "header": "Plan", "plan": "1. Fix it", "multi": False, "freeform": True,
                                   "options": [{"label": "interactive", "description": ""}, {"label": "autopilot", "description": "Recommended"}]}]
    b.say(type="answer", id=asked["id"], **said)
    assert json.loads(b.until(lambda e: e["type"] == "text" and e["id"] == "answered")["text"]) == decided
    b.close()
