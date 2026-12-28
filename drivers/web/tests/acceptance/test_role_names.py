"""Acceptance tests: REQUIREMENTS.md › Web UI › Settings form, the server's part of a role's name in
a setting: WEB-185 (a setting of type `role`, or a list setting of roles, naming a role roles.json does
not hold is refused on save, naming the role) and WEB-279 (deleting a role another role still names
goes through, leaving that other role's settings as they are). Through the server's HTTP API, as the
settings form and its JSON view save (PUT /api/roles/<name>, PUT /api/settings) and the Roles sheet
deletes (DELETE /api/roles/<name>). The list of roles: the plugin `picky`'s `roles` (a
role's, per project group), and its setting of type `role`: `runsAs` (this machine's)."""
import json

import pytest

from acceptance.entered import Kept


PICKY = {"name": "picky", "title": "Picky", "description": "Has settings of roles.", "scope": "role", "priority": 50, "settings": [
    {"key": "roles", "scope": "role", "type": "list", "items": {"type": "role"}, "label": "Roles it may start"}, {"key": "runsAs", "scope": "system", "type": "role", "label": "Runs as"}]}


@pytest.fixture
def ui(ui):  # noqa: F811
    """The shared one, with the plugin PICKY in its checkout."""
    folder = ui.root / "plugins/picky"
    folder.mkdir()
    (folder / "plugin.json").write_text(json.dumps(PICKY))
    return ui


def roles_file(ui):
    return Kept(ui.tmp) / "roles.json"


def lead(*names):
    """Role lead: an orchestrator of group work that may start `names`."""
    return {"groupSettings": {"work": {"plugins": {"picky": {"enabled": True, "roles": list(names)}}}}}


def put_role(ui, name, role):
    got = ui(f"/api/roles/{name}", json.dumps(role).encode(), "PUT")
    return got.status, got.read().decode()


@pytest.mark.parametrize("names", [["ghost"], ["coder", "ghost"]], ids=["only-a-gone-role", "beside-a-role-there"])
def test_WEB_185_a_list_of_roles_naming_a_role_roles_json_does_not_hold_is_refused_naming_it(ui, names):
    """WEB-185: role lead's orchestrator may start `ghost`, a role roles.json does not hold: saving
    lead is refused, naming ghost, and roles.json is left as it was."""
    roles_file(ui).write_text(json.dumps({"coder": {}}))
    before = roles_file(ui).read_text()
    status, said = put_role(ui, "lead", lead(*names))
    assert status == 400, f"saved a list of roles naming the role ghost, which roles.json does not hold: {status} {said[:300]}"
    assert "ghost" in said, said[:300]
    assert roles_file(ui).read_text() == before


def test_WEB_185_a_list_of_roles_roles_json_holds_is_saved(ui):
    """WEB-185 (its other side): every role the list names is in roles.json: saved as it is."""
    roles_file(ui).write_text(json.dumps({"coder": {}, "reviewer": {}}))
    status, said = put_role(ui, "lead", lead("coder", "reviewer"))
    assert status == 200, said
    assert json.loads(roles_file(ui).read_text())["lead"] == lead("coder", "reviewer")


def test_WEB_185_a_role_setting_naming_a_role_roles_json_does_not_hold_is_refused_naming_it(ui):
    """WEB-185: this machine's settings name `ghost` as the role something runs as (picky's
    runsAs, of type role): saving them is refused, naming ghost, settings.json left as it was."""
    machine = Kept(ui.tmp) / "settings.json"
    before = machine.read_text()
    got = ui("/api/settings", json.dumps({**json.loads(before), "plugins": {"picky": {"runsAs": "ghost"}}}).encode(), "PUT")
    said = got.read().decode()
    assert got.status == 400, said[:300]
    assert "ghost" in said, said[:300]
    assert machine.read_text() == before


def test_WEB_279_a_role_another_role_names_is_deleted_and_the_other_left_as_it_is(ui):
    """WEB-279: lead's orchestrator may start coder and reviewer; deleting reviewer goes through,
    and lead's settings still name it, as they were."""
    roles_file(ui).write_text(json.dumps({"lead": lead("coder", "reviewer"), "coder": {}, "reviewer": {}}))
    got = ui("/api/roles/reviewer", method="DELETE")
    assert got.status == 200, got.read().decode()
    roles = json.loads(roles_file(ui).read_text())
    assert "reviewer" not in roles
    assert roles["lead"] == lead("coder", "reviewer")


def test_WEB_279_WEB_185_the_other_role_is_refused_until_the_deleted_role_is_taken_out(ui):
    """WEB-279 (with WEB-185): reviewer deleted, lead saved as it is (still naming reviewer) is
    refused, naming reviewer; once reviewer is taken out of its list, lead is saved."""
    roles_file(ui).write_text(json.dumps({"lead": lead("coder", "reviewer"), "coder": {}, "reviewer": {}}))
    assert ui("/api/roles/reviewer", method="DELETE").status == 200
    status, said = put_role(ui, "lead", lead("coder", "reviewer"))
    assert status == 400, f"saved lead naming reviewer, a role deleted: {status} {said[:300]}"
    assert "reviewer" in said, said[:300]
    status, said = put_role(ui, "lead", lead("coder"))
    assert status == 200, said
    assert json.loads(roles_file(ui).read_text())["lead"] == lead("coder")
