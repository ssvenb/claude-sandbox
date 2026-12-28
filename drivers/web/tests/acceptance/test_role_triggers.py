"""Acceptance tests: REQUIREMENTS.md › Web UI › WEB-327, the web UI server's check of a role's
`triggers` (ORC-269: a list of `{event, message}`, both non-empty strings) as the role form and its
JSON view (WEB-54) both save a role: PUT /api/roles/<name>. A malformed one is refused, naming the
setting and the index of each entry at fault, and roles.json is left as it was."""
import json
import re

import pytest

from acceptance.entered import Kept

GOOD = [{"event": "github.pr.ci-passed", "message": "CI passed on #{number} at {head}."},
        {"event": "my.own.event", "message": "Something happened."}]


def put_role(ui, body):
    return ui("/api/roles/coder", json.dumps(body).encode(), "PUT")


def roles_json(ui):
    return Kept(ui.tmp) / "roles.json"


def saved_well_formed(ui):
    """Saves coder with the well-formed GOOD: what a refusal is then measured against (roles.json
    holds triggers, so a refusal is not one of triggers as such)."""
    saved = put_role(ui, {"label": "Coder", "triggers": GOOD})
    said = saved.read().decode()
    assert saved.status == 200, f"WEB-327: well-formed triggers refused: {saved.status} {said[:300]}"
    return roles_json(ui).read_text()


def test_WEB_327_well_formed_triggers_are_saved_as_they_are(ui):
    """WEB-327 (its other side), ORC-269: a list of objects each holding exactly a non-empty string
    event and message, an event name no plugin declares among them, is saved as it is."""
    saved_well_formed(ui)
    assert json.loads(roles_json(ui).read_text())["coder"] == {"label": "Coder", "triggers": GOOD}


def test_WEB_327_an_empty_triggers_list_is_saved(ui):
    """WEB-327 (its other side): an empty list is a list of such objects (none): saved."""
    saved = put_role(ui, {"triggers": []})
    assert saved.status == 200, saved.read().decode()[:300]
    assert json.loads(roles_json(ui).read_text())["coder"].get("triggers", []) == []


@pytest.mark.parametrize("triggers", [{"event": "github.pr.ci-passed", "message": "m"}, "github.pr.ci-passed", 3, None],
                         ids=["object", "string", "number", "null"])
def test_WEB_327_triggers_that_is_not_a_list_is_refused_naming_it(ui, triggers):
    """WEB-327: `triggers` is not a list: the server refuses to save the role, naming the setting,
    and roles.json is left as it was."""
    before = saved_well_formed(ui)
    refused = put_role(ui, {"label": "Coder", "triggers": triggers})
    said = refused.read().decode()
    assert refused.status == 400, f"WEB-327: saved triggers {triggers!r}: {refused.status} {said[:300]}"
    assert "triggers" in said, f"WEB-327: the refusal names no setting `triggers`: {said[:300]}"
    assert roles_json(ui).read_text() == before


BAD = {
    "not-an-object": "github.pr.ci-passed",
    "a-list": ["github.pr.ci-passed", "m"],
    "null": None,
    "no-message": {"event": "github.pr.ci-passed"},
    "no-event": {"message": "m"},
    "empty-event": {"event": "", "message": "m"},
    "empty-message": {"event": "github.pr.ci-passed", "message": ""},
    "event-not-a-string": {"event": 7, "message": "m"},
    "message-not-a-string": {"event": "github.pr.ci-passed", "message": ["m"]},
    "an-extra-key": {"event": "github.pr.ci-passed", "message": "m", "branch": "main"},
}


@pytest.mark.parametrize("bad", list(BAD.values()), ids=list(BAD))
def test_WEB_327_a_malformed_entry_is_refused_naming_the_setting_and_its_index(ui, bad):
    """WEB-327: entries 1 and 3 of `triggers` (0 and 2 well-formed) are not objects holding exactly a
    non-empty string event and a non-empty string message: the server refuses to save the role,
    naming the setting and the index of each entry at fault (1 and 3), and roles.json is left as it was."""
    before = saved_well_formed(ui)
    triggers = [GOOD[0], bad, GOOD[1], bad]
    refused = put_role(ui, {"label": "Coder", "triggers": triggers})
    said = refused.read().decode()
    assert refused.status == 400, f"WEB-327: saved triggers {triggers!r}: {refused.status} {said[:300]}"
    assert "triggers" in said, f"WEB-327: the refusal names no setting `triggers`: {said[:300]}"
    for index in ("1", "3"):
        assert re.search(rf"(?<![\d.]){index}(?![\d.])", said), f"WEB-327: the refusal names no index {index}: {said[:300]}"
    assert roles_json(ui).read_text() == before
