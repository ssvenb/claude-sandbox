"""agents/claude/host/models.py: the models Anthropic's API lists, for a role's model,
asked with the credential the group's runs use, which never comes out of it."""
import json
import os
import time

import pytest
from support.agents import redirecting
from support.harness import load

models = load("agents/claude/host/models.py")


def answering(*pages, fail=None):
    """A stand-in for the API: each call answers the next page; what it was asked with, in `asked`."""
    asked = []

    def get(url, bearer):
        asked.append((url, bearer))
        if fail:
            raise fail
        return pages[len(asked) - 1]
    get.asked = asked
    return get


def auth_file(tmp_path, entries):
    path = tmp_path / "auth.json"
    path.write_text(json.dumps(entries))
    os.chmod(path, 0o600)
    return str(tmp_path)  # the settings directory auth.json is in (AUTH-24)


def test_the_groups_claude_token_lists_the_models_page_after_page(tmp_path):
    env = {"CLAUDE_AUTH": "team", "SANDBOX_SETTINGS_DIR": auth_file(tmp_path, {"team": {"type": "claude-token", "token": "sk-ant-oat-secret"}})}
    get = answering({"data": [{"id": "claude-opus-5-5", "display_name": "Claude Opus 5.5"}], "has_more": True, "last_id": "claude-opus-5-5"},
                    {"data": [{"id": "claude-haiku-5-5"}, {"no": "id"}], "has_more": False})
    out = models.main(env, get)
    assert out == {"models": [{"id": "claude-opus-5-5", "name": "Claude Opus 5.5"}, {"id": "claude-haiku-5-5", "name": "claude-haiku-5-5"}]}
    assert get.asked == [("https://api.anthropic.com/v1/models?limit=1000", "sk-ant-oat-secret"),
                         ("https://api.anthropic.com/v1/models?limit=1000&after_id=claude-opus-5-5", "sk-ant-oat-secret")]
    assert "secret" not in json.dumps(out)


@pytest.fixture
def kept(kept_login, monkeypatch):
    """The login that is kept, asked for by the models' own `core`."""
    from interfaces.service.host import provider
    monkeypatch.setattr(models.routes, "load_core", lambda token_fd=None: provider)
    return kept_login


def test_without_a_token_the_login_lists_them(kept):
    """SET-52's login: the dashboard's sign-in's."""
    kept.text = json.dumps({"claudeAiOauth": {"accessToken": "login-token", "refreshToken": "r", "expiresAt": int((time.time() + 3600) * 1000)}})
    get = answering({"data": [{"id": "claude-fable-5-2", "display_name": "Fable"}]})
    assert models.main({}, get) == {"models": [{"id": "claude-fable-5-2", "name": "Fable"}]}
    assert get.asked[0][1] == "login-token"


def test_no_credential_no_answer_or_an_error_is_said_without_the_secret(tmp_path, kept):
    """Why they cannot be listed."""
    get = answering()
    out = models.main({}, get)
    assert "no credential to list them with: sign in to Claude on the dashboard" in out["error"] and get.asked == []
    env = {"CLAUDE_AUTH": "team", "SANDBOX_SETTINGS_DIR": auth_file(tmp_path, {"team": {"type": "claude-token", "token": "sk-secret"}})}
    out = models.main(env, answering(fail=OSError("HTTP Error 401: Unauthorized")))
    assert out == {"error": "could not list Anthropic's models: HTTP Error 401: Unauthorized"}
    assert "has no authentication of that name" in models.main({**env, "CLAUDE_AUTH": "gone"}, get)["error"]


def test_a_redirect_is_the_lists_error_and_never_followed(tmp_path, monkeypatch):
    """SEC-144: the credential goes to Anthropic's /v1/models alone, not to where a 3xx points."""
    env = {"CLAUDE_AUTH": "team", "SANDBOX_SETTINGS_DIR": auth_file(tmp_path, {"team": {"type": "claude-token", "token": "sk-ant-oat-secret"}})}
    with redirecting() as (url, asked):
        monkeypatch.setattr(models.routes, "API", url)
        out = models.main(env)
    assert out == {"error": "could not list Anthropic's models: HTTP Error 302: Found"}
    assert [path for path, _ in asked["first"]] == ["/v1/models?limit=1000"]
    assert asked["first"][0][1]["authorization"] == "Bearer sk-ant-oat-secret"  # the first was asked with it
    assert asked["second"] == []
