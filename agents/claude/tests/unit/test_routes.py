"""agents/claude/host/routes.py: the claude agent's routes through the credential proxy, and the MCP
servers of its run, from the "mcp" setting."""
import io
import json
import time
import types
import uuid

import pytest
from support.harness import REPO, load

routes = load("agents/claude/host/routes.py")
PROVIDER = str(REPO / "agents/claude/host/credentials.py")


@pytest.fixture
def host(tmp_path, monkeypatch):
    """A Claude config directory with a login, and ~/.claude.json with MCP servers."""
    claude_dir, home = tmp_path / ".claude", tmp_path
    claude_dir.mkdir()
    (claude_dir / ".credentials.json").write_text(json.dumps({"claudeAiOauth": {
        "accessToken": "a1", "refreshToken": "r1", "expiresAt": int((time.time() + 3600) * 1000)}}))
    (home / ".claude.json").write_text(json.dumps({"mcpServers": {
        "linear": {"type": "http", "url": "https://mcp.linear.app/mcp?team=1", "headers": {"X": "secret"}},
        "events": {"type": "sse", "url": "https://events.example.com/sse"},
        "local": {"command": "npx", "args": ["tool"], "env": {"K": "v"}, "extra": "dropped"},
        "weird": {"type": "ws", "url": "wss://x"}}}))

    def plan(mcp=None, token=None, login=True, listed=()):
        args = types.SimpleNamespace(first_port=47920, dir=str(claude_dir), home=str(home), token=token,
                                     login=login and not token, mcp=json.dumps(mcp) if mcp is not None else "")
        monkeypatch.setattr(routes, "list_connectors", lambda tok: (seen.append(tok), list(listed))[1])
        return routes.plan(args, core=load("src/services/credproxy/host/proxy.py"))
    seen = []
    return types.SimpleNamespace(plan=plan, dir=claude_dir, home=home, seen=seen)


def test_anthropics_route_runs_with_your_login_else_the_token_and_no_mcp_by_default(host):
    out = host.plan()
    assert out["mcpServers"] == {}
    [anthropic] = out["routes"]
    assert anthropic == {
        "name": "anthropic", "port": 47920, "upstream": "https://api.anthropic.com", "containers": "sandbox",
        "allowPaths": ["/v1/messages", "/v1/models"], "allowMethods": ["GET", "POST"],
        "auth": {"provider": PROVIDER, "options": {"source": "login", "credentials": str(host.dir / ".credentials.json")}},
        "rewriteUrls": False, "stream": True, "brief": False,
        "containerEnv": {"ANTHROPIC_BASE_URL": "http://127.0.0.1:47920"}, "credentialEnv": ["CLAUDE_CODE_OAUTH_TOKEN"]}
    assert host.plan(token="max")["routes"][0]["auth"]["options"] == {"source": "token", "credential": "max"}
    # Neither (a plugin brings Claude's credentials): no route of Anthropic's.
    assert host.plan(login=False) == {"routes": [], "mcpServers": {}}
    assert host.plan({"connectors": [], "servers": []}) == host.plan()


def test_the_servers_allowed_alone_each_through_a_route_of_its_own(host):
    out = host.plan({"servers": ["linear", "events", "local"]})
    assert out["mcpServers"] == {
        "linear": {"type": "http", "url": "http://127.0.0.1:47922/mcp?team=1"},  # no header: the proxy adds it
        "events": {"type": "sse", "url": "http://127.0.0.1:47923/sse"},
        "local": {"command": "npx", "args": ["tool"], "env": {"K": "v"}}}  # stdio: it runs in the container
    linear, events = out["routes"][1:]
    assert (linear["name"], linear["port"], linear["upstream"], linear["allowPaths"]) \
        == ("mcp-linear", 47922, "https://mcp.linear.app", ["/mcp"])
    assert linear["auth"]["options"] == {"source": "mcp", "credentials": str(host.dir / ".credentials.json"),
                                         "config": str(host.home / ".claude.json"), "server": "linear",
                                         "url": "https://mcp.linear.app/mcp?team=1"}
    assert (events["port"], events["allowPaths"]) == (47923, ["/"])  # sse: the server names its message path
    assert all(r["containers"] == "sandbox" and r["stream"] and not r["rewriteUrls"] for r in out["routes"])
    assert "secret" not in json.dumps(out)


