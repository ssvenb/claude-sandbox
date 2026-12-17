"""agents/deepseek: its host stage (the API key behind the proxy, its per-run home), its container
stages (a web chat only) and its chat bridge, chat.mjs, against the ACP SDK's stand-in."""
import glob
import json
import os
import shutil
import signal
import subprocess
import sys

import pytest
from support.harness import REPO

V4_PRO = '["deepseek-official","deepseek-v4-pro"]'
FLASH = '["deepseek-official","deepseek-v4-flash"]'


def test_deepseek_approves_everything_and_sends_no_telemetry(sb):
    run = sb.sh('agent_run_stage agent-init\necho "$DSH_PERMISSION_MODE $DSH_TELEMETRY_DISABLED"', AGENT="deepseek").ok()
    assert run.out == "danger-full-access 1\n"


def test_deepseek_says_how_long_it_waits_for_an_mcp_tool_call(sb):
    """ORC-102: dsh's MCP client gives a tool call 60 s, which no ACP server config raises: a plugin's
    long poll keeps within it."""
    run = sb.sh('agent_run_stage agent-init\necho "$(agent_mcp_tool_limit)"', AGENT="deepseek").ok()
    assert run.out == "60\n"


def test_deepseek_refuses_a_terminal(sb):
    run = sb.sh("agent_run_stage launch", AGENT="deepseek", AGENT_PROMPT="Context.")
    assert run.code == 1 and "has no terminal interface" in run.err


def test_deepseeks_briefing_is_its_user_global_instructions(sb):
    """~/.agents/AGENTS.md, which dsh puts into its system prompt: context, not a task."""
    sb.stub("sandbox-node", "exit 0\n")
    sb.sh("agent_run_stage launch", AGENT="deepseek", AGENT_UI="chat", AGENT_PROMPT="Context.",
          SANDBOX_NODE=sb.tmp / "bin/sandbox-node").ok()
    assert (sb.home / ".agents/AGENTS.md").read_text() == "Context.\n"


def deepseek(sb, routes=False, **env):
    """The deepseek agent's host stage (agent.py's on_start); with `routes`, the run's .routes are
    those its proxy was started with (read while the run lasts: its exit hooks reap the proxy's
    directory)."""
    seen = []

    def meanwhile(stage):
        if routes:
            [found] = glob.glob(f"{stage.env['HOME']}/.local/state/claude-sandbox/credproxy/runs/*/*/routes.json")  # the run's route set (CPX-01)
            seen.append(json.loads(open(found).read()))
    run = sb.agent(meanwhile, AGENT="deepseek", **env)
    run.routes = seen[0] if seen else None
    return run


@pytest.fixture
def proxied(sb, short_tmp):
    """The credential proxy's dirs under a TMPDIR of the test's, its processes stopped after."""
    sb.env.update(TMPDIR=str(short_tmp))
    yield sb
    for pid_file in glob.glob(f"{short_tmp}/credential-proxy-*/proxy.pid"):
        try:
            os.kill(int(open(pid_file).read()), signal.SIGKILL)
        except (OSError, ValueError):
            pass


def auth_file(sb, entries):
    path = sb.tmp / "auth.json"
    path.write_text(json.dumps(entries))
    path.chmod(0o600)
    return path


def test_deepseek_needs_an_api_key(proxied):
    sb = proxied
    deepseek(sb).dies("DeepSeek needs an API key")
    assert not any(":/run/credential-proxy" in m for m in deepseek(sb, AGENT_AUTH_PROVIDED=1).ok().mounts)


def test_deepseeks_key_stays_on_the_host_behind_the_proxy(proxied):
    sb = proxied
    file = auth_file(sb, {"ds": {"type": "api-key", "key": "sk-secret"}})
    run = deepseek(sb, routes=True, DEEPSEEK_AUTH="ds", AGENT_MODEL="deepseek-flash", SANDBOX_SETTINGS_DIR=file.parent).ok()
    assert run.env == {"DEEPSEEK_BASE_URL": "http://127.0.0.1:47940/anthropic", "DEEPSEEK_API_KEY": "proxied-on-the-host",
                       "DEEPSEEK_MODEL": "deepseek-flash"}
    assert not any("sk-secret" in e for e in run.spec)
    [route] = run.routes
    assert (route["upstream"], route["auth"]) == ("https://api.deepseek.com", {"credential": "ds", "header": "x-api-key"})
    assert route["allowPaths"] == ["/anthropic/", "/models", "/v1/tools/"]
    deepseek(sb, DEEPSEEK_AUTH="nobody", SANDBOX_SETTINGS_DIR=file.parent).dies("has no authentication of that name")


