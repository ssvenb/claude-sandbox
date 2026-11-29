"""agents/claude: its host stage (the token, its home mounted per run) and its container stage
(seeding, launch, resume)."""
import json
import os
import shutil
import subprocess

import pytest
from support.harness import REPO, load, stub_agent

# --- agents --------------------------------------------------------------------------------

def test_claude_config_is_seeded_for_an_unattended_boot(sb):
    run = sb.sh('agent_run_stage agent-init\necho "$DISABLE_AUTOUPDATER"').ok()
    assert run.out == "1\n"
    cfg = json.loads((sb.home / ".claude.json").read_text())
    assert cfg["hasCompletedOnboarding"] and cfg["bypassPermissionsModeAccepted"]
    assert cfg["skipDangerousModePermissionPrompt"] and cfg["theme"] == "dark"
    assert cfg["projects"]["/workspace"]["hasTrustDialogAccepted"]
    playwright = cfg["mcpServers"]["playwright"]
    assert playwright["command"] == "playwright-mcp"
    assert {"--headless", "--isolated", "--no-sandbox", "/usr/bin/chromium"} <= set(playwright["args"])


def test_claude_seeding_keeps_an_existing_config(sb):
    (sb.home / ".claude.json").write_text(json.dumps(
        {"theme": "light", "oauthAccount": {"id": 1}, "projects": {"/other": {"x": 1}}}))
    sb.sh("agent_run_stage agent-init").ok()
    cfg = json.loads((sb.home / ".claude.json").read_text())
    assert cfg["theme"] == "light" and cfg["oauthAccount"] == {"id": 1}
    assert cfg["projects"]["/other"] == {"x": 1} and cfg["projects"]["/workspace"]["hasTrustDialogAccepted"]


@pytest.mark.parametrize("prompt, effort, tail", [
    ("", None, ["--effort", "medium"]),
    ("Line one.\nLine two.", "max", ["--effort", "max", "--append-system-prompt", "Line one.\nLine two."]),
])
def test_claude_launch(sb, prompt, effort, tail):
    argv = stub_agent(sb)
    sb.sh("agent_run_stage launch", AGENT_LAUNCH_CMD="fake-agent --wrapped", AGENT_PROMPT=prompt,
          CLAUDE_EFFORT=effort, RUN_ID="0a1b2c").ok()
    assert argv() == ["--wrapped", "--dangerously-skip-permissions",
                      "--session-id", CLAUDE_SESSION, *tail]


CLAUDE_SESSION = "5a4db0c0-0000-4000-8000-0000000a1b2c"


@pytest.mark.parametrize("saved, flag", [(True, "--resume"), (False, "--session-id")])
def test_claude_resume_continues_the_runs_conversation_when_it_was_kept(sb, saved, flag):
    if saved:  # what the mounted ~/.claude holds after the run's first container
        transcripts = sb.home / ".claude/projects/-workspace"
        transcripts.mkdir(parents=True)
        (transcripts / f"{CLAUDE_SESSION}.jsonl").write_text("{}\n")
    argv = stub_agent(sb)
    sb.sh("agent_run_stage launch", AGENT_LAUNCH_CMD="fake-agent", RUN_ID="0a1b2c", RESUME="1").ok()
    assert argv()[1:3] == [flag, CLAUDE_SESSION]


def test_claude_starts_on_its_task_as_the_first_message(sb):
    argv = stub_agent(sb)
    sb.sh("agent_run_stage launch", AGENT_LAUNCH_CMD="fake-agent", AGENT_PROMPT="Context.",
          AGENT_TASK="Fix issue #7.", RUN_ID="0a1b2c").ok()
    assert argv()[-3:] == ["--append-system-prompt", "Context.", "Fix issue #7."]


# --- agents --------------------------------------------------------------------------------

