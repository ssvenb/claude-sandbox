"""agents/claude/host/credentials.py: the provider the credential proxy loads for Claude's routes — a
claude-token, your login refreshed on the host, a remote MCP server's headers and OAuth token."""
import io
import json
import os
import threading
import time
import types

import pytest
from support.harness import REPO, load

creds = load("agents/claude/host/credentials.py")
core = load("src/services/credproxy/host/proxy.py")


def ms(seconds_from_now):
    return int((time.time() + seconds_from_now) * 1000)


@pytest.fixture
def posted(monkeypatch):
    """urlopen, faked: each call recorded; answers with .answers, in order (a dict: JSON)."""
    seen = types.SimpleNamespace(calls=[], answers=[])

    def urlopen(req, timeout=None):
        url = req if isinstance(req, str) else req.full_url
        seen.calls.append({"url": url, "data": None if isinstance(req, str) else req.data,
                           "headers": {} if isinstance(req, str) else {k.lower(): v for k, v in req.header_items()}})
        return io.BytesIO(json.dumps(seen.answers.pop(0)).encode())
    monkeypatch.setattr(creds.urllib.request, "urlopen", urlopen)
    return seen


@pytest.fixture(autouse=True)
def agent_service(monkeypatch):
    """The agent service, stood in for: a login file under its lock (core.login, AGS-13), written by it (put, AGS-08), its other keys kept. .writes
    what it was handed to write, `.locked` whether the lock is held now, `.held` those that had it, `.waiting` how many wait for it; `.fixed` why the file is not
    to be written; `.down` makes it refuse a write."""
    lock = threading.Lock()
    seen = types.SimpleNamespace(writes=[], held=0, waiting=0, down=False, fixed=None, locked=lock.locked, lock=lock)

    class Login:
        def __init__(self, path):
            self.path = path
            seen.waiting += 1
            lock.acquire()
            seen.waiting -= 1
            seen.held += 1
            self.fixed = seen.fixed
            self.text = open(path).read() if os.path.exists(path) else None
            self.version = self.text and f"v{hash(self.text)}"

        def put(self, key, value, entry=None):
            assert lock.locked()
            if seen.down:
                raise RuntimeError("the agent service does not answer")
            seen.writes.append((self.path, key, entry))
            data = json.loads(open(self.path).read())
            data[key] = value if entry is None else {**(data.get(key) or {}), entry: value}
            with open(self.path, "w") as f:
                json.dump(data, f)
            self.version = "written"

        def __enter__(self):
            return self

        def __exit__(self, *_):
            lock.release()
    monkeypatch.setattr(core, "login", Login, raising=False)
    monkeypatch.setattr(core, "in_job", True, raising=False)
    return seen


def test_the_proxy_loads_it_as_an_agents_provider():
    route = core._Route({"name": "a", "upstream": "https://api.anthropic.com",
                         "auth": {"provider": str(REPO / "agents/claude/host/credentials.py"),
                                  "options": {"source": "mcp", "credentials": "/c", "config": "/k",
                                              "server": "s", "url": "https://x"}}})
    assert route.injector.kind() == "provider"


@pytest.mark.parametrize("options, message", [
    ({}, "options.source is one of token, login, mcp"),
    ({"source": "token"}, "names a claude-token authentication"),
    ({"source": "login"}, "names your Claude credentials file"),
    ({"source": "mcp", "server": "s"}, "names the credentials, the config, the server and its url"),
])
def test_what_a_source_needs(options, message):
    with pytest.raises(ValueError, match=message):
        creds.provider(options, core)


# --- token -------------------------------------------------------------------------------------

def test_a_claude_token_is_read_from_your_authentications_on_every_request(tmp_path, monkeypatch):
    file = tmp_path / "auth.json"
    file.write_text(json.dumps({"max": {"type": "claude-token", "token": "oat-1"}}))
    file.chmod(0o600)
    monkeypatch.setattr(core, "AUTH_FILE", str(file))
    token = creds.provider({"source": "token", "credential": "max"}, core)
    assert token.headers() == {"Authorization": "Bearer oat-1"}
    file.write_text(json.dumps({"max": {"type": "claude-token", "token": "oat-2"}}))
    assert token.headers() == {"Authorization": "Bearer oat-2"}
    file.write_text(json.dumps({"max": {"type": "api-key", "key": "k"}}))
    with pytest.raises(ValueError, match="is a api-key; a route takes an claude-token"):
        token.headers()