def test_deepseeks_api_url_is_configurable(proxied):
    """A gateway or a regional endpoint, path prefix and all; an http(s) URL alone."""
    sb = proxied
    file = auth_file(sb, {"ds": {"type": "api-key", "key": "k"}})
    run = deepseek(sb, routes=True, DEEPSEEK_AUTH="ds", SANDBOX_SETTINGS_DIR=file.parent,
                   DEEPSEEK_API_URL="https://gateway.example/deepseek/").ok()
    [route] = run.routes
    assert route["upstream"] == "https://gateway.example/deepseek"
    for bad in ("api.deepseek.com", "ftp://x", "https://x y"):
        deepseek(sb, DEEPSEEK_AUTH="ds", SANDBOX_SETTINGS_DIR=file.parent,
                 DEEPSEEK_API_URL=bad).dies("❌ Agent 'deepseek': DEEPSEEK_API_URL must be an http(s) URL")
    # One slash off the end alone; a URL without one is kept whole.
    run = deepseek(sb, routes=True, DEEPSEEK_AUTH="ds", SANDBOX_SETTINGS_DIR=file.parent, DEEPSEEK_API_URL="http://gw:8080/p").ok()
    assert run.routes[0]["upstream"] == "http://gw:8080/p"


def test_deepseeks_home_is_kept_per_run_and_forgotten_with_it(proxied):
    sb = proxied
    file = auth_file(sb, {"ds": {"type": "api-key", "key": "k"}})
    state = sb.tmp / "state"
    run = deepseek(sb, DEEPSEEK_AUTH="ds", SANDBOX_SETTINGS_DIR=file.parent, XDG_STATE_HOME=state).ok()
    copy = sb.home / ".local/state/claude-sandbox/agent/homes/deepseek/abc123"  # the agent service's (AGS-02)
    assert f"{copy}:/home/node/.dsh" in run.mounts and copy.is_dir()
    # One it kept itself before the agent service did, never moved there: forget_run removes it.
    homes = state / "claude-sandbox/deepseek-home"
    (homes / "abc123").mkdir(parents=True)
    (homes / "def456").mkdir()  # another run's
    # AGT-79: agent.py's forget_run, as the driver interface runs it (the agent interface's hooks.py).
    subprocess.run([sys.executable, str(REPO / "src/interfaces/agent/host/hooks.py"), str(REPO / "agents/deepseek"),
                    "forget_run", "abc123"], check=True,
                   env={"PATH": os.environ["PATH"], "HOME": str(sb.home), "XDG_STATE_HOME": str(state)})
    assert sorted(p.name for p in homes.iterdir()) == ["def456"]


def test_deepseek_registers_its_host_stage_and_its_forget_run_hook():
    """AGT-74: what register(api) registered is all the sandbox takes of the agent: no home of its own."""
    from interfaces.agent.host import agents
    api = agents.load(agents.Agent("deepseek", REPO / "agents/deepseek", {}))
    assert [len(api.homes), len(api.starts), len(api.forgets)] == [0, 1, 1]


def test_deepseek_refusing_names_the_agent(proxied):
    """AGT-80."""
    deepseek(proxied).dies("❌ Agent 'deepseek': DeepSeek needs an API key")


# --- its chat bridge, chat.mjs, against the SDK's stand-in -----------------------------------

needs_node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")


def started(bridge, tmp_path, script, **env):
    b = bridge("deepseek", tmp_path, script, **env)
    b.until(lambda e: e["type"] == "ready")
    return b


@needs_node
def test_deepseek_starts_on_v4_pro(tmp_path, bridge):
    """AGT-56 without a run's model. Its models and efforts are the composer's dropdowns too (WEB-213, WEB-214)."""
    b = started(bridge, tmp_path, [])
    ready = b.events[-1]
    assert (ready["model"], ready["effort"]) == (V4_PRO, "high")
    assert ready["models"] == [{"id": FLASH, "name": "deepseek-v4-flash", "description": ""},
                               {"id": V4_PRO, "name": "DeepSeek-V4-Pro", "description": "Stronger."}]
    assert ready["efforts"] == ["off", "high", "max"]
    b.close()
    calls = b.calls()
    assert calls[1] == {"newSession": {"cwd": str(tmp_path / "work"), "mcpServers": []}}
    assert {"set": {"sessionId": "session-1", "configId": "model", "value": V4_PRO}} in calls
    assert (tmp_path / ".dsh/sandbox-session").read_text() == "session-1"  # for a resumed run


@needs_node
def test_deepseek_model_named_or_unknown(tmp_path, bridge):
    """AGT-56, AGT-57: the run's model (as agent.py hands it on), or a warning on dsh's default."""
    b = started(bridge, tmp_path, [], DEEPSEEK_MODEL="deepseek-v4-flash")
    assert b.events[-1]["model"] == FLASH and not any("set" in c for c in b.calls())
    b.close()
    b = bridge("deepseek", tmp_path, [], DEEPSEEK_MODEL="gpt-9")
    assert b.until(lambda e: e["type"] == "notice") == {"type": "notice", "level": "warning",
                                                         "text": "DeepSeek Harness offers no model gpt-9."}
    b.close()