def test_a_config_inside_the_config_directory_is_yours(host):
    (host.dir / ".claude.json").write_text(json.dumps({"mcpServers": {"inner": {"command": "x"}}}))
    assert host.plan({"servers": ["inner"]})["mcpServers"] == {"inner": {"command": "x"}}


CONNECTORS = [{"id": "mcpsrv_01Drive", "display_name": "Google Drive"},
              {"id": "mcpsrv_02Notion", "display_name": "Notion"}]


def test_the_connectors_allowed_alone_through_claude_ais_mcp_proxy(host):
    out = host.plan({"connectors": ["Google Drive", "mcpsrv_02Notion"]}, listed=CONNECTORS)
    assert host.seen == ["a1"]  # listed with your login
    session = out["mcpServers"]["claude_ai_Notion"]["headers"]["X-Mcp-Client-Session-Id"]
    session_headers = {"X-Mcp-Client-Session-Id": session, "X-Claude-Code-Session-Id": session}
    assert out["mcpServers"] == {
        "claude_ai_Google_Drive": {"type": "http", "url": "http://127.0.0.1:47921/v1/mcp/mcpsrv_01Drive",
                                   "headers": session_headers},
        "claude_ai_Notion": {"type": "http", "url": "http://127.0.0.1:47921/v1/mcp/mcpsrv_02Notion",
                             "headers": session_headers}}
    connectors = out["routes"][1]
    assert (connectors["name"], connectors["upstream"], connectors["allowPaths"]) == (
        "claude-connectors", "https://mcp-proxy.anthropic.com", ["/v1/mcp/mcpsrv_01Drive", "/v1/mcp/mcpsrv_02Notion"])
    assert connectors["auth"]["options"]["source"] == "login"
    # With a claude-token for the model, connectors still go with your login.
    assert host.plan({"connectors": ["Notion"]}, token="max", listed=CONNECTORS)["routes"][1]["auth"]["options"]["source"] == "login"


@pytest.mark.parametrize("mcp, listed, message", [
    ({"connectors": ["Slack"]}, CONNECTORS, "no claude.ai connector 'Slack' (yours: Google Drive, Notion)"),
    ({"connectors": ["Bad"]}, [{"id": "../x", "display_name": "Bad"}], "has no usable id"),
    ({"servers": ["nope"]}, (), "no MCP server 'nope' in"),
    ({"servers": ["weird"]}, (), "is neither stdio nor an http or sse server"),
    ({"tools": []}, (), "holds only connectors and servers"),
    ({"servers": "linear"}, (), "mcp.servers must be a list of names"),
    ([], (), "holds only connectors and servers"),
])
def test_what_the_setting_cannot_have_is_refused(host, mcp, listed, message):
    with pytest.raises(routes.Refused, match=message.replace("(", r"\(").replace(")", r"\)")):
        host.plan(mcp, listed=listed)


def test_connectors_carry_the_session_headers_claude_codes_own_connectors_send(host):
    """claude.ai's MCP proxy answers 400 (CLIENT_HTTP_NOT_IMPLEMENTED in Claude Code) to a connector's
    requests without the session id Claude Code sends its own connectors (issue #190): each start
    gets one, a UUID, on every connector."""
    first = host.plan({"connectors": ["Notion", "Google Drive"]}, listed=CONNECTORS)["mcpServers"]
    again = host.plan({"connectors": ["Notion"]}, listed=CONNECTORS)["mcpServers"]
    sessions = {h for s in first.values() for h in s["headers"].values()}
    assert len(sessions) == 1
    [session] = sessions
    assert str(uuid.UUID(session)) == session
    assert again["claude_ai_Notion"]["headers"]["X-Mcp-Client-Session-Id"] != session


def test_connectors_need_your_login(host):
    (host.dir / ".credentials.json").unlink()
    with pytest.raises(routes.Refused, match="connectors need your Claude login"):
        host.plan({"connectors": ["Notion"]}, token="max", listed=CONNECTORS)


