"""Acceptance tests: REQUIREMENTS.md › Web UI, the server's part of a role orchestrating a project
group and of a new project (issue #438), through the server's HTTP API:

- WEB-282 (with ORC-219): the server answers which project groups a role orchestrates
  (`RoleInfo.orchestrates`, in /api/state's `roles`) from the role's own
  `groupSettings.<group>.orchestrates`, a setting of the sandbox's own, not from a plugin's switch;
- WEB-275 (with ORC-219): a role saved with `groupSettings.<group>.orchestrates` keeps it;
- WEB-284 (with CFG-04): a project added (POST /api/projects, the Projects sheet's) gets its repo as
  the project file's own `repo`, and no plugin switched on.
"""
import json

import pytest

URL = "https://github.com/o/gadget.git"


def home(ui):
    return ui.tmp / ".config/claude-sandbox"


def roles_info(ui):
    got = ui("/api/state")
    body = got.read().decode()
    assert got.status == 200, f"/api/state answered {got.status}: {body[:300]}"
    return {r["name"]: r.get("orchestrates") for r in json.loads(body)["roles"]}


def test_WEB_282_ORC_219_a_role_orchestrates_the_groups_its_orchestrates_setting_names(ui):
    """WEB-282, ORC-219: groups work and home; lead sets `orchestrates: true` for work (and nothing of
    the orchestrator plugin), `false` for home; coder sets nothing: /api/state's roles say lead
    orchestrates work alone, coder none."""
    (home(ui) / "settings.json").write_text(json.dumps({"groups": ["work", "home"]}))
    (home(ui) / "groups/home.json").write_text("{}")
    (home(ui) / "roles.json").write_text(json.dumps({
        "lead": {"groupSettings": {"work": {"orchestrates": True}, "home": {"orchestrates": False}}},
        "coder": {}}))
    assert roles_info(ui) == {"lead": ["work"], "coder": []}


def test_WEB_282_ORC_219_the_orchestrator_plugins_switch_alone_does_not_make_a_role_orchestrate(ui):
    """WEB-282, ORC-219: helper has the orchestrator plugin switched on for work but no `orchestrates`:
    the server answers that it orchestrates no group (the plugin's switch is not the role's setting)."""
    (home(ui) / "roles.json").write_text(json.dumps({
        "helper": {"groupSettings": {"work": {"plugins": {"orchestrator": {"enabled": True}}}}}}))
    assert roles_info(ui) == {"helper": []}, \
        "a role with only the orchestrator plugin switched on is answered as orchestrating the group"


@pytest.mark.parametrize("value", [True, False])
def test_WEB_275_ORC_219_a_role_saved_with_orchestrates_keeps_it(ui, value):
    """WEB-275, ORC-219: saving role lead (PUT /api/roles/lead, as the role form saves it) with
    `groupSettings.work.orchestrates` true or false is accepted and written to roles.json as given."""
    role = {"groupSettings": {"work": {"orchestrates": value}}}
    got = ui("/api/roles/lead", json.dumps(role).encode(), "PUT")
    said = got.read().decode()
    assert got.status == 200, f"saving groupSettings.work.orchestrates={value} was refused: {got.status} {said[:300]}"
    assert json.loads((home(ui) / "roles.json").read_text())["lead"] == role


def test_WEB_284_CFG_04_a_project_added_gets_its_repo_as_the_project_files_own_repo(ui):
    """WEB-284, CFG-04: adding project gadget of group work with a repo writes projects/gadget.json
    with the repo at its top level (`repo`), and no plugin's section (git-workspace's included):
    no plugin is switched on by it."""
    got = ui("/api/projects", json.dumps({"name": "gadget", "repo": URL, "group": "work"}).encode(), "POST")
    said = got.read().decode()
    assert got.status == 201, f"adding project gadget was refused: {got.status} {said[:300]}"
    written = json.loads((home(ui) / "projects/gadget.json").read_text())
    assert written.get("repo") == URL, f"the repo is not the project file's own `repo`: {written}"
    assert written.get("group") == "work"
    assert not written.get("plugins"), f"adding a project wrote plugin settings (switched a plugin on): {written}"
