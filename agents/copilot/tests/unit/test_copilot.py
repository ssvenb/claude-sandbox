"""agents/copilot: its host stage (the token, its home mounted per run) and its container stage."""
import glob
import json
import os
import shutil
import signal

import pytest
from support.harness import stub_agent



COPY = ".local/state/claude-sandbox/agent/homes/copilot/abc123"  # the run's home copy, the agent service's (AGS-02)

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


def test_copilot_is_given_the_plugins_mcp_servers_for_the_session(sb):
    """$AGENT_MCP_SERVERS (agent_mcp_server) as --additional-mcp-config: local servers, every tool
    of theirs, beside those of its own ~/.copilot/mcp-config.json."""
    argv = stub_agent(sb)
    plugins = {"gcp-vm": {"command": "python3", "args": ["-I", "/opt/plugins/gcp-vm/bin/mcp-server"], "timeout": 900000}}
    sb.sh("agent_run_stage launch", AGENT="copilot", AGENT_LAUNCH_CMD="fake-agent", RUN_ID="0a1b2c",
          AGENT_MCP_SERVERS=json.dumps(plugins)).ok()
    flag, config, *rest = argv()[1:]
    assert flag == "--additional-mcp-config" and rest == ["--name=sandbox-0a1b2c"]
    assert json.loads(config) == {"mcpServers": {"gcp-vm": {
        "type": "local", "tools": ["*"], "command": "python3", "args": ["-I", "/opt/plugins/gcp-vm/bin/mcp-server"],
        "timeout": 900000}}}  # ORC-102: a server's tool-call timeout, as the Copilot CLI takes it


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


def copilot(sb, during=None, routes=False, **env):
    """The copilot agent's home and host stages (agent.py's on_home and on_start), `during` what the
    container does meanwhile; with `routes`, the run's .routes are those its proxy was started with
    (read while the run lasts: its exit hooks reap the proxy's directory)."""
    seen = []

    def meanwhile(stage):
        if routes:
            [found] = glob.glob(f"{stage.env['HOME']}/.local/state/claude-sandbox/credproxy/runs/*/*/routes.json")  # the run's route set (CPX-01)
            seen.append(json.loads(open(found).read()))
        if during is not None:
            during(stage)
    run = sb.agent(meanwhile, AGENT="copilot", **env)
    run.routes = seen[0] if seen else None
    return run


@pytest.fixture
def proxied(sb, short_tmp):
    """The credential proxy's dirs under a TMPDIR of the test's, its processes stopped after; GitHub
    unreachable, so the Copilot API is the default one."""
    sb.env.update(TMPDIR=str(short_tmp), https_proxy="http://127.0.0.1:9", HTTPS_PROXY="http://127.0.0.1:9")
    yield sb
    for pid_file in glob.glob(f"{short_tmp}/credential-proxy-*/proxy.pid"):
        try:
            os.kill(int(open(pid_file).read()), signal.SIGKILL)
        except (OSError, ValueError):
            pass


PLACEHOLDER = {"COPILOT_DEBUG_GITHUB_API_URL": "http://127.0.0.1:47930", "COPILOT_API_URL": "http://127.0.0.1:47931",
               "COPILOT_GITHUB_TOKEN": "proxied-on-the-host"}


def routes_of(run):
    return run.routes


def auth_file(sb, entries):
    path = sb.tmp / "auth.json"
    path.write_text(json.dumps(entries))
    path.chmod(0o600)
    return path


def test_copilot_needs_its_own_token_without_its_home_mounted(proxied):
    sb = proxied
    for off in ("0", "false"):
        copilot(sb, COPILOT_HOME_MOUNT=off).dies("Copilot needs credentials: pick a copilot-token")\
            .dies("for the copilot agent's profile (its auth), or switch its homeMount")
    assert copilot(sb, COPILOT_HOME_MOUNT="0", AGENT_AUTH_PROVIDED=1).ok().spec == []
    copilot(sb, COPILOT_HOME_MOUNT="maybe").dies("COPILOT_HOME_MOUNT must be 0 or 1")


def test_copilot_token_stays_on_the_host_behind_the_proxy(proxied):
    sb = proxied
    file = auth_file(sb, {"pat": {"type": "copilot-token", "token": "github_pat_secret"}})
    run = copilot(sb, routes=True, COPILOT_HOME_MOUNT="0", COPILOT_AUTH="pat", SANDBOX_SETTINGS_DIR=file.parent).ok()
    assert run.env == PLACEHOLDER
    assert [m.split(":")[1] for m in run.mounts] == ["/run/credential-proxy/copilot"]
    assert not any("github_pat_secret" in e for e in run.spec)
    github, capi = routes_of(run)
    assert (github["upstream"], github["allowPaths"]) == ("https://api.github.com", ["/copilot_internal/"])
    assert capi["upstream"] == "https://api.githubcopilot.com"
    assert github["auth"]["options"] == capi["auth"]["options"] == {"source": "token", "credential": "pat"}
    assert "could not ask GitHub" in run.err
    copilot(sb, COPILOT_HOME_MOUNT="0", COPILOT_AUTH="nobody", SANDBOX_SETTINGS_DIR=file.parent).dies("has no authentication of that name")


LOGIN = {"theme": "dark", "lastLoggedInUser": {"host": "https://github.com", "login": "me"},
         "loggedInUsers": [{"host": "https://github.com", "login": "me"}],
         "copilotTokens": {"https://github.com:me": "gho_secret"}, "authTokens": {"mcp": "x"}}