def test_connectors_that_cannot_be_listed_say_why(host, monkeypatch):
    def down(token):
        raise OSError("network is down")
    with pytest.raises(routes.Refused, match="could not list your claude.ai connectors: network is down"):
        args = types.SimpleNamespace(first_port=1, dir=str(host.dir), home=str(host.home), token=None, login=True,
                                     mcp=json.dumps({"connectors": ["Notion"]}))
        monkeypatch.setattr(routes, "list_connectors", down)
        routes.plan(args, core=load("src/services/credproxy/host/proxy.py"))


def test_a_connector_and_a_server_of_one_name_are_refused(host):
    (host.home / ".claude.json").write_text(json.dumps({"mcpServers": {"claude_ai_Notion": {"command": "x"}}}))
    with pytest.raises(routes.Refused, match="both called claude_ai_Notion"):
        host.plan({"connectors": ["Notion"], "servers": ["claude_ai_Notion"]}, listed=CONNECTORS)


def test_connectors_are_listed_as_claude_code_lists_them(monkeypatch):
    pages = [{"data": [CONNECTORS[0]], "next_page": "p 2"}, {"data": [CONNECTORS[1]]}]
    seen = []

    def urlopen(req, timeout=None):
        seen.append((req.full_url, {k.lower(): v for k, v in req.header_items()}))
        return io.BytesIO(json.dumps(pages.pop(0)).encode())
    monkeypatch.setattr(routes.urllib.request, "urlopen", urlopen)
    assert routes.list_connectors("tok") == CONNECTORS
    assert [u for u, _ in seen] == ["https://api.anthropic.com/v1/mcp_servers?limit=1000",
                                    "https://api.anthropic.com/v1/mcp_servers?limit=1000&page=p%202"]
    assert seen[0][1]["authorization"] == "Bearer tok" and seen[0][1]["anthropic-beta"] == "mcp-servers-2025-12-04"
    assert seen[0][1]["user-agent"] == "claude-cli/2.1.351 (external, cli)"  # AGT-90


def test_the_command_line_prints_the_plan_or_says_what_is_wrong(host, capsys):
    assert routes.main(["--first-port", "47920", "--dir", str(host.dir), "--home", str(host.home), "--login"]) == 0
    assert json.loads(capsys.readouterr().out)["routes"][0]["name"] == "anthropic"
    assert routes.main(["--first-port", "47920", "--dir", str(host.dir), "--home", str(host.home), "--mcp", "{"]) == 1
    assert "❌ claude: the claude agent's mcp setting must be JSON" in capsys.readouterr().err


def test_suggestions_are_your_connectors_and_your_configs_servers(host, monkeypatch):
    monkeypatch.setattr(routes, "list_connectors", lambda tok: (host.seen.append(tok), CONNECTORS + [{"id": "x"}])[1])
    got = routes.suggest(host.dir, host.home, core=load("src/services/credproxy/host/proxy.py"))
    assert got == {"connectors": sorted([c.get("display_name") or c["id"] for c in CONNECTORS] + ["x"]),
                   "servers": ["events", "linear", "local", "weird"]}
    assert host.seen == ["a1"]


def test_suggestions_say_why_they_cannot_list_connectors(host, monkeypatch):
    def down(token):
        raise OSError("network is down")
    monkeypatch.setattr(routes, "list_connectors", down)
    core = load("src/services/credproxy/host/proxy.py")
    assert routes.suggest(host.dir, host.home, core)["connectors"] == "could not list your claude.ai connectors: network is down"
    (host.dir / ".credentials.json").unlink()
    (host.home / ".claude.json").write_text("{")
    got = routes.suggest(host.dir, host.home, core)
    assert got["servers"] == [] and "no Claude login" in got["connectors"]


def test_the_command_line_prints_the_suggestions(host, monkeypatch, capsys):
    monkeypatch.setattr(routes, "list_connectors", lambda tok: CONNECTORS[:1])
    monkeypatch.setenv("CLAUDE_HOME_DIR", str(host.dir))
    monkeypatch.setenv("HOME", str(host.home))
    assert routes.main(["--suggest"]) == 0
    assert json.loads(capsys.readouterr().out)["servers"] == ["events", "linear", "local", "weird"]
