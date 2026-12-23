"""plugins/orchestrator: its host stage (the run's socket, which it asks the delegation service for,
with the role's limits for the group), its agent stage (the MCP server registered with the agent, and the briefing) and the MCP
server itself (bin/orchestrator-mcp)."""
import importlib.machinery
import importlib.util
import json

import pytest
from support.harness import REPO


@pytest.fixture
def served(sb, short_tmp, monkeypatch):
    """A stand-in for the delegation service (its client's Delegation): it keeps each delegation_serve's
    arguments and the caller's identity (served.opened) and answers with a directory of the run's."""
    from interfaces.service.host import delegation as client
    sb.opened = []

    class Delegation:
        def __init__(self, token=None, env=None, wait=None):
            self.token = token

        def delegation_serve(self, **args):
            if not args.get("close"):
                sb.opened.append({"caller": self.token, **{k: v for k, v in args.items() if v is not None}})
            (short_tmp / "run-abc123").mkdir(exist_ok=True)
            return {} if args.get("close") else {"dir": str(short_tmp / "run-abc123")}
    monkeypatch.setattr(client, "Delegation", Delegation)
    monkeypatch.setattr(client, "sign", lambda identity, env=None: identity)
    sb.env.update(SANDBOX_GROUP="test", SANDBOX_ROLE="test", ORCHESTRATES="1",  # the role orchestrates the group (ORC-222)
                  SANDBOX_SETTINGS_DIR=str(sb.tmp))  # where sb.config writes roles.json (SET-31)
    yield sb


def test_it_is_switched_on_by_a_role_for_a_group_and_opens_the_runs_socket_with_its_limits(served):
    served.config({"plugins": {"orchestrator": {"enabled": True, "maxSessions": 2, "roles": ["coder", "reviewer"]}}})
    roles = json.loads((served.tmp / "roles.json").read_text())
    assert roles["test"]["groupSettings"]["test"]["plugins"]["orchestrator"]["enabled"] is True  # the role's, for the group
    run = served.plugin("orchestrator", group="test").ok()
    assert [m.split(":")[1:] for m in run.mounts] == [["/run/delegation", "ro"]]
    [opened] = served.opened
    assert opened["caller"].startswith("plugin:orchestrator@")  # ORC-216: as the plugin of the run
    assert (opened["max_sessions"], opened["roles"]) == (2, ["coder", "reviewer"])
    assert "up to 2 sessions at once in the project group test, as coder,reviewer" in run.out


def test_by_default_three_sessions_as_any_role_but_its_own(served):
    served.config({"plugins": {"orchestrator": {"enabled": True}}})
    served.plugin("orchestrator", group="test").ok()
    assert (served.opened[0]["max_sessions"], served.opened[0]["roles"]) == (3, [])


@pytest.mark.parametrize("setting, message", [({"maxSessions": 0}, "maxSessions is a number from 1 on"),
                                              ({"roles": "coder"}, "roles is a list of role names")])
def test_limits_that_are_none_are_refused(served, setting, message):
    served.config({"plugins": {"orchestrator": {"enabled": True, **setting}}})
    served.plugin("orchestrator", group="test").dies(message)


@pytest.mark.parametrize("orchestrates", [None, "", "0"], ids=["unset", "empty", "zero"])
def test_a_run_whose_role_does_not_orchestrate_its_group_asks_and_refuses_nothing(served, orchestrates):
    """ORC-223: no ORCHESTRATES=1: no socket asked for, nothing mounted, its limits not even read."""
    served.env.pop("ORCHESTRATES")
    if orchestrates is not None:
        served.env["ORCHESTRATES"] = orchestrates
    served.config({"plugins": {"orchestrator": {"enabled": True, "maxSessions": 0}}})
    run = served.plugin("orchestrator", group="test").ok()
    assert run.mounts == [] and served.opened == []


