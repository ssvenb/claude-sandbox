"""agents/claude/host/credentials.py: the provider the credential proxy loads for Claude's routes — a
claude-token, and the login that the agent service keeps, refreshed there."""
import io
import json
import threading
import time
import types

import pytest
from interfaces.service.host import provider as core
from services.credproxy.host import proxy
from support.harness import REPO, load

creds = load("agents/claude/host/credentials.py")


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


def test_the_proxy_loads_it_as_an_agents_provider(kept_login):
    kept_login.text = login(3600)
    route = proxy._Route({"name": "a", "upstream": "https://api.anthropic.com",
                          "auth": {"provider": str(REPO / "agents/claude/host/credentials.py"), "options": {"source": "login"}}}, provider=core.load_provider)
    assert route.injector.kind() == "provider"


@pytest.mark.parametrize("options, message", [
    ({}, "options.source is one of token, login"),
    ({"source": "token"}, "names a claude-token authentication"),
    ({"source": "mcp"}, "options.source is one of token, login"),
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

def login(expires_in, token="a1", refresh="r1", **extra):
    return json.dumps({"claudeAiOauth": {"accessToken": token, "refreshToken": refresh, "expiresAt": ms(expires_in),
                                         "scopes": ["user:inference", "user:mcp_servers"]}, **extra})


@pytest.fixture
def its(kept_login):
    """The provider on the login that is kept."""
    return lambda: creds.provider({"source": "login"}, core)


def test_a_login_still_good_is_sent_as_it_is(posted, kept_login, its):
    kept_login.text = login(3600)
    assert its().headers() == {"Authorization": "Bearer a1"} and posted.calls == [] and kept_login.puts == []


def test_a_login_about_to_lapse_is_refreshed_here_and_kept_by_the_agent_service(posted, kept_login, its):
    kept_login.text = login(60, other={"x": [1]})
    provider = its()
    posted.answers.append({"access_token": "a2", "refresh_token": "r2", "expires_in": 28800, "scope": "user:inference"})
    assert provider.headers() == {"Authorization": "Bearer a2"}
    [call] = posted.calls
    assert call["url"] == creds.TOKEN_URL
    assert json.loads(call["data"]) == {"grant_type": "refresh_token", "refresh_token": "r1",
                                        "client_id": creds.CLIENT_ID, "scope": "user:inference user:mcp_servers"}
    [put] = kept_login.puts
    saved = json.loads(put)
    assert saved["other"] == {"x": [1]}  # the rest of it as it was
    assert (saved["claudeAiOauth"]["accessToken"], saved["claudeAiOauth"]["refreshToken"]) == ("a2", "r2")
    assert saved["claudeAiOauth"]["scopes"] == ["user:inference"] and saved["claudeAiOauth"]["expiresAt"] > ms(28000)
    assert not kept_login.locked()  # AGS-13
    assert call["headers"]["user-agent"] == "claude-cli/2.1.351 (external, cli)"  # AGT-90
    # Refreshed once: the next request takes what was kept; reused until 5 minutes before it lapses.
    assert provider.headers() == {"Authorization": "Bearer a2"} and len(posted.calls) == 1
    reuse = provider.reuse()
    assert reuse["files"] == {"login:claude": kept_login.version} and 28000 - 300 < reuse["seconds"] <= 28800 - 300


def test_a_refreshed_login_the_agent_service_cannot_keep_is_sent_all_the_same(posted, kept_login, its):
    kept_login.text = before = login(60)
    provider = its()
    posted.answers.append({"access_token": "a2", "expires_in": 3600})
    kept_login.down = True
    assert provider.headers() == {"Authorization": "Bearer a2"}
    assert kept_login.text == before and not kept_login.locked()


def test_AGS_13_a_login_another_provider_refreshes_meanwhile_is_not_refreshed_again(posted, kept_login, its):
    """The lock held by another run's provider: this one waits, then takes what that one had kept."""
    kept_login.text = login(60)
    provider, got = its(), []
    kept_login.lock.acquire()
    asking = threading.Thread(target=lambda: got.append(provider.headers()), daemon=True)
    asking.start()
    end = time.monotonic() + 20
    while not kept_login.waiting and time.monotonic() < end:
        time.sleep(0.005)
    assert kept_login.waiting == 1 and got == []
    kept_login.text = login(3600, token="theirs")
    kept_login.lock.release()
    asking.join(20)
    assert got == [{"Authorization": "Bearer theirs"}] and posted.calls == []


def test_one_refresh_at_a_time(posted, kept_login, its):
    kept_login.text = login(60)
    provider = its()
    posted.answers.append({"access_token": "a2", "expires_in": 3600})
    tokens = []
    threads = [threading.Thread(target=lambda: tokens.append(provider.headers())) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(posted.calls) == 1 and tokens == [{"Authorization": "Bearer a2"}] * 5
    assert json.loads(kept_login.text)["claudeAiOauth"]["refreshToken"] == "r1"  # none new: the old one goes on


NONE = [None, "{}", json.dumps({"claudeAiOauth": {"accessToken": "a"}}), "garbage"]


@pytest.mark.parametrize("content", NONE)
def test_without_a_login_the_provider_fails_saying_to_sign_in_again(kept_login, its, content):
    """AGT-91."""
    kept_login.text = content
    with pytest.raises(RuntimeError, match="could not be refreshed: sign in to Claude again on the dashboard"):
        its()


@pytest.mark.parametrize("content", NONE)
def test_without_a_login_the_routes_check_at_the_start_says_to_sign_in_on_the_dashboard(kept_login, its, monkeypatch, content):
    """AGT-85: outside the provider's job, Login's own message; also where nobody is there to ask for one."""
    kept_login.text = content
    monkeypatch.setattr(core, "in_job", False)
    for _ in range(2):
        with pytest.raises(ValueError, match="there is no Claude login .* sign in to Claude on the dashboard, or pick a claude-token"):
            its()
        monkeypatch.setattr(core, "kept", None)


def test_a_login_gone_as_it_is_to_be_refreshed_fails_the_request(kept_login, its):
    kept_login.text = login(60)
    provider = its()
    kept_login.text = None
    with pytest.raises(RuntimeError, match="could not be refreshed: sign in to Claude again"):  # AGT-91
        provider.headers()


def test_a_refresh_answered_without_a_token_fails_the_request(posted, kept_login, its):
    kept_login.text = before = login(60)
    provider = its()
    posted.answers.append({"error": "invalid_grant"})
    with pytest.raises(RuntimeError, match="could not be refreshed: sign in to Claude again"):  # AGT-91
        provider.headers()
    assert kept_login.text == before and not kept_login.locked()