TURN = [
    {"sessionUpdate": "agent_thought_chunk", "messageId": "m1", "content": {"type": "text", "text": "Hm."}},
    {"sessionUpdate": "tool_call", "toolCallId": "t1", "title": "bash", "status": "in_progress", "rawInput": {"command": "ls"}},
    {"sessionUpdate": "tool_call_update", "toolCallId": "t1", "status": "completed",
     "content": [{"type": "content", "content": {"type": "text", "text": "a\nb"}}]},
    {"sessionUpdate": "tool_call", "toolCallId": "t2", "title": "read", "rawInput": {}},
    {"sessionUpdate": "tool_call_update", "toolCallId": "t2", "status": "failed",
     "content": [{"type": "content", "content": {"type": "text", "text": "No such file."}}]},
    {"sessionUpdate": "plan", "entries": [{"content": "Do it", "status": "in_progress"}, {"content": "Done", "status": "completed"},
                                          {"content": "Next", "status": "pending"}]},
    {"sessionUpdate": "agent_message_chunk", "messageId": "m2", "content": {"type": "text", "text": "All done."}},
    {"sessionUpdate": "usage_update", "used": 6000, "size": 1048576},
]


@needs_node
def test_deepseeks_turn_becomes_chat_events(tmp_path, bridge):
    b = started(bridge, tmp_path, TURN)
    b.say(type="prompt", text="go")
    turn = b.until(lambda e: e["type"] == "turn")
    events = [e for e in b.events[b.events.index({"type": "status", "state": "working"}):] if e["type"] != "status"]
    assert events[:-1] == [
        {"type": "delta", "id": "m1:thinking", "kind": "thinking", "text": "Hm."},
        {"type": "tool", "id": "t1", "name": "bash", "input": {"command": "ls"}},
        {"type": "result", "id": "t1", "error": False, "output": "a\nb"},
        {"type": "tool", "id": "t2", "name": "read", "input": {}},
        {"type": "result", "id": "t2", "error": True, "output": "No such file."},
        {"type": "todos", "items": [{"text": "Do it", "status": "active"}, {"text": "Done", "status": "done"},
                                    {"text": "Next", "status": "pending"}]},
        {"type": "delta", "id": "m2", "kind": "text", "text": "All done."},
    ]
    assert turn["context"] == {"used": 6000, "max": 1048576}
    assert b.until(lambda e: e["type"] == "status") == {"type": "status", "state": "idle"}
    b.close()
    assert {"prompt": {"sessionId": "session-1", "prompt": [{"type": "text", "text": "go"}]}} in b.calls()


@needs_node
def test_deepseeks_commands_and_skills_are_offered_to_the_composer(tmp_path, bridge):
    """WEB-80: what dsh lists (ACP's available_commands_update) goes to the composer, in `ready`'s commands."""
    b = started(bridge, tmp_path, [{"sessionUpdate": "available_commands_update", "availableCommands": [
        {"name": "compact", "description": "Compact it"}, {"name": "review", "description": "Review", "input": {"hint": "what"}}]}])
    assert b.events[-1]["commands"] == []  # none listed yet
    b.say(type="prompt", text="go")
    ready = b.until(lambda e: e["type"] == "ready")
    assert ready["commands"] == [{"name": "compact", "description": "Compact it", "hint": ""},
                                 {"name": "review", "description": "Review", "hint": "what"}]
    assert ready["model"] == V4_PRO  # the rest as it was
    b.close()


@needs_node
def test_deepseeks_permission_is_granted_and_an_odd_stop_told(tmp_path, bridge):
    options = [{"optionId": "reject-once", "kind": "reject_once"}, {"optionId": "allow-once", "kind": "allow_once"}]
    b = started(bridge, tmp_path, [{"permission": options}], FAKE_STOP="max_tokens")
    b.say(type="prompt", text="go", images=[{"type": "image/png", "data": "AAAA"}])
    b.until(lambda e: e["type"] == "turn")
    said = {e.get("id"): e["text"] for e in b.events if e["type"] in ("delta", "notice")}
    assert json.loads(said["answered"]) == {"outcome": {"outcome": "selected", "optionId": "allow-once"}}
    notices = [e["text"] for e in b.events if e["type"] == "notice"]
    assert notices == ["DeepSeek Harness takes no pictures over ACP: they were left out.", "The turn ended: max_tokens."]
    b.close()


