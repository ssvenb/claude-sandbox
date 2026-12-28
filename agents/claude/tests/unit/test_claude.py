"""agents/claude: its host stage (the token, its home copy per run) and its container stage
(seeding, launch, resume)."""
import json
import shutil

import pytest
from support.agents import auth_file, keep_login
from support.routes import served
from support.harness import stub_agent

# --- agents --------------------------------------------------------------------------------


COPY = ".local/state/claude-sandbox/agent/homes/claude/abc123"  # the run's home copy, the agent service's (AGS-02)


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


def test_claude_config_holds_only_the_mcp_servers_the_host_allowed(sb):
    """CLAUDE_MCP_SERVERS (agent.py's host stage): written as the run's servers beside Playwright's, and whatever
    else a config held goes; claude.ai's connectors are not looked up in the container."""
    (sb.home / ".claude.json").write_text(json.dumps({"mcpServers": {"planted": {"command": "x"}}}))
    allowed = {"linear": {"type": "http", "url": "http://127.0.0.1:47922/mcp"}}
    run = sb.sh('agent_run_stage agent-init\necho "$ENABLE_CLAUDEAI_MCP_SERVERS"',
                CLAUDE_MCP_SERVERS=json.dumps(allowed)).ok()
    assert run.out == "false\n"
    servers = json.loads((sb.home / ".claude.json").read_text())["mcpServers"]
    assert sorted(servers) == ["linear", "playwright"] and servers["linear"] == allowed["linear"]


def test_claude_seeding_keeps_an_existing_config(sb):
    (sb.home / ".claude.json").write_text(json.dumps(
        {"theme": "light", "oauthAccount": {"id": 1}, "projects": {"/other": {"x": 1}}}))
    sb.sh("agent_run_stage agent-init").ok()
    cfg = json.loads((sb.home / ".claude.json").read_text())
    assert cfg["theme"] == "light" and cfg["oauthAccount"] == {"id": 1}
    assert cfg["projects"]["/other"] == {"x": 1} and cfg["projects"]["/workspace"]["hasTrustDialogAccepted"]


@pytest.mark.parametrize("prompt, effort, tail", [
    ("", None, ["--effort", "medium", "--model", "claude-opus-5-5"]),
    ("Line one.\nLine two.", "max", ["--effort", "max", "--model", "claude-opus-5-5", "--append-system-prompt", "Line one.\nLine two."]),
])
def test_claude_launch(sb, prompt, effort, tail):
    argv = stub_agent(sb)
    sb.sh("agent_run_stage launch", AGENT_LAUNCH_CMD="fake-agent --wrapped", AGENT_PROMPT=prompt,
          CLAUDE_EFFORT=effort, RUN_ID="0a1b2c").ok()
    assert argv() == ["--wrapped", "--dangerously-skip-permissions",
                      "--session-id", CLAUDE_SESSION, *tail]


CLAUDE_SESSION = "5a4db0c0-0000-4000-8000-0000000a1b2c"


@pytest.mark.parametrize("ui", ["", "chat"])
def test_claude_is_given_the_plugins_mcp_servers_beside_its_own(sb, ui):
    """$AGENT_MCP_SERVERS (agent_mcp_server) joins ~/.claude.json's servers as stdio ones, before
    the terminal or the chat bridge starts: both read them there."""
    (sb.home / ".claude.json").write_text(json.dumps({"theme": "light", "mcpServers": {"playwright": {"command": "p"}}}))
    stub_agent(sb)
    sb.stub("sandbox-node", "exit 0\n")
    plugins = {"a-plugin": {"command": "python3", "args": ["-I", "/opt/plugins/a-plugin/bin/mcp-server"]},
               "another-plugin": {"command": "o", "args": [], "timeout": 900000}}  # its tool-call timeout, kept
    sb.sh("agent_run_stage launch", AGENT_LAUNCH_CMD="fake-agent", RUN_ID="0a1b2c", AGENT_UI=ui,
          SANDBOX_NODE=sb.tmp / "bin/sandbox-node", AGENT_MCP_SERVERS=json.dumps(plugins)).ok()
    cfg = json.loads((sb.home / ".claude.json").read_text())
    assert cfg["theme"] == "light" and cfg["mcpServers"] == {
        "playwright": {"command": "p"},
        "a-plugin": {"type": "stdio", "command": "python3", "args": ["-I", "/opt/plugins/a-plugin/bin/mcp-server"]},
        "another-plugin": {"type": "stdio", "command": "o", "args": [], "timeout": 900000}}


