"""plugins/orchestrator: its host stage (the run's delegation server, with the role's limits for the
group), its agent stage (the MCP server registered with the agent, and the briefing) and the MCP
server itself (bin/orchestrator-mcp)."""
import glob
import importlib.machinery
import importlib.util
import json
import os
import signal
import sys

import pytest
from support.harness import REPO


@pytest.fixture
def served(sb, short_tmp):
    """A stand-in for what serves the delegation contract: logs its argv, binds its socket."""
    script = sb.tmp / "serve.py"
    script.write_text(f"""import json, socket, sys, time
argv = sys.argv[1:]
open({str(sb.tmp / 'argv')!r}, 'w').write(json.dumps(argv))
s = socket.socket(socket.AF_UNIX); s.bind(argv[argv.index('--socket') + 1]); s.listen()
time.sleep(60)
""")
    sb.env.update(TMPDIR=str(short_tmp), SANDBOX_DELEGATION_SERVER=json.dumps([sys.executable, str(script)]), SANDBOX_GROUP="test")
    yield sb
    for pid_file in glob.glob(f"{short_tmp}/delegation-*/*/server.pid"):
        try:
            os.kill(int(open(pid_file).read()), signal.SIGKILL)
        except (OSError, ValueError):
            pass


def argv(sb):
    return json.loads((sb.tmp / "argv").read_text())


def test_it_is_switched_on_by_a_role_for_a_group_and_starts_the_runs_server_with_its_limits(served):
    served.config({"plugins": {"orchestrator": {"enabled": True, "maxSessions": 2, "roles": ["coder", "reviewer"]}}})
    roles = json.loads((served.tmp / "roles.json").read_text())
    assert roles["test"]["groupSettings"]["test"]["plugins"]["orchestrator"]["enabled"] is True  # the role's, for the group
    run = served.plugin("orchestrator").ok()
    assert [m.split(":")[1:] for m in run.mounts] == [["/run/delegation", "ro"]]
    given = argv(served)
    assert given[given.index("--group") + 1] == "test" and given[-4:] == ["--max-sessions", "2", "--roles", "coder,reviewer"]
    assert "up to 2 sessions at once in the project group test, as coder,reviewer" in run.out


def test_by_default_three_sessions_as_any_role_but_its_own(served):
    served.config({"plugins": {"orchestrator": {"enabled": True}}})
    served.plugin("orchestrator").ok()
    assert argv(served)[-4:] == ["--max-sessions", "3", "--roles", ""]


@pytest.mark.parametrize("setting, message", [({"maxSessions": 0}, "maxSessions is a number from 1 on"),
                                              ({"roles": "coder"}, "roles is a list of role names")])
def test_limits_that_are_none_are_refused(served, setting, message):
    served.config({"plugins": {"orchestrator": {"enabled": True, **setting}}})
    served.plugin("orchestrator").dies(message)


def test_the_agent_gets_the_mcp_server_and_the_briefing_when_the_socket_is_there(sb, short_tmp):
    import socket
    s = socket.socket(socket.AF_UNIX)
    s.bind(str(short_tmp / "sessions.sock"))
    run = sb.sh('ENABLED_PLUGINS=orchestrator plugin_run_stage agent-init; printf %s "$AGENT_MCP_SERVERS"',
                DELEGATION_DIR=str(short_tmp)).ok()
    servers = json.loads(run.out.splitlines()[-1])
    assert servers == {"orchestrator": {"command": "python3", "args": [str(REPO / "plugins/orchestrator/bin/orchestrator-mcp")]}}
    assert "## You are an orchestrator" in run.prompt and "list_sessions" in run.prompt
    s.close()


def test_without_the_socket_the_agent_gets_nothing_of_it(sb, tmp_path):
    run = sb.sh('ENABLED_PLUGINS=orchestrator plugin_run_stage agent-init; printf "[%s]" "${AGENT_MCP_SERVERS:-}"',
                DELEGATION_DIR=str(tmp_path)).ok()
    assert run.out.endswith("[]") and run.prompt == "" and "no delegation socket" in run.err


# --- the MCP server -------------------------------------------------------------------------------

@pytest.fixture
def mcp(monkeypatch, tmp_path):
    monkeypatch.setenv("DELEGATION_DIR", str(tmp_path))
    monkeypatch.setenv("SANDBOX_LIB", str(REPO / "src"))
    loader = importlib.machinery.SourceFileLoader("orchestrator_mcp", str(REPO / "plugins/orchestrator/bin/orchestrator-mcp"))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    return module


def test_it_says_its_tools_with_their_parameters(mcp):
    init = mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert init["result"]["protocolVersion"] == mcp.PROTOCOL and init["result"]["capabilities"] == {"tools": {}}
    tools = {t["name"]: t for t in mcp.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]}
    assert tools["start_session"]["inputSchema"]["required"] == ["project", "role", "task"]
    assert set(tools["read_session"]["inputSchema"]["properties"]) == {"id", "after"}
    assert mcp.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert mcp.handle({"jsonrpc": "2.0", "id": 3, "method": "ping"})["result"] == {}
    assert mcp.handle({"jsonrpc": "2.0", "id": 4, "method": "resources/list"})["error"]["code"] == -32601


def test_a_tool_is_a_request_of_the_contract_and_a_refusal_an_error_result(mcp, monkeypatch):
    asked = []
    monkeypatch.setattr(mcp.delegation, "ask", lambda op, **args: asked.append((op, args)) or {"id": "s1"})
    result = mcp.call("send_message", {"id": "s1", "text": "hi", "extra": "dropped"})
    assert asked == [("send", {"id": "s1", "text": "hi"})] and json.loads(result["content"][0]["text"]) == {"id": "s1"}
    assert "isError" not in result

    def refuse(op, **args):
        raise mcp.delegation.Refused("not yours", "not-found")
    monkeypatch.setattr(mcp.delegation, "ask", refuse)
    assert mcp.call("stop_session", {"id": "x"}) == {"content": [{"type": "text", "text": "Refused (not-found): not yours"}], "isError": True}
    assert mcp.call("rm_rf", {})["isError"] is True


def test_without_its_server_a_tool_says_so(mcp):
    result = mcp.call("group", {})
    assert result["isError"] and "does not answer" in result["content"][0]["text"]
