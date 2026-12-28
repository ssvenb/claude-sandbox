"""agents/claude/host/routes.py: the claude agent's routes through the credential proxy, and the
connectors of its run, from the "mcp" setting."""
import io
import json
import time
import types
import uuid

import pytest
from support.harness import REPO, load

routes = load("agents/claude/host/routes.py")
PROVIDER = str(REPO / "agents/claude/host/credentials.py")


LOGIN = json.dumps({"claudeAiOauth": {"accessToken": "a1", "refreshToken": "r1", "expiresAt": int((time.time() + 3600) * 1000)}})


@pytest.fixture
def host(monkeypatch, kept_login):
    """The routes that are planned with a login kept: `.plan(mcp, token, provided, listed)`; `.seen` the tokens the connectors were listed with, `.kept` the login."""
    from interfaces.service.host import provider

    def plan(mcp=None, token=None, provided=False, listed=()):
        monkeypatch.setattr(routes, "list_connectors", lambda tok: (seen.append(tok), list(listed))[1])
        return routes.plan(types.SimpleNamespace(port=47920, token=token, provided=provided, mcp=json.dumps(mcp) if mcp is not None else ""), core=provider)
    seen, kept_login.text = [], LOGIN
    monkeypatch.setattr(routes, "load_core", lambda token_fd=None: provider)
    return types.SimpleNamespace(plan=plan, seen=seen, kept=kept_login)


def test_anthropics_route_runs_with_the_token_else_the_login_and_no_mcp_by_default(host):
    out = host.plan()
    assert out["mcpServers"] == {}
    [anthropic] = out["routes"]
    assert anthropic == {
        "name": "anthropic", "port": 47920, "upstream": "https://api.anthropic.com", "containers": "sandbox",
        "allowPaths": ["/v1/messages", "/v1/models"], "allowMethods": ["GET", "POST"],
        "auth": {"provider": PROVIDER, "options": {"source": "login"}},
        "rewriteUrls": False, "stream": True, "brief": False,
        "containerEnv": {"ANTHROPIC_BASE_URL": "http://127.0.0.1:47920"}, "credentialEnv": ["CLAUDE_CODE_OAUTH_TOKEN"]}
    assert host.plan(token="max")["routes"][0]["auth"]["options"] == {"source": "token", "credential": "max"}
    assert host.plan(provided=True) == host.plan() == host.plan({"connectors": []}), "AGT-06: the login wins over a plugin's credentials"
    # No login: a plugin's credentials, with no route of Anthropic's; without those, refused (SET-04).
    host.kept.text = None
    assert host.plan(provided=True) == {"routes": [], "mcpServers": {}}
    with pytest.raises(routes.Refused, match="sign in to Claude on the dashboard, or pick a claude-token"):
        host.plan()


@pytest.mark.parametrize("content", ["{}", "garbage", json.dumps({"claudeAiOauth": {"accessToken": "a"}})])
def test_AGT_85_a_login_without_its_tokens_stops_the_start_whatever_a_plugin_brings(host, content):
    host.kept.text = content
    with pytest.raises(routes.Refused, match="there is no Claude login .* sign in to Claude on the dashboard"):
        host.plan(provided=True)
    assert host.plan(token="max")["routes"][0]["auth"]["options"]["source"] == "token"


CONNECTORS = [{"id": "mcpsrv_01Drive", "display_name": "Google Drive"},
              {"id": "mcpsrv_02Notion", "display_name": "Notion"}]


def test_the_connectors_allowed_alone_through_claude_ais_mcp_proxy(host):
    out = host.plan({"connectors": ["Google Drive", "mcpsrv_02Notion"]}, listed=CONNECTORS)
    assert host.seen == ["a1"]  # listed with the login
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
    ({"tools": []}, (), "holds only connectors"),
    ({"servers": ["linear"]}, (), "holds only connectors"),
    ({"connectors": "Notion"}, (), "mcp.connectors must be a list of names"),
    ([], (), "holds only connectors"),
    ({"connectors": ["mcpsrv_02Notion", "mcpsrv_03"]}, [*CONNECTORS, {"id": "mcpsrv_03", "display_name": "Notion"}], "would both be called claude_ai_Notion"),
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


def test_a_connector_named_twice_is_one(host):
    out = host.plan({"connectors": ["Notion", "mcpsrv_02Notion"]}, listed=CONNECTORS)
    assert list(out["mcpServers"]) == ["claude_ai_Notion"] and out["routes"][1]["allowPaths"] == ["/v1/mcp/mcpsrv_02Notion"]


def test_connectors_need_the_login(host):
    host.kept.text = None
    with pytest.raises(routes.Refused, match="connectors need your Claude login, which a claude-token does not replace"):
        host.plan({"connectors": ["Notion"]}, token="max", listed=CONNECTORS)


def test_connectors_that_cannot_be_listed_say_why(host, monkeypatch):
    def down(token):
        raise OSError("network is down")
    with pytest.raises(routes.Refused, match="could not list your claude.ai connectors: network is down"):
        monkeypatch.setattr(routes, "list_connectors", down)
        routes.plan(types.SimpleNamespace(port=1, token=None, provided=False, mcp=json.dumps({"connectors": ["Notion"]})))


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
    assert routes.main(["--port", "47920"]) == 0
    assert json.loads(capsys.readouterr().out)["routes"][0]["name"] == "anthropic"
    assert routes.main(["--port", "47920", "--mcp", "{"]) == 1
    assert "❌ claude: the claude agent's mcp setting must be JSON" in capsys.readouterr().err


def test_suggestions_are_your_connectors(host, monkeypatch):
    monkeypatch.setattr(routes, "list_connectors", lambda tok: (host.seen.append(tok), CONNECTORS + [{"id": "x"}])[1])
    got = routes.suggest()
    assert got == {"connectors": sorted([c.get("display_name") or c["id"] for c in CONNECTORS] + ["x"])}
    assert host.seen == ["a1"]


def test_suggestions_say_why_they_cannot_list_connectors(host, monkeypatch):
    def down(token):
        raise OSError("network is down")
    monkeypatch.setattr(routes, "list_connectors", down)
    assert routes.suggest() == {"connectors": "could not list your claude.ai connectors: network is down"}
    host.kept.text = None
    assert "no Claude login" in routes.suggest()["connectors"]


def test_the_command_line_prints_the_suggestions(host, monkeypatch, capsys):
    monkeypatch.setattr(routes, "list_connectors", lambda tok: CONNECTORS[:1])
    assert routes.main(["--suggest"]) == 0
    assert json.loads(capsys.readouterr().out) == {"connectors": ["Google Drive"]}