def test_claude_without_plugin_mcp_servers_leaves_its_config_alone(sb):
    (sb.home / ".claude.json").write_text('{"theme": "light"}')
    stub_agent(sb)
    sb.sh("agent_run_stage launch", AGENT_LAUNCH_CMD="fake-agent", RUN_ID="0a1b2c").ok()
    assert (sb.home / ".claude.json").read_text() == '{"theme": "light"}'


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


@pytest.fixture
def proxied(sb, short_tmp):
    """The credential proxy's dirs under a TMPDIR of the test's."""
    sb.env["TMPDIR"] = str(short_tmp)
    return sb


class Routes:
    """A `during` that keeps the routes the agent's host stage served, as the proxy was started with
    them (read while the run lasts: its exit hooks reap the proxy's directory)."""

    def __init__(self):
        self.routes = None

    def __call__(self, stage):
        [self.routes] = served(stage.env["HOME"]).values()  # the run's one route set (CPX-01)


PLACEHOLDER = {"ANTHROPIC_BASE_URL": "http://127.0.0.1:47920", "CLAUDE_CODE_OAUTH_TOKEN": "proxied-on-the-host"}


def test_claude_needs_a_token_a_login_or_a_plugins_credentials(proxied):
    claude(proxied).dies("❌ Agent 'claude': Claude Code needs credentials: sign in to Claude on the dashboard, or pick a claude-token")  # SET-04


def test_claude_token_stays_on_the_host_behind_the_proxy(proxied):
    """CLAUDE_AUTH names a claude-token: the proxy reads it, the container gets a placeholder and the
    proxy's address."""
    sb = proxied
    file = auth_file(sb, {"max": {"type": "claude-token", "token": "oat-secret"}})
    run = claude(sb, routes=True, CLAUDE_AUTH="max", SANDBOX_SETTINGS_DIR=file.parent).ok()
    assert run.env == PLACEHOLDER
    assert run.volumes == ["home/claude/abc123:/home/node/.claude"]
    assert run.mounts == [] and run.files == {"/run/credential-proxy/claude": {"routes": b"47920 anthropic 0\n"}}
    assert not any("oat-secret" in e for e in run.spec)
    [anthropic] = run.routes
    assert anthropic["upstream"] == "https://api.anthropic.com" and anthropic["containers"] == "sandbox"
    assert anthropic["auth"]["options"] == {"source": "token", "credential": "max"}
    assert anthropic["allowPaths"] == ["/v1/messages", "/v1/models"] and not anthropic["rewriteUrls"]
    assert anthropic["stream"] and not anthropic["brief"]
    # An entry that is not there stops the start, saying so.
    died = claude(sb, CLAUDE_AUTH="nobody", SANDBOX_SETTINGS_DIR=file.parent) \
        .dies("❌ Agent 'claude': the routes cannot be served")
    assert "has no authentication of that name" in died.err


def test_claude_token_is_optional_when_a_plugin_brings_credentials(sb):
    spec = sb.agent(AGENT_AUTH_PROVIDED=1).ok().spec
    assert [e for e in spec if not e.startswith("secret:/run/credentials:")] == ["volume:rw:/home/node/.claude:home/claude/abc123"]  # (credentials: which every run has: it was opened there)


def test_claude_runs_at_the_roles_effort(sb):
    """SET-57, SET-59: the role's (the sandbox's AGENT_EFFORT), as launch.sh and chat.mjs read it."""
    assert sb.agent(AGENT_AUTH_PROVIDED=1, AGENT_EFFORT="xhigh").ok().env == {"CLAUDE_EFFORT": "xhigh"}


def test_claude_takes_neither_effort_nor_model_from_anywhere_but_the_role(sb):
    """SET-05, SET-06 are gone: a CLAUDE_EFFORT or CLAUDE_MODEL around the host stage is not the run's."""
    assert sb.agent(AGENT_AUTH_PROVIDED=1, CLAUDE_EFFORT="max", CLAUDE_MODEL="haiku").ok().env == {}


