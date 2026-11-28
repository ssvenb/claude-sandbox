"""agents/claude: its host stage (the token, its home mounted per run) and its container stage
(seeding, launch, resume)."""
import json
import os
import shutil
import subprocess

import pytest
from support.harness import REPO, stub_agent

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
    assert sb.agent(CLAUDE_HOME_MOUNT="0", AGENT_AUTH_PROVIDED=1).ok().args == []


@pytest.mark.parametrize("effort", ["low", "medium", "high", "xhigh", "max"])
def test_claude_effort_is_forwarded(sb, effort):
    assert sb.agent(CLAUDE_HOME_MOUNT="0", AGENT_AUTH_PROVIDED=1, CLAUDE_EFFORT=effort).ok().env == {"CLAUDE_EFFORT": effort}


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
    assert run.args == ["-v", f"{copy}:/home/node/.claude"]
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
