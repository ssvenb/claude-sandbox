"""agents/claude/host/models.py: the models Anthropic's API lists, for a role's model (WEB-187),
asked with the credential the group's runs use, which never comes out of it (WEB-188)."""
import json
import os
import time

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
    return str(path)


def test_the_groups_claude_token_lists_the_models_page_after_page(tmp_path):
    env = {"CLAUDE_AUTH": "team", "SANDBOX_AUTH_FILE": auth_file(tmp_path, {"team": {"type": "claude-token", "token": "sk-ant-oat-secret"}})}
    get = answering({"data": [{"id": "claude-opus-5-5", "display_name": "Claude Opus 5.5"}], "has_more": True, "last_id": "claude-opus-5-5"},
                    {"data": [{"id": "claude-haiku-5-5"}, {"no": "id"}], "has_more": False})
    out = models.main(env, get)
    assert out == {"models": [{"id": "claude-opus-5-5", "name": "Claude Opus 5.5"}, {"id": "claude-haiku-5-5", "name": "claude-haiku-5-5"}]}
    assert get.asked == [("https://api.anthropic.com/v1/models?limit=1000", "sk-ant-oat-secret"),
                         ("https://api.anthropic.com/v1/models?limit=1000&after_id=claude-opus-5-5", "sk-ant-oat-secret")]
    assert "secret" not in json.dumps(out)


def test_without_a_token_your_login_lists_them(tmp_path):
    """SET-52's machine login: ~/.claude's (CLAUDE_HOME_DIR), while it is mounted."""
    (tmp_path / "claude").mkdir()
    (tmp_path / "claude/.credentials.json").write_text(json.dumps({"claudeAiOauth": {
        "accessToken": "login-token", "refreshToken": "r", "expiresAt": int((time.time() + 3600) * 1000)}}))
    get = answering({"data": [{"id": "claude-fable-5-2", "display_name": "Fable"}]})
    assert models.main({"CLAUDE_HOME_DIR": str(tmp_path / "claude"), "CLAUDE_HOME_MOUNT": "1"}, get) == {
        "models": [{"id": "claude-fable-5-2", "name": "Fable"}]}
    assert get.asked[0][1] == "login-token"


def test_no_credential_no_answer_or_an_error_is_said_without_the_secret(tmp_path):
    """WEB-189: why they cannot be listed."""
    get = answering()
    out = models.main({"CLAUDE_HOME_MOUNT": "0"}, get)
    assert "no credential to list them with" in out["error"] and get.asked == []
    out = models.main({"CLAUDE_HOME_DIR": str(tmp_path / "none")}, get)
    assert "there is no Claude login" in out["error"]
    env = {"CLAUDE_AUTH": "team", "SANDBOX_AUTH_FILE": auth_file(tmp_path, {"team": {"type": "claude-token", "token": "sk-secret"}})}
    out = models.main(env, answering(fail=OSError("HTTP Error 401: Unauthorized")))
    assert out == {"error": "could not list Anthropic's models: HTTP Error 401: Unauthorized"}
    assert "has no authentication of that name" in models.main({**env, "CLAUDE_AUTH": "gone"}, get)["error"]