def test_without_the_service_the_run_is_refused_saying_how_to_start_it(sb, monkeypatch):
    """ORC-63: the delegation service's user unit, which ./install.sh registers."""
    from interfaces.service.host import delegation as client
    from support.harness import host_environment
    host_environment(sb.home, {"PATH": "/bin"})  # the service key, which install.sh writes
    monkeypatch.setattr(client.Client, "_dial", lambda self: (_ for _ in ()).throw(client.Unreachable("failed", "no")))
    sb.env.update(SANDBOX_GROUP="test", SANDBOX_ROLE="test", ORCHESTRATES="1")
    sb.config({"plugins": {"orchestrator": {"enabled": True}}})
    run = sb.plugin("orchestrator", group="test").dies("the delegation service does not answer")
    run.dies("start its systemd user unit claude-sandbox-delegation.service, which ./install.sh registers")


def test_the_agent_gets_the_mcp_server_and_the_briefing_when_the_socket_is_there(sb, short_tmp):
    import socket
    s = socket.socket(socket.AF_UNIX)
    s.bind(str(short_tmp / "sessions.sock"))
    run = sb.sh('ENABLED_PLUGINS=orchestrator plugin_run_stage agent-init; printf %s "$AGENT_MCP_SERVERS"',
                DELEGATION_DIR=str(short_tmp), ORCHESTRATES="1").ok()
    servers = json.loads(run.out.splitlines()[-1])
    # ORC-102: the agent waits longer for a tool call than wait_sessions may take (600 s)
    assert servers == {"orchestrator": {"command": "python3", "args": [str(REPO / "plugins/orchestrator/bin/orchestrator-mcp")],
                                        "timeout": 900_000}}
    assert "## You are an orchestrator" in run.prompt and "list_sessions" in run.prompt
    assert "`wait_sessions`" in run.prompt and "`delete_session`" in run.prompt
    # ORC-114: one wait per message, on several sessions at once
    briefed = " ".join(run.prompt.split())
    assert "at most one `wait_sessions` call per message, never several in parallel" in briefed
    assert "name them all in one call's `ids` (or leave `ids` out for every session)" in briefed
    # ORC-215, ORC-285: a message of its own triggers ends the wait with []
    assert "A message of your own triggers ends an open wait at once with an empty list ([])" in briefed
    # ORC-226: an open question is answered with answer_question, not send_message
    assert "with an open question (status `question`) with `answer_question`, not with `send_message`" in briefed
    s.close()


def test_an_agent_that_gives_a_tool_call_less_time_has_the_server_wait_within_it(sb, short_tmp):
    """ORC-102: the agent's agent_mcp_tool_limit (deepseek's 60 s, which no server config raises) goes to the server."""
    import socket
    s = socket.socket(socket.AF_UNIX)
    s.bind(str(short_tmp / "sessions.sock"))
    run = sb.sh('agent_mcp_tool_limit 60; ENABLED_PLUGINS=orchestrator plugin_run_stage agent-init; printf %s "$AGENT_MCP_SERVERS"',
                DELEGATION_DIR=str(short_tmp), ORCHESTRATES="1").ok()
    assert json.loads(run.out.splitlines()[-1])["orchestrator"]["args"][1:] == ["--agent-limit", "60"]
    s.close()


def test_without_the_socket_the_agent_gets_nothing_of_it(sb, tmp_path):
    run = sb.sh('ENABLED_PLUGINS=orchestrator plugin_run_stage agent-init; printf "[%s]" "${AGENT_MCP_SERVERS:-}"',
                DELEGATION_DIR=str(tmp_path), ORCHESTRATES="1").ok()
    assert run.out.endswith("[]") and run.prompt == "" and "no delegation socket" in run.err


def test_a_run_not_orchestrating_its_group_gets_no_tools_and_no_briefing_even_with_the_socket(sb, short_tmp):
    """ORC-223: the socket there, but no ORCHESTRATES=1: no MCP server, no briefing, no word."""
    import socket
    s = socket.socket(socket.AF_UNIX)
    s.bind(str(short_tmp / "sessions.sock"))
    sb.env.pop("ORCHESTRATES", None)
    run = sb.sh('ENABLED_PLUGINS=orchestrator plugin_run_stage agent-init; printf "[%s]" "${AGENT_MCP_SERVERS:-}"',
                DELEGATION_DIR=str(short_tmp)).ok()
    s.close()
    assert run.out.endswith("[]") and run.prompt == "" and "orchestrator" not in run.err


# --- the MCP server -------------------------------------------------------------------------------

