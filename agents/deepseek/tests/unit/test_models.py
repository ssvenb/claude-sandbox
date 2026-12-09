"""agents/deepseek/host/models.py: the models DeepSeek's API lists, for a role's model (WEB-187),
asked with the group's profile's api-key at /models under its API URL alone (WEB-188)."""
import json
import os

from support.harness import load

models = load("agents/deepseek/host/models.py")


def answering(body=None, fail=None):
    asked = []

    def get(url, secret):
        asked.append((url, secret))
        if fail:
            raise fail
        return body
    get.asked = asked
    return get


def env_with_key(tmp_path, **more):
    path = tmp_path / "auth.json"
    path.write_text(json.dumps({"ds": {"type": "api-key", "key": "sk-secret"}}))
    os.chmod(path, 0o600)
    return {"DEEPSEEK_AUTH": "ds", "SANDBOX_AUTH_FILE": str(path), **more}


def test_the_profiles_key_lists_the_models_at_its_api_url(tmp_path):
    get = answering({"object": "list", "data": [{"id": "deepseek-v4-pro"}, {"id": "deepseek-v4-flash"}, "odd"]})
    out = models.main(env_with_key(tmp_path), get)
    assert out == {"models": [{"id": "deepseek-v4-pro", "name": "deepseek-v4-pro"}, {"id": "deepseek-v4-flash", "name": "deepseek-v4-flash"}]}
    assert get.asked == [("https://api.deepseek.com/models", "sk-secret")] and "secret" not in json.dumps(out)
    get = answering({"data": []})
    models.main(env_with_key(tmp_path, DEEPSEEK_API_URL="https://gateway.example/deepseek/"), get)
    assert get.asked[0][0] == "https://gateway.example/deepseek/models"


def test_no_key_a_bad_url_or_no_answer_is_said(tmp_path):
    """WEB-189; DeepSeek has no machine login to fall back on."""
    get = answering({"data": []})
    assert "no API key to list them with" in models.main({}, get)["error"] and get.asked == []
    assert "not an http(s) URL" in models.main(env_with_key(tmp_path, DEEPSEEK_API_URL="ftp://x"), get)["error"]
    out = models.main(env_with_key(tmp_path), answering(fail=OSError("timed out")))
    assert out == {"error": "could not list DeepSeek's models: timed out"}
