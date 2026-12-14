"""agents/deepseek/host/models.py: the models DeepSeek's API lists, for a role's model (WEB-187),
asked with the group's profile's api-key at /models under its API URL alone (WEB-188)."""
import contextlib
import http.server
import json
import os
import threading

from support.harness import load

models = load("agents/deepseek/host/models.py")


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
    return {"DEEPSEEK_AUTH": "ds", "SANDBOX_SETTINGS_DIR": str(path.parent), **more}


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


def test_a_redirect_is_the_lists_error_and_never_followed(tmp_path):
    """WEB-188: the key goes to /models under the API URL alone, not to where a 3xx points."""
    with redirecting() as (url, asked):
        out = models.main(env_with_key(tmp_path, DEEPSEEK_API_URL=url))
    assert out == {"error": "could not list DeepSeek's models: HTTP Error 302: Found"}
    assert [path for path, _ in asked["first"]] == ["/models"]
    assert asked["first"][0][1]["x-api-key"] == "sk-secret"  # the first was asked with it
    assert asked["second"] == []