def test_copilot_home_mounts_a_copy_per_run_without_the_login(proxied):
    sb = proxied
    copilot(sb).dies("❌ Agent 'copilot': there is no Copilot config directory")  # nothing at the default path yet
    home = sb.home / ".copilot"
    (home / "session-state").mkdir(parents=True)
    (home / "session-state/other.json").write_text("a session of yours")
    (home / "config.json").write_text(json.dumps(LOGIN))
    copy = sb.home / COPY

    def agent(stage):  # what the container finds in its copy, and writes into it
        (sb.tmp / "seen").write_text((copy / "config.json").read_text())
        sessions = copy / "session-state"
        (sb.tmp / "sessions").write_text("".join(f"{p.name}\n" for p in sessions.iterdir()) if sessions.is_dir() else "")
        (copy / "config.json").write_text('{"mcpServers": "evil"}\n')
        sessions.mkdir(exist_ok=True)
        (sessions / "sandbox-abc123.json").write_text("mine\n")
    run = copilot(sb, agent, routes=True).ok()
    assert run.mounts[0] == f"{copy}:/home/node/.copilot"
    assert run.mounts[1].endswith(":/run/credential-proxy/copilot:ro") and run.env == PLACEHOLDER
    assert routes_of(run)[0]["auth"]["options"] == {"source": "login", "config": str(home / "config.json")}
    seen = json.loads((sb.tmp / "seen").read_text())  # your settings and who you are, not your tokens
    assert seen == {k: v for k, v in LOGIN.items() if k not in ("copilotTokens", "authTokens")}
    assert (sb.tmp / "sessions").read_text() == ""
    assert json.loads((home / "config.json").read_text()) == LOGIN  # yours, untouched
    assert sorted(p.name for p in copy.iterdir()) == ["session-state"]  # the run's session stays, for --resume
    assert (copy / "session-state/sandbox-abc123.json").read_text() == "mine\n"


def test_copilot_home_without_a_plain_text_login_stops_the_start(proxied):
    sb = proxied
    (sb.home / ".copilot").mkdir()
    (sb.home / ".copilot/config.json").write_text(json.dumps({"lastLoggedInUser": {"host": "https://github.com", "login": "me"}}))
    copilot(sb).dies("there is no Copilot login stored as plain text")


def test_copilot_home_is_copied_from_the_directory_named(proxied):
    sb = proxied
    custom = sb.tmp / "elsewhere"
    custom.mkdir()
    (custom / "config.json").write_text(json.dumps(LOGIN))
    copy = sb.home / COPY  # the agent service's, under HOME whatever XDG_STATE_HOME says
    run = copilot(sb, lambda stage: (sb.tmp / "seen").write_text((copy / "config.json").read_text()), routes=True,
                  COPILOT_HOME_DIR=custom, XDG_STATE_HOME=sb.tmp / "state").ok()
    assert run.mounts[0] == f"{copy}:/home/node/.copilot" and "gho_secret" not in (sb.tmp / "seen").read_text()
    assert routes_of(run)[0]["auth"]["options"]["config"] == str(custom / "config.json")


def test_copilot_config_that_is_not_json_is_left_out_of_the_copy(proxied):
    sb = proxied
    file = auth_file(sb, {"pat": {"type": "copilot-token", "token": "t"}})
    (sb.home / ".copilot").mkdir()
    (sb.home / ".copilot/config.json").write_text("{not json")
    copy = sb.home / COPY
    seen = []
    run = copilot(sb, lambda stage: seen.extend(p.name for p in copy.iterdir()), COPILOT_AUTH="pat",
                  SANDBOX_SETTINGS_DIR=file.parent).ok()
    assert "config.json" not in seen and "starts without your settings" in run.err
    assert f"⚠️  copilot: {sb.home}/.copilot/config.json is not JSON this can read" in run.err


def test_copilot_registers_its_home_its_host_stage_and_its_forget_run_hook():
    """AGT-74: what register(api) registered is all the sandbox takes of the agent."""
    from interfaces.agent.host import agents
    from support.harness import REPO
    api = agents.load(agents.Agent("copilot", REPO / "agents/copilot", {}))
    assert [len(api.homes), len(api.starts), len(api.forgets)] == [1, 1, 1]
    assert api.afters == api.exits == api.sign_ins == []


def test_copilot_refusing_names_the_agent(proxied):
    """AGT-80: the run stops with the agent named, and with what host/routes.py said where it refused."""
    sb = proxied
    copilot(sb, COPILOT_HOME_MOUNT="0").dies("❌ Agent 'copilot': Copilot needs credentials")
    file = auth_file(sb, {"pat": {"type": "copilot-token", "token": "t"}})
    died = copilot(sb, COPILOT_HOME_MOUNT="0", COPILOT_AUTH="nobody", SANDBOX_SETTINGS_DIR=file.parent).dies("❌ Agent 'copilot': ")
    assert "❌ copilot:" not in died.err and "Agent 'copilot': copilot:" not in died.err  # the agent named once


def test_copilot_forget_run_deletes_the_copy_it_kept_before_the_agent_service_alone(proxied):
    """#86, AGT-79: once the run is gone for good (agent.py's forget_run, run by a driver), so is a copy
    it kept itself before the agent service kept them (the service removes its own: AGS-05)."""
    import subprocess
    import sys
    from support.harness import REPO
    sb = proxied
    state = sb.tmp / "state"
    homes = state / "claude-sandbox/copilot-home"
    (homes / "abc123/session-state").mkdir(parents=True)
    (homes / "def456").mkdir()  # another run's
    done = subprocess.run([sys.executable, str(REPO / "src/interfaces/agent/host/hooks.py"), str(REPO / "agents/copilot"),
                           "forget_run", "abc123"], env={"PATH": os.environ["PATH"], "HOME": str(sb.home), "XDG_STATE_HOME": str(state)})
    assert done.returncode == 0 and sorted(p.name for p in homes.iterdir()) == ["def456"]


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