def test_claude_needs_a_token_without_its_home_mounted(sb):
    for off in ("0", "false"):
        sb.bash(CLAUDE_STAGE, CLAUDE_HOME_MOUNT=off).dies("Claude Code needs credentials: pick a claude-token")
    assert sb.bash(CLAUDE_STAGE, CLAUDE_HOME_MOUNT="0", CLAUDE_CODE_OAUTH_TOKEN="tok").ok().env \
        == {"CLAUDE_CODE_OAUTH_TOKEN": "tok"}
    sb.bash(CLAUDE_STAGE, CLAUDE_HOME_MOUNT="maybe").dies("CLAUDE_HOME_MOUNT must be 0 or 1")


def test_claude_token_is_optional_when_a_plugin_brings_credentials(sb):
    assert sb.agent(CLAUDE_HOME_MOUNT="0", AGENT_AUTH_PROVIDED=1).ok().spec == []


@pytest.mark.parametrize("effort", ["low", "medium", "high", "xhigh", "max"])
def test_claude_effort_is_forwarded(sb, effort):
    assert sb.agent(CLAUDE_HOME_MOUNT="0", AGENT_AUTH_PROVIDED=1, CLAUDE_EFFORT=effort).ok().env == {"CLAUDE_EFFORT": effort}


def test_claude_runs_on_the_model_named_else_its_own_default(sb):
    assert sb.agent(CLAUDE_HOME_MOUNT="0", AGENT_AUTH_PROVIDED=1, CLAUDE_MODEL="opus").ok().env == {"CLAUDE_MODEL": "opus"}
    argv = stub_agent(sb)
    sb.sh("agent_run_stage launch", AGENT_LAUNCH_CMD="fake-agent", CLAUDE_MODEL="opus", RUN_ID="0a1b2c").ok()
    assert argv()[-4:] == ["--effort", "medium", "--model", "opus"]


def test_claude_effort_is_validated(sb):
    sb.agent(CLAUDE_HOME_MOUNT="0", AGENT_AUTH_PROVIDED=1, CLAUDE_EFFORT="turbo").dies("reasoning effort must be one of")


CLAUDE_STAGE = "agent_home_stage\nagent_host_stage"


def login(expires, token="t"):
    return {"claudeAiOauth": {"accessToken": token, "refreshToken": f"r-{token}", "expiresAt": expires}}


@pytest.fixture
def claude_home(sb):
    """A host ~/.claude: a login, settings, a project's conversation and /workspace's memory."""
    home = sb.home / ".claude"
    (home / "projects/-home-me").mkdir(parents=True)
    (home / "projects/-home-me/s.jsonl").write_text("mine")
    (home / "projects/-workspace/memory").mkdir(parents=True)
    (home / "projects/-workspace/memory/MEMORY.md").write_text("- a fact")
    (home / "settings.json").write_text("{}")
    (home / ".credentials.json").write_text(json.dumps({**login(100), "mcpOAuth": {"x": 1}}))
    return home


def test_claude_home_mounts_a_copy_per_run_not_the_host_config(sb, claude_home):
    sb.bash(CLAUDE_STAGE, HOME=sb.tmp / "nobody").dies("no Claude config directory")
    run = sb.bash(CLAUDE_STAGE).ok()
    copy = sb.home / ".local/state/claude-sandbox/claude-home/abc123"
    assert run.spec == [f"mount:rw:/home/node/.claude:{copy}"]
    assert run.env == {}  # AGENT_AUTH_PROVIDED: no token wanted
    custom = sb.tmp / "elsewhere"
    shutil.copytree(claude_home, custom)
    assert sb.bash(CLAUDE_STAGE, CLAUDE_HOME_DIR=custom, XDG_STATE_HOME=sb.tmp / "state").ok().mounts \
        == [f"{sb.tmp}/state/claude-sandbox/claude-home/abc123:/home/node/.claude"]


def test_claude_home_copy_holds_the_config_not_your_other_conversations(sb, claude_home):
    copy = sb.home / ".local/state/claude-sandbox/claude-home/abc123"
    sb.bash(CLAUDE_STAGE + f"\nfind {copy} -type f | sort > {sb.tmp}/seen").ok()
    seen = [p.removeprefix(f"{copy}/") for p in (sb.tmp / "seen").read_text().split()]
    assert seen == [".credentials.json", "projects/-workspace/memory/MEMORY.md", "settings.json"]
    assert oct(copy.stat().st_mode & 0o777) == "0o700"


