"""agents/copilot/host: the provider the credential proxy loads for Copilot's routes (credentials.py),
and the routes (routes.py)."""
import io
import json

import pytest
from interfaces.service.host import provider as core
from services.credproxy.host import proxy
from support.harness import REPO, load

creds = load("agents/copilot/host/credentials.py")
routes = load("agents/copilot/host/routes.py")
USER = {"host": "https://github.com", "login": "me"}


@pytest.mark.parametrize("config, token", [
    ({"lastLoggedInUser": USER, "copilotTokens": {"https://github.com:me": "gho_1", "https://github.com:you": "gho_2"}}, "gho_1"),
    ({"last_logged_in_user": USER, "copilot_tokens": {"https://github.com:me": "gho_old"}}, "gho_old"),  # the older spelling
    ({"copilotTokens": {"https://github.com:me": "gho_only"}}, "gho_only"),  # no user said: the only one
    ({"copilotTokens": {"a:x": "1", "b:y": "2"}}, None),  # which one is not said
    ({"lastLoggedInUser": USER}, None),  # in the system keychain
    ({}, None),
])
def test_the_login_is_the_last_accounts_plain_text_token(config, token):
    assert creds.login_token(config) == token


def test_the_config_may_hold_comment_lines():
    assert creds.parsed('// written by Copilot\n{"copilotTokens": {"a:b": "gho_x"}}\n') == {"copilotTokens": {"a:b": "gho_x"}}
    assert creds.parsed("{nope") == {} and creds.parsed(None) == {}


def test_the_login_is_the_one_that_the_agent_service_keeps_and_holds_until_another_is(kept_login):
    """AGS-08, CPX-03: its version is what the proxy reuses the headers for."""
    kept_login.text = json.dumps({"lastLoggedInUser": USER, "copilotTokens": {"https://github.com:me": "gho_kept"}})
    login = creds.provider({"source": "login"}, core)
    assert login.headers() == {"Authorization": "Bearer gho_kept"} and login.reuse() == {"seconds": 300, "files": {"login:copilot": kept_login.version}}


@pytest.mark.parametrize("text", [None, "{}", "garbage", json.dumps({"lastLoggedInUser": USER})])
def test_AGT_47_without_one_or_without_a_token_in_plain_text_it_says_to_sign_in(kept_login, monkeypatch, text):
    kept_login.text = text
    with pytest.raises(ValueError, match="sign in to Copilot on the dashboard, or pick a copilot-token") as e:
        creds.provider({"source": "login"}, core)
    assert ("holds no token in plain text" in str(e.value)) is (text is not None)
    monkeypatch.setattr(core, "kept", None)  # nobody there to ask
    with pytest.raises(ValueError, match="there is no Copilot login"):
        creds.provider({"source": "login"}, core)


def test_a_copilot_token_is_read_from_your_authentications(tmp_path, monkeypatch):
    file = tmp_path / "auth.json"
    file.write_text(json.dumps({"pat": {"type": "copilot-token", "token": "github_pat_1"}, "x": {"type": "api-key", "key": "k"}}))
    file.chmod(0o600)
    monkeypatch.setattr(core, "AUTH_FILE", str(file))
    assert creds.provider({"source": "token", "credential": "pat"}, core).headers() == {"Authorization": "Bearer github_pat_1"}
    with pytest.raises(ValueError, match="a route takes an copilot-token"):
        creds.provider({"source": "token", "credential": "x"}, core)


@pytest.mark.parametrize("options, message", [
    ({}, "options.source is one of token, login"),
    ({"source": "token"}, "names a copilot-token authentication"),
])
def test_what_a_source_needs(options, message):
    with pytest.raises(ValueError, match=message):
        creds.provider(options, core)


def test_the_proxy_loads_it_as_an_agents_provider(kept_login):
    kept_login.text = json.dumps({"copilotTokens": {"a:b": "gho_x"}})
    route = proxy._Route({"name": "a", "upstream": "https://api.github.com",
                          "auth": {"provider": str(REPO / "agents/copilot/host/credentials.py"), "options": {"source": "login"}}}, provider=core.load_provider)
    assert route.injector.headers() == {"Authorization": "Bearer gho_x"}


# --- routes.py ---------------------------------------------------------------------------------

def answering(monkeypatch, answer):
    seen = []

    def urlopen(req, timeout=None):
        seen.append((req.full_url, req.get_header("Authorization")))
        if isinstance(answer, Exception):
            raise answer
        return io.BytesIO(json.dumps(answer).encode())
    monkeypatch.setattr(routes.urllib.request, "urlopen", urlopen)
    return seen


def test_the_routes_reach_githubs_copilot_api_and_the_accounts_copilot_api(monkeypatch):
    seen = answering(monkeypatch, {"endpoints": {"api": "https://api.business.githubcopilot.com"}})
    auth = {"source": "token", "credential": "pat"}
    github, capi = routes.plan(47930, auth, "gho_x")
    assert seen == [("https://api.github.com/copilot_internal/user", "Bearer gho_x")]
    assert github == {"name": "github-api", "port": 47930, "upstream": "https://api.github.com", "containers": "sandbox",
                      "auth": {"provider": routes.PROVIDER, "options": auth}, "rewriteUrls": False, "stream": True,
                      "brief": False, "allowPaths": ["/copilot_internal/"], "allowMethods": ["GET", "POST"],
                      "containerEnv": {"COPILOT_DEBUG_GITHUB_API_URL": "http://127.0.0.1:47930"},
                      "credentialEnv": ["COPILOT_GITHUB_TOKEN"]}
    assert (capi["name"], capi["port"], capi["upstream"]) == ("copilot-api", 47931, "https://api.business.githubcopilot.com")
    assert capi["containerEnv"] == {"COPILOT_API_URL": "http://127.0.0.1:47931"} and "allowPaths" not in capi


@pytest.mark.parametrize("answer", [
    OSError("offline"), {}, {"endpoints": {"api": "http://api.githubcopilot.com"}},
    {"endpoints": {"api": "https://evil.example.com"}}, {"endpoints": {"api": "https://githubcopilot.com.evil.io"}}])
def test_the_copilot_api_is_the_default_one_unless_github_names_one_of_its_own(monkeypatch, answer):
    answering(monkeypatch, answer)
    assert routes.copilot_api("t") == "https://api.githubcopilot.com"


def test_the_command_line_prints_the_routes_or_says_what_is_wrong(kept_login, monkeypatch, capsys):
    answering(monkeypatch, OSError("offline"))
    monkeypatch.setattr(routes, "load_core", lambda token_fd=None: core)
    kept_login.text = json.dumps({"copilotTokens": {"a:b": "gho_x"}})
    for more in ([], ["--provided"]):  # AGT-33: the login wins over what a plugin brings
        assert routes.main(["--port", "47930", *more]) == 0
        found = json.loads(capsys.readouterr().out)
        assert [r["name"] for r in found] == ["github-api", "copilot-api"] and found[0]["auth"]["options"] == {"source": "login"}
    kept_login.text = None
    assert routes.main(["--port", "47930", "--provided"]) == 0 and json.loads(capsys.readouterr().out) == []  # AGT-50
    assert routes.main(["--port", "47930"]) == 1
    assert "❌ copilot: there is no Copilot login" in capsys.readouterr().err