@pytest.fixture
def mcp(monkeypatch, tmp_path):
    monkeypatch.setenv("DELEGATION_DIR", str(tmp_path))
    monkeypatch.setenv("SANDBOX_LIB", str(REPO / "src"))
    loader = importlib.machinery.SourceFileLoader("orchestrator_mcp", str(REPO / "plugins/orchestrator/bin/orchestrator-mcp"))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    return module


def ask(mcp, method, **params):
    from services.agent.container.mcp_tools import answer
    return answer("orchestrator", mcp.tools(), {"jsonrpc": "2.0", "id": 1, "method": method, "params": params})


def test_it_says_its_tools_with_their_parameters(mcp):
    tools = {t["name"]: t for t in ask(mcp, "tools/list")["result"]["tools"]}
    assert list(tools) == ["group", "start_session", "list_sessions", "read_session", "send_message", "answer_question",
                           "interrupt_session", "stop_session", "resume_session", "delete_session", "wait_sessions",
                           "create_branch", "merge_pull_request"]
    assert tools["start_session"]["inputSchema"]["required"] == ["project", "role", "task"]
    # ORC-55, ORC-176, ORC-177: start_session's base and target
    assert {"branch", "base", "target"} <= set(tools["start_session"]["inputSchema"]["properties"])
    # ORC-55, ORC-185: create_branch {project}, merge_pull_request {project, number} with its bounds
    assert tools["create_branch"]["inputSchema"]["required"] == ["project"]
    merge = tools["merge_pull_request"]["inputSchema"]
    assert merge["required"] == ["project", "number"]
    assert (merge["properties"]["number"]["minimum"], merge["properties"]["number"]["maximum"]) == (1, 2_147_483_647)
    # ORC-55, ORC-101: delete_session {id}, wait_sessions {ids?, timeout?} with the contract's bounds
    assert tools["delete_session"]["inputSchema"]["required"] == ["id"]
    wait = tools["wait_sessions"]["inputSchema"]
    assert wait["required"] == [] and set(wait["properties"]) == {"ids", "timeout"}
    assert (wait["properties"]["timeout"]["minimum"], wait["properties"]["timeout"]["maximum"]) == (0, 600)
    # ORC-115: one wait per message, on several sessions at once
    said = tools["wait_sessions"]["description"]
    assert "at most one wait_sessions call per message, never several in parallel" in said
    assert "wait on several sessions in one call (their `ids`, or none for every session)" in said
    assert "A message of your own triggers ends an open wait at once with an empty list ([])" in said  # ORC-285
    # ORC-226: send_message is not for a session with an open question
    assert "answer it with answer_question, not send_message" in tools["send_message"]["description"]
    # ORC-84: the effort it may pick for a session, the delegation contract's levels
    assert tools["start_session"]["inputSchema"]["properties"]["effort"]["enum"] == ["low", "medium", "high", "xhigh", "max"]
    assert set(tools["read_session"]["inputSchema"]["properties"]) == {"id", "after"}


def test_a_tool_is_a_request_of_the_contract_and_a_refusal_an_error_result(mcp, monkeypatch):
    asked = []
    monkeypatch.setattr(mcp.delegation, "ask", lambda op, over=None, **args: asked.append((op, args)) or {"id": "s1"})
    result = ask(mcp, "tools/call", name="send_message", arguments={"id": "s1", "text": "hi", "extra": "dropped"})["result"]
    assert asked == [("send_message", {"id": "s1", "text": "hi"})] and json.loads(result["content"][0]["text"]) == {"id": "s1"}
    assert result["isError"] is False

    def refuse(op, over=None, **args):
        raise mcp.delegation.Refused("not yours", "not_found")
    monkeypatch.setattr(mcp.delegation, "ask", refuse)
    assert ask(mcp, "tools/call", name="stop_session", arguments={"id": "x"})["result"] == {
        "content": [{"type": "text", "text": "Refused (not_found): not yours"}], "isError": True}