# --- login -------------------------------------------------------------------------------------

def write_login(path, expires, token="a1", refresh="r1", **extra):
    path.write_text(json.dumps({"claudeAiOauth": {"accessToken": token, "refreshToken": refresh, "expiresAt": expires,
                                                  "scopes": ["user:inference", "user:mcp_servers"]}, **extra}))
    path.chmod(0o600)


def test_a_login_still_good_is_sent_as_it_is(tmp_path, posted):
    path = tmp_path / ".credentials.json"
    write_login(path, ms(3600))
    assert creds.provider({"source": "login", "credentials": str(path)}, core).headers() == {"Authorization": "Bearer a1"}
    assert posted.calls == []


def test_a_login_about_to_lapse_is_refreshed_here_and_written_back(tmp_path, posted, agent_service):
    path = tmp_path / ".credentials.json"
    write_login(path, ms(60), mcpOAuth={"srv|1": {"accessToken": "m"}})
    login = creds.provider({"source": "login", "credentials": str(path)}, core)
    posted.answers.append({"access_token": "a2", "refresh_token": "r2", "expires_in": 28800, "scope": "user:inference"})
    assert login.headers() == {"Authorization": "Bearer a2"}
    [call] = posted.calls
    assert call["url"] == creds.TOKEN_URL
    assert json.loads(call["data"]) == {"grant_type": "refresh_token", "refresh_token": "r1",
                                        "client_id": creds.CLIENT_ID, "scope": "user:inference user:mcp_servers"}
    saved = json.loads(path.read_text())
    assert saved["mcpOAuth"] == {"srv|1": {"accessToken": "m"}}  # the rest of the file as it was
    assert (saved["claudeAiOauth"]["accessToken"], saved["claudeAiOauth"]["refreshToken"]) == ("a2", "r2")
    assert saved["claudeAiOauth"]["scopes"] == ["user:inference"]
    assert saved["claudeAiOauth"]["expiresAt"] > ms(28000)
    # Written by the agent service (AGS-08, AGS-09), under the lock this holds on the file's directory meanwhile (AGS-13).
    assert agent_service.writes == [(str(path), "claudeAiOauth", None)] and not agent_service.locked()
    assert call["headers"]["user-agent"] == "claude-cli/2.1.351 (external, cli)"  # AGT-90
    # Refreshed once: the next request takes what was written; reused until 5 minutes before it lapses.
    assert login.headers() == {"Authorization": "Bearer a2"} and len(posted.calls) == 1
    reuse = login.reuse()
    assert reuse["files"] == {str(path): "written"} and 28000 - 300 < reuse["seconds"] <= 28800 - 300


def test_without_the_agent_service_to_write_through_a_login_is_not_refreshed_but_used_till_it_lapses(
        tmp_path, posted, monkeypatch):
    """AGT-12, AGS-08: outside a provider's job (the models list, the settings form's suggestions, a
    run's plan: a core with no login) a login about to lapse is not refreshed, which would lose the
    refresh token the server rotates: its token is sent till it lapses, then refused, the file as it was."""
    monkeypatch.delattr(core, "login")
    path = tmp_path / ".credentials.json"
    write_login(path, ms(60))
    before = path.read_text()
    assert creds.Login({"credentials": str(path)}, core).token() == "a1"
    write_login(path, ms(-10))
    login = creds.Login({"credentials": str(path)}, core)
    with pytest.raises(RuntimeError, match="has lapsed"):
        login.token()
    assert posted.calls == [] and json.loads(path.read_text())["claudeAiOauth"]["refreshToken"] == json.loads(before)["claudeAiOauth"]["refreshToken"]


def test_without_the_agent_service_an_mcp_token_is_not_refreshed_and_the_one_it_has_is_sent(tmp_path, posted, monkeypatch):
    """AGT-29: the same of a remote MCP server's token, where the route sends the token it has."""
    monkeypatch.delattr(core, "login")
    credentials, config = tmp_path / ".credentials.json", tmp_path / ".claude.json"
    credentials.write_text(json.dumps({"mcpOAuth": {"s|1": {"serverName": "s", "serverUrl": "https://x", "accessToken": "m1",
                                                             "refreshToken": "mr", "expiresAt": ms(60)}}}))
    config.write_text(json.dumps({"mcpServers": {"s": {"url": "https://x"}}}))
    server = creds.McpServer({"credentials": str(credentials), "config": str(config), "server": "s", "url": "https://x"}, core)
    assert server.token() == "m1" and posted.calls == []


