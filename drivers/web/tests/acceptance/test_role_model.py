"""Acceptance tests: REQUIREMENTS.md › Settings › Model and reasoning effort, the web UI server's part
of SET-71 (run.sh's is tests/acceptance/test_agent_settings.py): a role's model for a project group,
saved through the server's API (PUT /api/roles/<name>), as the settings page saves it."""
import json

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
