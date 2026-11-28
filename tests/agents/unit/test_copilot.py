"""agents/copilot: its host stage (the token, its home mounted per run) and its container stage."""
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
    assert sb.agent(AGENT="copilot", AGENT_AUTH_PROVIDED=1).ok().args == []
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
    assert run.args == ["-v", f"{copy}:/home/node/.copilot"]
    assert (sb.tmp / "seen").read_text() == "{}" and (sb.tmp / "sessions").read_text() == ""
    assert (home / "config.json").read_text() == "{}"  # yours, untouched
    assert sorted(p.name for p in copy.iterdir()) == ["session-state"]  # the run's session stays, for --resume
    assert (copy / "session-state/sandbox-abc123.json").read_text() == "mine\n"