def test_a_refreshed_login_the_agent_service_cannot_write_is_sent_all_the_same(tmp_path, posted, agent_service):
    """AGS-09: the provider writes no file itself; the new token goes on the request."""
    path = tmp_path / ".credentials.json"
    write_login(path, ms(60))
    before = path.read_text()
    login = creds.provider({"source": "login", "credentials": str(path)}, core)
    posted.answers.append({"access_token": "a2", "expires_in": 3600})
    agent_service.down = True
    assert login.headers() == {"Authorization": "Bearer a2"}
    assert path.read_text() == before and not agent_service.locked()


def test_a_login_that_is_not_to_be_written_is_not_refreshed(tmp_path, posted, agent_service):
    """AGS-08: what a refresh answers could not be kept, and the refresh token the server rotates would be lost."""
    path = tmp_path / ".credentials.json"
    write_login(path, ms(60))
    agent_service.fixed = "it is a link"
    assert creds.provider({"source": "login", "credentials": str(path)}, core).headers() == {"Authorization": "Bearer a1"}
    write_login(path, ms(-10))
    with pytest.raises(RuntimeError, match="lapsed: it is not refreshed, since it is a link"):
        creds.Login({"credentials": str(path)}, core).token()
    assert posted.calls == [] and agent_service.writes == []


def test_AGS_13_a_login_another_provider_refreshes_meanwhile_is_not_refreshed_again(tmp_path, posted, agent_service):
    """The lock held by another run's provider: this one waits, then takes what that one had written."""
    path = tmp_path / ".credentials.json"
    write_login(path, ms(60))
    login = creds.provider({"source": "login", "credentials": str(path)}, core)
    got = []
    agent_service.lock.acquire()
    asking = threading.Thread(target=lambda: got.append(login.headers()), daemon=True)
    asking.start()
    end = time.monotonic() + 20
    while not agent_service.waiting and time.monotonic() < end:
        time.sleep(0.005)
    assert agent_service.waiting == 1 and got == []
    write_login(path, ms(3600), token="theirs")
    agent_service.lock.release()
    asking.join(20)
    assert got == [{"Authorization": "Bearer theirs"}] and posted.calls == []