@needs_node
def test_deepseek_is_interrupted_and_set_to_the_model_and_effort_picked(tmp_path, bridge):
    """WEB-216, ORC-84: a pick in the composer, or the effort its session is started at; in the order
    they came. One it does not offer is a warning, and nothing set (WEB-219)."""
    b = started(bridge, tmp_path, [])
    b.say(type="interrupt")
    b.say(type="model", id=FLASH)
    b.say(type="effort", level="max")
    b.until(lambda e: e == {"type": "effort", "level": "max"})
    assert b.events[-2]["type"] == "ready" and b.events[-2]["effort"] == "max"
    assert {"type": "model", "id": FLASH} in b.events
    b.say(type="model", id='["deepseek-official","deepseek-v3"]')
    assert b.until(lambda e: e["type"] == "notice")["text"] == \
        "The model deepseek-v3 is no longer offered: this session runs on deepseek-v4-flash."
    assert b.until(lambda e: e["type"] == "model") == {"type": "model", "id": FLASH}
    b.say(type="effort", level="ultra")
    assert b.until(lambda e: e["type"] == "notice")["text"] == "DeepSeek Harness offers no reasoning effort ultra."
    b.close()
    calls = b.calls()
    assert {"cancel": {"sessionId": "session-1"}} in calls
    sets = [c["set"]["value"] for c in calls if "set" in c]
    assert sets[-2:] == [FLASH, "max"]  # the model first, as said


@needs_node
@pytest.mark.parametrize("resumable", [True, False])
def test_deepseek_resumes_the_runs_conversation_or_starts_one(tmp_path, bridge, resumable):
    (tmp_path / ".dsh").mkdir()
    (tmp_path / ".dsh/sandbox-session").write_text("session-0\n")
    b = started(bridge, tmp_path, [], RESUME="1", **({"FAKE_RESUMABLE": "1"} if resumable else {}))
    b.close()
    calls = [next(iter(c)) for c in b.calls()]
    assert calls[1] == "resumeSession" and b.calls()[1]["resumeSession"]["sessionId"] == "session-0"
    assert ("newSession" in calls) is not resumable
    assert (tmp_path / ".dsh/sandbox-session").read_text().strip() == ("session-0" if resumable else "session-1")


@needs_node
def test_deepseek_gets_the_plugins_mcp_servers_by_absolute_path(tmp_path, bridge):
    servers = {"dev": {"command": "sh", "args": ["-c", "x"], "env": {"A": 1}}, "abs": {"command": "/opt/x"}}
    b = started(bridge, tmp_path, [], AGENT_MCP_SERVERS=json.dumps(servers))
    b.close()
    assert b.calls()[1]["newSession"]["mcpServers"] == [
        {"name": "dev", "command": shutil.which("sh"), "args": ["-c", "x"], "env": [{"name": "A", "value": "1"}]},
        {"name": "abs", "command": "/opt/x", "args": [], "env": []}]


@needs_node
def test_deepseek_ending_is_told(tmp_path, bridge):
    b = bridge("deepseek", tmp_path, [], DSH_CLI_PATH=shutil.which("false"))
    assert b.until(lambda e: e["type"] == "notice" and e["level"] == "error")["text"] == "DeepSeek Harness stopped (exit 1)."
    assert b.proc.wait(10) == 1



@needs_node
def test_deepseek_tells_the_page_when_its_sdk_cannot_connect(tmp_path, bridge):
    """An SDK without the connection this bridge drives (the ACP SDK's 2.x dropped it): the page is
    told, and the bridge ends with a failure, not a stack trace."""
    pkg = tmp_path / "sdk/node_modules/@agentclientprotocol/sdk"
    pkg.mkdir(parents=True)
    (pkg / "package.json").write_text(json.dumps({"name": "@agentclientprotocol/sdk", "type": "module", "exports": "./index.mjs"}))
    (pkg / "index.mjs").write_text("export const PROTOCOL_VERSION = 1;\n")
    b = bridge("deepseek", tmp_path, [], AGENT_SDK_DIR=str(tmp_path / "sdk"))
    notice = b.until(lambda e: e["type"] == "notice")
    assert notice["level"] == "error" and notice["text"].startswith("DeepSeek Harness did not start:")
    assert b.proc.wait(10) == 1


@needs_node
def test_deepseek_takes_the_model_a_resumed_run_started_on_by_its_roles_name_for_it(tmp_path, bridge):
    """SET-75, WEB-219: a role names a model as dsh lists its name (deepseek-v4-flash), not its id."""
    b = started(bridge, tmp_path, [])
    b.say(type="model", id="deepseek-v4-flash")
    assert b.until(lambda e: e["type"] == "model") == {"type": "model", "id": FLASH}
    b.close()
    assert {"set": {"sessionId": "session-1", "configId": "model", "value": FLASH}} in b.calls()