def test_claude_runs_on_the_roles_model_else_claude_opus_5_5(sb):
    """SET-77, SET-60. Not Claude Code's own default: behind the credential proxy it cannot see your
    plan, and starts on Sonnet."""
    assert sb.agent(AGENT_AUTH_PROVIDED=1, AGENT_MODEL="claude-sonnet-5-5").ok().env == {"CLAUDE_MODEL": "claude-sonnet-5-5"}
    argv = stub_agent(sb)
    sb.sh("agent_run_stage launch", AGENT_LAUNCH_CMD="fake-agent", CLAUDE_MODEL="claude-sonnet-5-5", RUN_ID="0a1b2c").ok()
    assert argv()[-4:] == ["--effort", "medium", "--model", "claude-sonnet-5-5"]
    sb.sh("agent_run_stage launch", AGENT_LAUNCH_CMD="fake-agent", RUN_ID="0a1b2c").ok()
    assert argv()[-4:] == ["--effort", "medium", "--model", "claude-opus-5-5"]


def test_claude_runs_with_the_profiles_environment_variables_over_its_settings(sb):
    """SET-55: the host stage hands them over, as strings; the container's Claude Code settings carry
    them, over those of the ~/.claude/settings.json there."""
    agent = lambda env: sb.agent(AGENT_AUTH_PROVIDED=1, CLAUDE_ENV=json.dumps(env))  # noqa: E731
    assert agent({"BASH_DEFAULT_TIMEOUT_MS": 60000, "MY_FLAG": "1"}).ok().env == {
        "CLAUDE_ENV": '{"BASH_DEFAULT_TIMEOUT_MS":"60000","MY_FLAG":"1"}'}
    assert sb.agent(AGENT_AUTH_PROVIDED=1).ok().env == {}  # none: nothing
    (sb.home / ".claude").mkdir()
    (sb.home / ".claude/settings.json").write_text(json.dumps({"model": "x", "env": {"MY_FLAG": "0", "KEPT": "k"}}))
    sb.sh("agent_run_stage agent-init", CLAUDE_ENV='{"MY_FLAG":"1"}').ok()
    assert json.loads((sb.home / ".claude/settings.json").read_text()) == {"model": "x", "env": {"MY_FLAG": "1", "KEPT": "k"}}


@pytest.mark.parametrize("env, message", [
    ({"1X": "a"}, "'1X' is not a variable's name"),
    ({"A-B": "a"}, "'A-B' is not a variable's name"),
    ({"ANTHROPIC_BASE_URL": "http://x"}, "ANTHROPIC_BASE_URL is the sandbox's own"),
    ({"ANTHROPIC_API_KEY": "sk"}, "ANTHROPIC_API_KEY is the sandbox's own"),
    ({"ANTHROPIC_AUTH_TOKEN": "t"}, "ANTHROPIC_AUTH_TOKEN is the sandbox's own"),
    ({"CLAUDE_CODE_OAUTH_TOKEN": "t"}, "CLAUDE_CODE_OAUTH_TOKEN is the sandbox's own"),
    ({"DISABLE_AUTOUPDATER": "0"}, "DISABLE_AUTOUPDATER is the sandbox's own"),  # SEC-22
    ({"ENABLE_CLAUDEAI_MCP_SERVERS": "true"}, "ENABLE_CLAUDEAI_MCP_SERVERS is the sandbox's own"),  # the host's connectors alone
    (["A"], "must be an object of names and values"),
])
def test_claude_refuses_an_environment_variable_it_cannot_take(sb, env, message):
    """SET-56."""
    sb.agent(AGENT_AUTH_PROVIDED=1, CLAUDE_ENV=json.dumps(env)).dies(message)


def test_claude_effort_is_validated(sb):
    """SET-61: one that reached the host stage anyway (run.sh --set AGENT_EFFORT=…)."""
    sb.agent(AGENT_AUTH_PROVIDED=1, AGENT_EFFORT="turbo").dies(
        "reasoning effort must be one of: low, medium, high, xhigh, max")


def claude(sb, during=None, routes=False, **env):
    """The claude agent's home and host stages (agent.py's on_home and on_start), `during` what the
    container does meanwhile; with `routes`, the run's .routes are those its proxy was started with."""
    seen = Routes()

    def meanwhile(stage):
        if routes:
            seen(stage)
        if during is not None:
            during(stage)
    run = sb.agent(meanwhile, **env)
    run.routes = seen.routes
    return run


def login(expires, token="t"):
    return {"claudeAiOauth": {"accessToken": token, "refreshToken": f"r-{token}", "expiresAt": expires}}


