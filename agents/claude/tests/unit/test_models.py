"""agents/claude/host/models.py: the models Anthropic's API lists, for a role's model (WEB-187),
asked with the credential the group's runs use, which never comes out of it (WEB-188)."""
import contextlib
import http.server
import json
import os
import threading
import time

import pytest
from support.harness import load

models = load("agents/claude/host/models.py")


@contextlib.contextmanager
def redirecting():
    """A server that answers 302 to a second one, and what each was asked: (first's URL, asked)."""
    asked = {"first": [], "second": []}

    def handler(name, answer):
        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                asked[name].append((self.path, {k.lower(): v for k, v in self.headers.items()}))
                answer(self)

            def log_message(self, *args):
                pass
        return H

    def ok(h):
        h.send_response(200)
        h.send_header("Content-Type", "application/json")
        h.end_headers()
        h.wfile.write(b'{"data": [{"id": "elsewhere"}]}')

    second = http.server.HTTPServer(("127.0.0.1", 0), handler("second", ok))

    def moved(h):
        h.send_response(302)
        h.send_header("Location", f"http://127.0.0.1:{second.server_port}/models")
        h.end_headers()

    first = http.server.HTTPServer(("127.0.0.1", 0), handler("first", moved))
    for server in (first, second):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{first.server_port}", asked
    finally:
        for server in (first, second):
            server.shutdown()
            server.server_close()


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
    env = {"CLAUDE_AUTH": "team", "SANDBOX_SETTINGS_DIR": auth_file(tmp_path, {"team": {"type": "claude-token", "token": "sk-secret"}})}
    out = models.main(env, answering(fail=OSError("HTTP Error 401: Unauthorized")))
    assert out == {"error": "could not list Anthropic's models: HTTP Error 401: Unauthorized"}
    assert "has no authentication of that name" in models.main({**env, "CLAUDE_AUTH": "gone"}, get)["error"]


@pytest.mark.parametrize("off", ["0", "false", "no", "off"])
def test_your_login_is_not_sent_while_the_mount_is_off_as_the_agent_reads_it(tmp_path, off):
    """WEB-188: the credential the group's runs use; agent.py's off (any of its words) is off here
    too, and a value it refuses is the list's error."""
    (tmp_path / "claude").mkdir()
    (tmp_path / "claude/.credentials.json").write_text(json.dumps({"claudeAiOauth": {
        "accessToken": "login-token", "refreshToken": "r", "expiresAt": int((time.time() + 3600) * 1000)}}))
    get = answering({"data": []})
    out = models.main({"CLAUDE_HOME_DIR": str(tmp_path / "claude"), "CLAUDE_HOME_MOUNT": off}, get)
    assert "no credential to list them with" in out["error"] and get.asked == []
    out = models.main({"CLAUDE_HOME_DIR": str(tmp_path / "claude"), "CLAUDE_HOME_MOUNT": "maybe"}, get)
    assert "CLAUDE_HOME_MOUNT must be 0 or 1 (got: maybe)" in out["error"] and get.asked == []
    for on in ("", "true", "yes", "on"):
        assert models.main({"CLAUDE_HOME_DIR": str(tmp_path / "claude"), "CLAUDE_HOME_MOUNT": on}, answering({"data": []})) == {"models": []}


def test_a_redirect_is_the_lists_error_and_never_followed(tmp_path, monkeypatch):
    """WEB-188: the credential goes to Anthropic's /v1/models alone, not to where a 3xx points."""
    env = {"CLAUDE_AUTH": "team", "SANDBOX_SETTINGS_DIR": auth_file(tmp_path, {"team": {"type": "claude-token", "token": "sk-ant-oat-secret"}})}
    with redirecting() as (url, asked):
        monkeypatch.setattr(models.routes, "API", url)
        out = models.main(env)
    assert out == {"error": "could not list Anthropic's models: HTTP Error 302: Found"}
    assert [path for path, _ in asked["first"]] == ["/v1/models?limit=1000"]
    assert asked["first"][0][1]["authorization"] == "Bearer sk-ant-oat-secret"  # the first was asked with it
    assert asked["second"] == []
