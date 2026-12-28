"""Acceptance tests: REQUIREMENTS.md › Settings › Model and reasoning effort, the web UI server's part
of SET-71 (run.sh's: test_agent_settings.py) and WEB-281: a role's model for a
project group, saved through the server's API (PUT /api/roles/<name>), as the role form and its JSON
view save it. The models an agent lists: the stand-in agent's."""
import json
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


@pytest.mark.parametrize("model", ["large-5-5", "us.vendor.large-5-5:0", "large-5-5[1m]",
                                   "a" * 128, "org/model_1", "7b"])
def test_set71_a_role_model_that_is_a_models_name_is_saved(ui, model):
    """SET-71 (its other side): such a name is saved as it is."""
    saved = put_role(ui, {"groupSettings": {"work": {"model": model}}})
    assert saved.status == 200, saved.read().decode()
    roles = json.loads((ui.tmp / ".config/claude-sandbox/roles.json").read_text())
    assert roles["coder"]["groupSettings"]["work"]["model"] == model


# --- WEB-281: a model the group's agent's API does not list -------------------------------------

LISTED = ("small-4-pro", "small-4-flash")
MODELS = """import json, pathlib
listed = json.loads(pathlib.Path({listed!r}).read_text())
print(json.dumps({{"models": [{{"id": m, "name": m}} for m in listed]}} if listed else {{"error": "down"}}))
"""


@pytest.fixture
def agent(ui):
    """Group `home` runs the stand-in agent on profile p, whose models (its manifest's `models` command, WEB-188) are LISTED, or, once `.down()`, cannot be read: `.roles` is roles.json."""
    listed = ui.tmp / "listed.json"
    listed.write_text(json.dumps(LISTED))
    (ui.root / "agents/an-agent/host/models.py").write_text(MODELS.format(listed=str(listed)))
    home = ui.tmp / ".config/claude-sandbox"
    (home / "auth.json").write_text(json.dumps({"ds": {"type": "an-agent-token", "token": "sk-ds"}}))
    (home / "auth.json").chmod(0o600)
    (home / "settings.json").write_text(json.dumps({"groups": ["work", "home"], "agents": {"an-agent": {"profiles": [{"name": "p", "auth": "ds"}]}}}))
    (home / "groups/home.json").write_text(json.dumps({"agent": "an-agent", "agentProfile": "p"}))
    return types.SimpleNamespace(down=lambda: listed.write_text("[]"), roles=home / "roles.json")


def home_model(model):
    return {"groupSettings": {"home": {"model": model}}}


def test_WEB_281_a_model_the_agents_api_lists_is_saved(ui, agent):
    """WEB-281 (its other side): home's model is one the agent's API lists: the role is saved."""
    status, said = (r := put_role(ui, home_model("small-4-flash"))).status, r.read().decode()
    assert status == 200, said[:300]
    assert json.loads(agent.roles.read_text())["coder"] == home_model("small-4-flash")


@pytest.mark.parametrize("held", [{}, {"coder": home_model("small-3-gone") | {"label": "x"}, "reviewer": home_model("small-9")},
                                  {"coder": {"groupSettings": {"work": {"model": "small-9"}}}}],
                         ids=["held-nowhere", "held-by-another-role", "held-for-another-group"])
def test_WEB_281_a_model_the_agents_api_does_not_list_is_refused_naming_it_and_the_group(ui, agent, held):
    """WEB-281: home's model small-9 is not among those the agent's API lists, the list was
    read, and roles.json does not hold it for coder and home (it holds it nowhere, or for another
    role, or for another group): saving coder (the role form and its JSON view both PUT it) is
    refused, naming the model and the group, and roles.json is left as it was."""
    if held:
        agent.roles.write_text(json.dumps(held))
    before = agent.roles.read_text()
    refused = put_role(ui, home_model("small-9"))
    said = refused.read().decode()
    assert refused.status == 400, f"saved a model the agent's API does not list: {refused.status} {said[:300]}"
    assert "small-9" in said and "home" in said, said[:300]
    assert agent.roles.read_text() == before


def test_WEB_281_the_model_roles_json_already_holds_for_the_role_and_group_is_saved(ui, agent):
    """WEB-281 (its exception): roles.json already holds small-3-gone, which the API no longer
    lists, for coder and home: coder saved with it (its label changed) is saved."""
    agent.roles.write_text(json.dumps({"coder": home_model("small-3-gone")}))
    saved = put_role(ui, {**home_model("small-3-gone"), "label": "Coder"})
    assert saved.status == 200, saved.read().decode()[:300]
    assert json.loads(agent.roles.read_text())["coder"] == {**home_model("small-3-gone"), "label": "Coder"}


def test_WEB_281_while_the_list_cannot_be_read_any_model_is_saved(ui, agent):
    """WEB-281 (its exception, WEB-189): the agent's API is down, so its models cannot be
    listed: a model it may not list is saved."""
    agent.down()
    saved = put_role(ui, home_model("small-9"))
    assert saved.status == 200, saved.read().decode()[:300]
    assert json.loads(agent.roles.read_text())["coder"] == home_model("small-9")