def test_claude_home_exit_keeps_only_the_runs_conversation_and_a_refreshed_login(sb, claude_home):
    copy = sb.home / ".local/state/claude-sandbox/claude-home/abc123"
    agent = f"""
echo '{{"hooks": "evil"}}' > {copy}/settings.json
echo planted > {copy}/projects/-workspace/memory/MEMORY.md
echo talk > {copy}/projects/-workspace/abc.jsonl
echo '{json.dumps(login(200, "new"))}' > {copy}/.credentials.json"""
    sb.bash(CLAUDE_STAGE + agent).ok()
    assert sorted(p.name for p in copy.iterdir()) == ["projects"]
    assert (copy / "projects/-workspace/abc.jsonl").read_text() == "talk\n"
    assert (claude_home / "settings.json").read_text() == "{}"
    assert (claude_home / "projects/-workspace/memory/MEMORY.md").read_text() == "- a fact"
    assert json.loads((claude_home / ".credentials.json").read_text()) == {**login(200, "new"), "mcpOAuth": {"x": 1}}
    assert oct((claude_home / ".credentials.json").stat().st_mode & 0o777) == "0o600"

    # Resumed: the conversation stays, the rest comes afresh, the memory again from yours.
    sb.bash(CLAUDE_STAGE + f"\ncp {copy}/settings.json {sb.tmp}/resumed", RESUME=1).ok()
    assert (copy / "projects/-workspace/abc.jsonl").exists() and (sb.tmp / "resumed").read_text() == "{}"


def test_claude_home_resume_does_not_write_through_what_the_agent_planted(sb, claude_home):
    copy = sb.home / ".local/state/claude-sandbox/claude-home/abc123"
    outside = sb.tmp / "outside"
    outside.mkdir()
    (copy / "projects").mkdir(parents=True)
    (copy / "projects/-workspace").symlink_to(outside)  # left by a previous container of the run
    sb.bash(CLAUDE_STAGE, RESUME=1).ok()
    assert list(outside.iterdir()) == []
    assert (copy / "projects/-workspace/memory/MEMORY.md").read_text() == "- a fact"


@pytest.mark.parametrize("planted", [
    "garbage", json.dumps({"claudeAiOauth": {"accessToken": "a", "refreshToken": "r", "expiresAt": "soon"}}),
    json.dumps(login(50)), "symlink", "fifo"])
def test_claude_home_keeps_your_login_when_the_runs_is_not_a_newer_one(sb, claude_home, planted):
    run = sb.tmp / "run.json"
    if planted == "symlink":
        (sb.tmp / "real.json").write_text(json.dumps(login(999)))
        run.symlink_to(sb.tmp / "real.json")
    elif planted == "fifo":
        os.mkfifo(run)
    else:
        run.write_text(planted)
    before = (claude_home / ".credentials.json").read_text()
    subprocess.run([REPO / "agents/claude/host/keep-credentials.py", run, claude_home / ".credentials.json"],
                   check=True, timeout=10)
    assert (claude_home / ".credentials.json").read_text() == before


keep = load("agents/claude/host/keep-credentials.py").keep