def test_one_refresh_at_a_time(tmp_path, posted, monkeypatch):
    path = tmp_path / ".credentials.json"
    write_login(path, ms(60))
    login = creds.provider({"source": "login", "credentials": str(path)}, core)
    posted.answers.append({"access_token": "a2", "expires_in": 3600})
    tokens = []
    threads = [threading.Thread(target=lambda: tokens.append(login.headers())) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(posted.calls) == 1 and tokens == [{"Authorization": "Bearer a2"}] * 5
    assert json.loads(path.read_text())["claudeAiOauth"]["refreshToken"] == "r1"  # none new: the old one goes on


@pytest.mark.parametrize("content", [None, "{}", json.dumps({"claudeAiOauth": {"accessToken": "a"}}), "garbage"])
def test_without_a_login_the_provider_fails_saying_to_sign_in_again(tmp_path, content):
    """AGT-91."""
    path = tmp_path / ".credentials.json"
    if content is not None:
        path.write_text(content)
    with pytest.raises(RuntimeError, match="could not be refreshed: sign in to Claude again"):
        creds.provider({"source": "login", "credentials": str(path)}, core)


def test_without_a_login_the_routes_check_at_the_start_says_to_sign_in_on_this_machine(tmp_path, monkeypatch):
    """AGT-85: outside the provider's job, Login's own message."""
    monkeypatch.setattr(core, "in_job", False)
    with pytest.raises(ValueError, match="there is no Claude login in .*claude-token"):
        creds.provider({"source": "login", "credentials": str(tmp_path / ".credentials.json")}, core)


def test_a_login_gone_as_it_is_to_be_refreshed_fails_the_request(tmp_path):
    path = tmp_path / ".credentials.json"
    write_login(path, ms(60))
    login = creds.provider({"source": "login", "credentials": str(path)}, core)
    path.write_text("{}")
    with pytest.raises(RuntimeError, match="could not be refreshed: sign in to Claude again"):  # AGT-91
        login.headers()


def test_a_refresh_answered_without_a_token_fails_the_request(tmp_path, posted):
    path = tmp_path / ".credentials.json"
    write_login(path, ms(60))
    login = creds.provider({"source": "login", "credentials": str(path)}, core)
    posted.answers.append({"error": "invalid_grant"})
    with pytest.raises(RuntimeError, match="could not be refreshed: sign in to Claude again"):  # AGT-91
        login.headers()
    assert json.loads(path.read_text())["claudeAiOauth"]["accessToken"] == "a1"


# --- a remote MCP server ----------------------------------------------------------------------

URL = "https://mcp.example.com/mcp"


@pytest.fixture
def mcp(tmp_path):
    config, path = tmp_path / ".claude.json", tmp_path / ".credentials.json"
    config.write_text(json.dumps({"mcpServers": {"linear": {"type": "http", "url": URL,
                                                            "headers": {"X-Team": "t", "Authorization": "Bearer old"}}}}))
    path.write_text(json.dumps({"claudeAiOauth": {}, "mcpOAuth": {
        "other|1": {"serverName": "other", "serverUrl": URL, "accessToken": "no"},
        "linear|2": {"serverName": "linear", "serverUrl": URL, "accessToken": "m1", "refreshToken": "mr1",
                     "expiresAt": ms(3600), "clientId": "cid",
                     "discoveryState": {"authorizationServerUrl": "https://auth.example.com/tenant"}}}}))
    server = creds.provider({"source": "mcp", "credentials": str(path), "config": str(config), "server": "linear",
                             "url": URL}, core)
    return types.SimpleNamespace(server=server, config=config, path=path)


def test_an_mcp_server_gets_its_configured_headers_and_its_token(mcp, posted):
    assert mcp.server.headers() == {"X-Team": "t", "Authorization": "Bearer m1"}
    assert posted.calls == []


def test_an_mcp_server_without_a_token_gets_its_headers_alone(mcp):
    mcp.path.write_text("{}")
    assert mcp.server.headers() == {"X-Team": "t", "Authorization": "Bearer old"}


def test_an_mcp_server_gone_from_your_config_fails_the_request(mcp):
    mcp.config.write_text(json.dumps({"mcpServers": {"linear": {"type": "http", "url": "https://elsewhere"}}}))
    with pytest.raises(RuntimeError, match="is gone from"):
        mcp.server.headers()


def test_an_mcp_token_lapsed_is_refreshed_where_its_authorization_server_says(mcp, posted):
    data = json.loads(mcp.path.read_text())
    data["mcpOAuth"]["linear|2"]["expiresAt"] = ms(-10)
    mcp.path.write_text(json.dumps(data))
    posted.answers += [{"token_endpoint": "https://auth.example.com/token"},
                       {"access_token": "m2", "refresh_token": "mr2", "expires_in": 600}]
    assert mcp.server.headers()["Authorization"] == "Bearer m2"
    assert [c["url"] for c in posted.calls] == [
        "https://auth.example.com/.well-known/oauth-authorization-server/tenant", "https://auth.example.com/token"]
    assert posted.calls[1]["data"] == b"grant_type=refresh_token&refresh_token=mr1&client_id=cid"
    assert [c["headers"]["user-agent"] for c in posted.calls] == ["claude-cli/2.1.351 (external, cli)"] * 2  # AGT-90
    saved = json.loads(mcp.path.read_text())["mcpOAuth"]
    assert (saved["linear|2"]["accessToken"], saved["linear|2"]["refreshToken"]) == ("m2", "mr2")
    assert saved["other|1"]["accessToken"] == "no"
    assert set(mcp.server.reuse()["files"]) == {str(mcp.path), str(mcp.config)} and mcp.server.reuse()["files"][str(mcp.path)] == "written"


def test_an_mcp_token_that_cannot_be_refreshed_is_sent_as_it_is(mcp, posted):
    data = json.loads(mcp.path.read_text())
    data["mcpOAuth"]["linear|2"]["expiresAt"] = ms(-10)
    mcp.path.write_text(json.dumps(data))
    posted.answers.append({"token_endpoint": "http://plain.example.com/token"})  # not https: not trusted
    assert mcp.server.headers()["Authorization"] == "Bearer m1"
    assert len(posted.calls) == 1
    assert mcp.server.reuse()["seconds"] == 0  # tried again with the next request


def test_metadata_url_follows_rfc_8414():
    assert creds.metadata_url("https://a.example.com") == "https://a.example.com/.well-known/oauth-authorization-server"
    assert creds.metadata_url("https://a.example.com/t/1/") == "https://a.example.com/.well-known/oauth-authorization-server/t/1"
