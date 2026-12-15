"""Acceptance tests: REQUIREMENTS.md › Settings › Model and reasoning effort, the web UI server's part
of SET-71 (run.sh's is tests/acceptance/test_agent_settings.py) and WEB-281: a role's model for a
project group, saved through the server's API (PUT /api/roles/<name>), as the role form and its JSON
view save it. The models an agent's API lists: deepseek's, a stand-in at its profile's apiUrl."""
import http.server
import json
import threading
import types

import pytest


def put_role(ui, body):
    return ui("/api/roles/coder", json.dumps(body).encode(), "PUT")


@pytest.mark.parametrize("model", ["-opus", "opus 4", "a" * 129, "op$us", "ünicode", "", ".opus"])
def test_set71_a_role_model_that_is_not_a_models_name_is_not_saved(ui, model):
    """SET-71: the role's model for the group is not 1 to 128 letters, digits, '.', '_', ':', '/', '[',
    ']' or '-' starting with a letter or a digit: the server refuses to save it, naming the setting,
    and roles.json is left as it was."""
    roles = ui.tmp / ".config/claude-sandbox/roles.json"
    before = roles.read_text()
    refused = put_role(ui, {"groupSettings": {"work": {"model": model}}})
    assert refused.status == 400, f"saved: {model!r}"
    assert "model" in refused.read().decode()
    assert roles.read_text() == before


@pytest.mark.parametrize("model", ["claude-opus-5-5", "opus", "us.anthropic.claude-opus-5-5:0", "claude-opus-5-5[1m]",
                                   "a" * 128, "org/model_1", "7b"])
def test_set71_a_role_model_that_is_a_models_name_is_saved(ui, model):
    """SET-71 (its other side): such a name is saved as it is."""
    saved = put_role(ui, {"groupSettings": {"work": {"model": model}}})
    assert saved.status == 200, saved.read().decode()
    roles = json.loads((ui.tmp / ".config/claude-sandbox/roles.json").read_text())
    assert roles["coder"]["groupSettings"]["work"]["model"] == model


# --- WEB-281: a model the group's agent's API does not list -------------------------------------

LISTED = ("deepseek-v4-pro", "deepseek-v4-flash")


@pytest.fixture
def deepseek(ui):
    """Group `home` runs deepseek on profile p, whose API (a stand-in at its apiUrl, WEB-188) lists
    LISTED, or answers `.status` with nothing listed once set otherwise: `.roles` is roles.json."""
    class Api(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            body = json.dumps({"object": "list", "data": [{"id": m} for m in LISTED]}).encode()
            self.send_response(api.status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body if api.status == 200 else b'{"error": "down"}')

        def log_message(self, *_):
            pass
    server = http.server.HTTPServer(("127.0.0.1", 0), Api)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    home = ui.tmp / ".config/claude-sandbox"
    (home / "auth.json").write_text(json.dumps({"ds": {"type": "api-key", "key": "sk-ds"}}))
    (home / "auth.json").chmod(0o600)
    (home / "settings.json").write_text(json.dumps({"groups": ["work", "home"], "agents": {"deepseek": {"profiles": [
        {"name": "p", "auth": "ds", "apiUrl": f"http://127.0.0.1:{server.server_port}"}]}}}))
    (home / "groups/home.json").write_text(json.dumps({"agent": "deepseek", "agentProfile": "p"}))
    api = types.SimpleNamespace(status=200, roles=home / "roles.json")
    yield api
    server.shutdown()


def home_model(model):
    return {"groupSettings": {"home": {"model": model}}}


def test_WEB_281_a_model_the_agents_api_lists_is_saved(ui, deepseek):
    """WEB-281 (its other side): home's model is one the deepseek API lists: the role is saved."""
    status, said = (r := put_role(ui, home_model("deepseek-v4-flash"))).status, r.read().decode()
    assert status == 200, said[:300]
    assert json.loads(deepseek.roles.read_text())["coder"] == home_model("deepseek-v4-flash")


@pytest.mark.parametrize("held", [{}, {"coder": home_model("deepseek-v3-gone") | {"label": "x"}, "reviewer": home_model("deepseek-v9")},
                                  {"coder": {"groupSettings": {"work": {"model": "deepseek-v9"}}}}],
                         ids=["held-nowhere", "held-by-another-role", "held-for-another-group"])
def test_WEB_281_a_model_the_agents_api_does_not_list_is_refused_naming_it_and_the_group(ui, deepseek, held):
    """WEB-281: home's model deepseek-v9 is not among those the deepseek API lists, the list was
    read, and roles.json does not hold it for coder and home (it holds it nowhere, or for another
    role, or for another group): saving coder (the role form and its JSON view both PUT it) is
    refused, naming the model and the group, and roles.json is left as it was."""
    if held:
        deepseek.roles.write_text(json.dumps(held))
    before = deepseek.roles.read_text()
    refused = put_role(ui, home_model("deepseek-v9"))
    said = refused.read().decode()
    assert refused.status == 400, f"saved a model the agent's API does not list: {refused.status} {said[:300]}"
    assert "deepseek-v9" in said and "home" in said, said[:300]
    assert deepseek.roles.read_text() == before


def test_WEB_281_the_model_roles_json_already_holds_for_the_role_and_group_is_saved(ui, deepseek):
    """WEB-281 (its exception): roles.json already holds deepseek-v3-gone, which the API no longer
    lists, for coder and home: coder saved with it (its label changed) is saved."""
    deepseek.roles.write_text(json.dumps({"coder": home_model("deepseek-v3-gone")}))
    saved = put_role(ui, {**home_model("deepseek-v3-gone"), "label": "Coder"})
    assert saved.status == 200, saved.read().decode()[:300]
    assert json.loads(deepseek.roles.read_text())["coder"] == {**home_model("deepseek-v3-gone"), "label": "Coder"}


def test_WEB_281_while_the_list_cannot_be_read_any_model_is_saved(ui, deepseek):
    """WEB-281 (its exception, WEB-189): the deepseek API answers 500, so its models cannot be
    listed: a model it may not list is saved."""
    deepseek.status = 500
    saved = put_role(ui, home_model("deepseek-v9"))
    assert saved.status == 200, saved.read().decode()[:300]
    assert json.loads(deepseek.roles.read_text())["coder"] == home_model("deepseek-v9")