@pytest.mark.parametrize("theirs, mine, kept", [
    (login(200, "new"), {**login(100), "mcpOAuth": {"x": 1}}, {**login(200, "new"), "mcpOAuth": {"x": 1}}),  # newer: only the login
    (login(100, "new"), login(100), None),                                   # no newer than yours
    (login(200, "new"), None, {"claudeAiOauth": login(200, "new")["claudeAiOauth"]}),  # you had none
    (login(200, "new"), "not json", {"claudeAiOauth": login(200, "new")["claudeAiOauth"]}),
    ({"claudeAiOauth": {"accessToken": 1, "refreshToken": "r", "expiresAt": 200}}, login(100), None),
    ({"claudeAiOauth": {"accessToken": "a", "refreshToken": "r", "expiresAt": True}}, login(100), None),
    ({"claudeAiOauth": "a token"}, login(100), None), ([1, 2], login(100), None),
])
def test_claude_keeps_the_runs_login_only_when_it_is_a_newer_well_formed_one(tmp_path, theirs, mine, kept):
    run, own = tmp_path / "run.json", tmp_path / "own.json"
    run.write_text(json.dumps(theirs))
    if mine is not None:
        own.write_text(mine if isinstance(mine, str) else json.dumps(mine))
    before = own.read_text() if own.exists() else None
    assert keep(str(run), str(own)) is (kept is not None)
    if kept is None:
        assert (own.read_text() if own.exists() else None) == before
    else:
        assert json.loads(own.read_text()) == kept and oct(own.stat().st_mode & 0o777) == "0o600"
        assert not (tmp_path / "own.json.sandbox.tmp").exists()


def test_claude_keeps_no_login_from_a_run_that_has_none(tmp_path):
    assert keep(str(tmp_path / "absent.json"), str(tmp_path / "own.json")) is False
    assert not (tmp_path / "own.json").exists()


def test_claude_home_sign_in_refreshes_the_login_of_the_runs_still_running(sb, claude_home):
    state = sb.home / ".local/state/claude-sandbox/claude-home"
    for run, creds in (("stale1", login(50, "old")), ("newer1", login(200, "own"))):
        (state / run).mkdir(parents=True)
        (state / run / ".credentials.json").write_text(json.dumps({**creds, "keep": run}))
    (state / "ended1/projects").mkdir(parents=True)  # pruned at its exit: no login to refresh
    outside = sb.tmp / "outside.json"
    (state / "planted").mkdir()
    (state / "planted/.credentials.json").write_text("{}")
    (state / "planted/.credentials.json.sandbox.tmp").symlink_to(outside)  # left by the agent
    subprocess.run(["sh", REPO / "agents/claude/after-sign-in.sh"], env={**os.environ, "HOME": str(sb.home)},
                   check=True, timeout=10)
    assert json.loads((state / "stale1/.credentials.json").read_text()) == {**login(100), "keep": "stale1"}
    assert json.loads((state / "newer1/.credentials.json").read_text()) == {**login(200, "own"), "keep": "newer1"}
    assert not (state / "ended1/.credentials.json").exists()
    assert not outside.exists() and json.loads((state / "planted/.credentials.json").read_text()) == login(100)


def test_claude_sign_in_without_a_login_of_yours_touches_no_run(sb):
    run = sb.home / ".local/state/claude-sandbox/claude-home/run1"
    run.mkdir(parents=True)
    (run / ".credentials.json").write_text(json.dumps(login(50)))
    subprocess.run(["sh", REPO / "agents/claude/after-sign-in.sh"], env={**os.environ, "HOME": str(sb.home)},
                   check=True, timeout=10)
    assert json.loads((run / ".credentials.json").read_text()) == login(50)


# --- its chat bridge, chat.mjs, against the SDK's stand-in -----------------------------------

def of(events, kind):
    return [e for e in events if e["type"] == kind]


def ended(**result):
    return {"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": 0, "duration_ms": 1, "result": "", **result}