def test_create_branch_and_merge_pull_request_are_requests_of_the_contract(mcp, monkeypatch):
    """ORC-55, ORC-216: each tool the delegation service's op of its name."""
    asked = []
    monkeypatch.setattr(mcp.delegation, "ask", lambda op, over=None, **args: asked.append((op, args)) or {})
    ask(mcp, "tools/call", name="create_branch", arguments={"project": "app", "base": "main"})
    ask(mcp, "tools/call", name="merge_pull_request", arguments={"project": "app", "number": 5, "base": "main"})
    ask(mcp, "tools/call", name="start_session", arguments={"project": "app", "role": "coder", "task": "t", "base": "b",
                                                            "target": "t"})
    assert asked == [("create_branch", {"project": "app"}), ("merge_pull_request", {"project": "app", "number": 5}),
                     ("start_session", {"project": "app", "role": "coder", "task": "t", "base": "b", "target": "t"})]


def test_a_wait_and_a_delete_are_requests_of_the_contract(mcp, monkeypatch):
    """ORC-96, ORC-94: what is left out of a wait is not sent, for the service's defaults."""
    asked = []
    monkeypatch.setattr(mcp.delegation, "ask", lambda op, over=None, **args: asked.append((op, args)) or [])
    ask(mcp, "tools/call", name="wait_sessions", arguments={})
    ask(mcp, "tools/call", name="wait_sessions", arguments={"ids": ["s1"], "timeout": 30})
    ask(mcp, "tools/call", name="delete_session", arguments={"id": "s1"})
    assert asked == [("wait_sessions", {}), ("wait_sessions", {"ids": ["s1"], "timeout": 30}), ("delete_session", {"id": "s1"})]


def test_for_an_agent_that_gives_a_tool_call_60_s_a_wait_is_answered_within_them(mcp, monkeypatch):
    """ORC-102: every wait it asks for is at most 45 s (the agent's 60, less the time an answer may
    take beyond its timeout), and says so; the contract's 600 s for an agent that waits as long as told."""
    asked = []
    monkeypatch.setattr(mcp.delegation, "ask", lambda op, over=None, **args: asked.append(args) or [])
    capped = mcp.tools(agent_limit=60)
    wait = next(t for t in capped if t.name == "wait_sessions")
    assert wait.properties["timeout"]["maximum"] == 45 and "45 s at most" in wait.description
    for given in ({}, {"timeout": 600}, {"timeout": 46}, {"timeout": 30}, {"timeout": 0}, {"timeout": "x"}):
        wait.handler(given)
    assert [a["timeout"] for a in asked] == [45, 45, 45, 30, 0, 45]
    assert mcp.most(None) == 600 and mcp.most(10) == 0 and mcp.most(10_000) == 600
    plain = next(t for t in mcp.tools() if t.name == "wait_sessions")
    assert plain.properties["timeout"]["maximum"] == 600
    asked.clear()
    plain.handler({})
    assert asked == [{}]  # the service's own default, 600 s (ORC-100)


@pytest.mark.parametrize("argv, limit", [([], None), (["--agent-limit", "60"], 60)])
def test_the_agents_limit_is_its_argument(mcp, argv, limit):
    assert mcp.parse(argv) == limit
    with pytest.raises(SystemExit):
        mcp.parse(["--agent-limit", "soon"])


def test_without_its_server_a_tool_says_so(mcp):
    result = ask(mcp, "tools/call", name="group", arguments={})["result"]
    assert result["isError"] and "does not answer" in result["content"][0]["text"]


@pytest.mark.parametrize("setting, most, roles", [({"maxSessions": "2"}, 2, []), ({"maxSessions": ""}, 3, []),
                                                  ({"roles": ["coder", 7, None, "reviewer"]}, 3, ["coder", "reviewer"])])
def test_limits_are_read_as_the_settings_give_them(served, setting, most, roles):
    """A number or its digits; an empty one is the default; a role that is not a name is left out."""
    served.config({"plugins": {"orchestrator": {"enabled": True, **setting}}})
    served.plugin("orchestrator", group="test").ok()
    assert (served.opened[0]["max_sessions"], served.opened[0]["roles"]) == (most, roles)


@pytest.mark.parametrize("most", [True, -1, 2.5, "two"])
def test_a_max_that_is_no_whole_number_from_1_is_refused(served, most):
    served.config({"plugins": {"orchestrator": {"enabled": True, "maxSessions": most}}})
    served.plugin("orchestrator", group="test").dies("Plugin 'orchestrator': maxSessions is a number from 1 on")
    assert served.opened == []
