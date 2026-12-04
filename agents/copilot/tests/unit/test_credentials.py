"""agents/copilot/host: the provider the credential proxy loads for Copilot's routes (credentials.py),
the routes (routes.py), and the run's config.json without its tokens (strip-config.py)."""
import io
import json
import subprocess
import sys

import pytest
from support.harness import REPO, load

creds = load("agents/copilot/host/credentials.py")
routes = load("agents/copilot/host/routes.py")
core = load("src/services/credproxy/host/proxy.py")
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


def test_the_config_may_hold_comment_lines(tmp_path):
    path = tmp_path / "config.json"
    path.write_text('// written by Copilot\n{"copilotTokens": {"a:b": "gho_x"}}\n')
    assert creds.read_config(str(path)) == {"copilotTokens": {"a:b": "gho_x"}}
    path.write_text("{nope")
    assert creds.read_config(str(path)) == {} and creds.read_config(str(tmp_path / "absent")) == {}


def test_a_login_is_read_on_every_request(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"lastLoggedInUser": USER, "copilotTokens": {"https://github.com:me": "gho_1"}}))
    login = creds.provider({"source": "login", "config": str(path)}, core)
    assert login.headers() == {"Authorization": "Bearer gho_1"}
    path.write_text(json.dumps({"lastLoggedInUser": USER, "copilotTokens": {"https://github.com:me": "gho_2"}}))
    assert login.headers() == {"Authorization": "Bearer gho_2"}
    path.write_text("{}")
    with pytest.raises(RuntimeError, match="is gone"):
        login.headers()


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
    ({"source": "login"}, "names your Copilot CLI config.json"),
    ({"source": "login", "config": "/nonexistent/config.json"}, "no Copilot login stored as plain text"),
])
def test_what_a_source_needs(options, message):
    with pytest.raises(ValueError, match=message):
        creds.provider(options, core)


def test_the_proxy_loads_it_as_an_agents_provider(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"copilotTokens": {"a:b": "gho_x"}}))
    route = core._Route({"name": "a", "upstream": "https://api.github.com",
                         "auth": {"provider": str(REPO / "agents/copilot/host/credentials.py"),
                                  "options": {"source": "login", "config": str(path)}}})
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
    assert github == {"name": "github", "port": 47930, "upstream": "https://api.github.com", "containers": "sandbox",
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


def test_the_command_line_prints_the_routes_or_says_what_is_wrong(tmp_path, monkeypatch, capsys):
    answering(monkeypatch, OSError("offline"))
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"copilotTokens": {"a:b": "gho_x"}}))
    assert routes.main(["--port", "47930", "--login", str(path)]) == 0
    assert [r["name"] for r in json.loads(capsys.readouterr().out)] == ["github", "copilot-api"]
    path.write_text("{}")
    assert routes.main(["--port", "47930", "--login", str(path)]) == 1
    assert "❌ copilot: there is no Copilot login" in capsys.readouterr().err


# --- strip-config.py --------------------------------------------------------------------------

def strip(src, dst):
    return subprocess.run([sys.executable, REPO / "agents/copilot/host/strip-config.py", src, dst],
                          capture_output=True, text=True)


def test_the_runs_config_keeps_your_settings_and_none_of_your_tokens(tmp_path):
    src, dst = tmp_path / "config.json", tmp_path / "copy.json"
    src.write_text(json.dumps({"theme": "dark", "lastLoggedInUser": USER, "copilotTokens": {"a:b": "1"},
                               "copilot_tokens": {"a:b": "2"}, "authTokens": {"m": "3"}}))
    assert strip(src, dst).returncode == 0
    assert json.loads(dst.read_text()) == {"theme": "dark", "lastLoggedInUser": USER}
    assert dst.stat().st_mode & 0o777 == 0o600


def test_a_config_it_cannot_read_is_not_copied(tmp_path):
    src, dst = tmp_path / "config.json", tmp_path / "copy.json"
    src.write_text("{nope")
    assert strip(src, dst).returncode == 1 and not dst.exists()


def test_it_writes_through_no_link_left_where_the_copy_goes(tmp_path):
    src, dst, outside = tmp_path / "config.json", tmp_path / "copy.json", tmp_path / "outside"
    src.write_text("{}")
    dst.symlink_to(outside)
    assert strip(src, dst).returncode != 0 and not outside.exists()