def turn(bridge, tmp_path, script, text="go", **env):
    """One prompt through the bridge; the events of its turn, and the bridge."""
    b = bridge("claude", tmp_path, script, **env)
    ready = b.until(lambda e: e["type"] == "ready")
    b.say(type="prompt", text=text)
    b.until(lambda e: e["type"] == "turn")
    return b.events[b.events.index(ready) + 1:], b


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_claude_codes_system_messages_become_notices_progress_and_text(tmp_path, bridge):
    system = lambda subtype, **m: {"type": "system", "subtype": subtype, **m}  # noqa: E731
    events, b = turn(bridge, tmp_path, [
        {"type": "tool_progress", "tool_use_id": "t1", "elapsed_time_seconds": 3},  # too soon to say
        {"type": "tool_progress", "tool_use_id": "t1", "elapsed_time_seconds": 7.4},
        system("status", status="compacting"),
        system("compact_boundary", compact_metadata={"trigger": "auto", "pre_tokens": 150000}),
        system("api_retry", error_status=529, attempt=1, max_retries=10),
        system("api_retry", attempt=2, max_retries=10),
        system("local_command_output", content="Total cost: $0"),
        system("informational", level="warning", content="Low disk."),
        system("informational", level="notice", content="FYI."),
        system("informational", level="suggestion", content="Try /compact."),  # a suggestion is not asked for
        system("commands_changed"),
        ended()])
    assert of(events, "progress") == [{"type": "progress", "id": "t1", "seconds": 7}]
    assert [(n["level"], n["text"]) for n in of(events, "notice")] == [
        ("info", "Compacting the conversation…"), ("info", "Conversation compacted (auto), from 150,000 tokens."),
        ("warning", "The API did not answer (529); retry 1 of 10."),
        ("warning", "The API did not answer (no response); retry 2 of 10."),
        ("warning", "Low disk."), ("info", "FYI.")]
    assert [t["text"] for t in of(events, "text")] == ["Total cost: $0"]
    if len(of(b.events, "ready")) < 2:
        b.until(lambda e: e["type"] == "ready")  # its commands, described again
    b.close()


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
@pytest.mark.parametrize("result, error", [
    ({"subtype": "error_max_turns"}, "error max turns"),
    ({"subtype": "error_during_execution", "errors": ["one", "two"]}, "one\ntwo"),
    ({"is_error": True, "result": "Prompt is too long"}, "Prompt is too long"),
])
def test_claudes_failed_turn_says_why(tmp_path, bridge, result, error):
    events, b = turn(bridge, tmp_path, [ended(**result)])
    assert of(events, "turn")[0]["error"] == error
    b.close()


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_claude_failing_for_a_reason_a_retry_cannot_mend_is_not_tried_again(tmp_path, bridge):
    events, b = turn(bridge, tmp_path, [
        {"type": "assistant", "parent_tool_use_id": None, "error": "invalid_request", "message": {"id": "m1", "content": []}},
        ended(is_error=True, result="API Error")], API_RETRY_SECONDS="1")
    assert {"type": "notice", "level": "error", "text": "Claude could not answer (invalid request)."} in events
    b.close()
    assert [c["prompt"] for c in b.calls() if "prompt" in c] == ["go"]
    assert not any("trying again" in e.get("text", "") for e in b.events)


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
@pytest.mark.parametrize("said, decided", [
    ({"answers": {"q": "Go ahead"}}, {"behavior": "allow", "updatedInput": {"plan": "1. Fix it"}}),
    ({"answers": {"q": "Keep planning"}}, {"behavior": "deny", "message": "The user wants to keep planning."}),
    ({"answers": {"q": "Test first"}}, {"behavior": "deny", "message": "The user wants changes to the plan: Test first"}),
    ({"cancel": True}, {"behavior": "deny", "message": "The user wants to keep planning."}),
])
def test_claudes_plan_waits_for_the_pages_go_ahead(tmp_path, bridge, wrapped_sdk, said, decided):
    b = bridge("claude", tmp_path, [{"plan": "1. Fix it"}], AGENT_SDK_DIR=wrapped_sdk)
    b.until(lambda e: e["type"] == "ready")
    b.say(type="prompt", text="plan it")
    asked = b.until(lambda e: e["type"] == "ask")
    assert asked["questions"] == [{"question": "Go ahead with this plan?", "header": "Plan", "plan": "1. Fix it", "multi": False,
                                   "options": [{"label": "Go ahead", "description": "Start working on it."},
                                               {"label": "Keep planning", "description": "Stay in plan mode; say what to change."}]}]
    b.say(type="answer", id=asked["id"], **said)
    assert json.loads(b.until(lambda e: e["type"] == "result")["output"]) == decided
    b.close()