@pytest.fixture
def signed_in(proxied):
    """Somebody has signed in to Claude on the dashboard; and has a ~/.claude of their own, of which nothing is the sandbox's (USR-01)."""
    keep_login(proxied.home, "claude", login(4102444800000))
    mine = proxied.home / ".claude"
    (mine / "projects/-workspace/memory").mkdir(parents=True)
    (mine / "projects/-workspace/memory/MEMORY.md").write_text("- a fact")
    (mine / "settings.json").write_text("{}")
    (mine / ".credentials.json").write_text(json.dumps(login(100, "of-the-home")))
    return proxied


def test_AGT_96_AGT_94_the_runs_home_copy_is_its_claude_directory_and_holds_nothing_of_the_users(signed_in):
    sb, copy, seen = signed_in, signed_in.home / COPY, []
    run = claude(sb, lambda stage: seen.extend(copy.rglob("*")), routes=True, XDG_STATE_HOME=sb.tmp / "state").ok()
    assert run.volumes == ["home/claude/abc123:/home/node/.claude"] and seen == [] and copy.stat().st_mode & 0o777 == 0o700
    assert run.mounts == [] and "/run/credential-proxy/claude" in run.files  # which port is which of its routes (CPX-08)
    assert run.env == PLACEHOLDER  # the login, through the proxy
    [anthropic] = run.routes
    assert anthropic["auth"]["options"] == {"source": "login"}


def test_AGT_85_a_login_that_is_none_stops_the_start(proxied):
    keep_login(proxied.home, "claude", {"mcpOAuth": {}})
    claude(proxied).dies("❌ Agent 'claude': there is no Claude login to run on: sign in to Claude on the dashboard")


def test_SET_03_claude_token_wins_over_the_login(signed_in):
    file = auth_file(signed_in, {"max": {"type": "claude-token", "token": "oat"}})
    run = claude(signed_in, routes=True, CLAUDE_AUTH="max", SANDBOX_SETTINGS_DIR=file.parent).ok()
    assert run.routes[0]["auth"]["options"] == {"source": "token", "credential": "max"}


def test_AGT_96_what_the_run_left_there_is_there_when_it_is_resumed(signed_in):
    copy, mine = signed_in.home / COPY, signed_in.home / ".claude"

    def agent(stage):  # what the container writes into its copy
        (copy / "settings.json").write_text('{"theme": "dark"}\n')
        (copy / "projects/-workspace").mkdir(parents=True)
        (copy / "projects/-workspace/abc.jsonl").write_text("talk\n")
    claude(signed_in, agent).ok()
    resumed = []
    claude(signed_in, lambda stage: resumed.extend(sorted(str(p.relative_to(copy)) for p in copy.rglob("*") if p.is_file())), RESUME=1).ok()
    assert resumed == ["projects/-workspace/abc.jsonl", "settings.json"]
    assert (mine / "settings.json").read_text() == "{}" and not (mine / "projects/-workspace/abc.jsonl").exists()  # nothing comes back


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



def test_claude_registers_its_home_and_its_host_stage_and_no_forget_run_hook():
    """AGT-74: what register(api) registered is all the sandbox takes of the agent. SVC-50: no
    forget_run hook: the agent service drops the run's copies, the one kept before it too (AGS-05)."""
    from interfaces.agent.host import agents
    from support.harness import REPO
    api = agents.load(agents.Agent("claude", REPO / "agents/claude", {}))
    assert [len(api.homes), len(api.starts), len(api.forgets)] == [1, 1, 0]
    assert api.afters == api.exits == api.sign_ins == []


def test_claude_stops_with_what_its_routes_say_where_they_cannot_be_planned(signed_in):
    """host/routes.py refusing (an mcp setting that is no JSON) stops the run with its message, the agent named."""
    died = claude(signed_in, CLAUDE_MCP="{not json").dies("❌ Agent 'claude': ")
    assert "❌ claude:" not in died.err and "Agent 'claude': claude:" not in died.err  # the agent named once


def test_claude_environment_variables_are_strings_as_jq_compacts_them(sb):
    """SET-55: a value that is not a string is its JSON text, the object written compact."""
    env = {"B": True, "A": 1.5, "C": None, "D": {"x": [1, "é"]}, "E": "é s"}
    run = sb.agent(AGENT_AUTH_PROVIDED=1, CLAUDE_ENV=json.dumps(env)).ok()
    assert run.env["CLAUDE_ENV"] == '{"B":"true","A":"1.5","C":"null","D":"{\\"x\\":[1,\\"é\\"]}","E":"é s"}'
    assert json.loads(run.env["CLAUDE_ENV"])["D"] == '{"x":[1,"é"]}'
