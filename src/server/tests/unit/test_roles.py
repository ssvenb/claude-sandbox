"""src/server/domain/roles.py: the roles every project can be started as, and this machine's settings."""
import json

import pytest
from domain import errors, roles
from infra import paths


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A sandbox declaring token-auth (its tokens what a role assigns per group) and one
    system-scoped plugin, two project groups, and its files' places."""
    def put(path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))
    put(tmp_path / "kernel.json", {"settings": []})
    put(tmp_path / "plugins/token-auth/plugin.json", {"settings": [
        {"key": "tokens", "scope": "role", "type": "list", "items": {"type": "enum", "choices": ["read", "write"]}}]})
    put(tmp_path / "settings.json", {"groups": ["work", "home"]})
    put(tmp_path / "plugins/certs/plugin.json", {"scope": "system", "settings": [{"key": "dir", "type": "path"}]})
    (tmp_path / "agents").mkdir()
    for name, where in (("KERNEL", "kernel.json"), ("AGENTS", "agents"), ("PLUGINS", "plugins"), ("EXAMPLE", "example.json")):
        monkeypatch.setattr(paths, name, tmp_path / where)
    monkeypatch.setenv("SANDBOX_AUTH_FILE", str(tmp_path / "auth.json"))
    monkeypatch.setenv("SANDBOX_PROJECTS_DIR", str(tmp_path / "projects"))
    monkeypatch.setenv("SANDBOX_ROLES_FILE", str(tmp_path / "roles.json"))
    monkeypatch.setenv("SANDBOX_SETTINGS_FILE", str(tmp_path / "settings.json"))
    (tmp_path / "projects").mkdir()
    return tmp_path


def test_roles_are_written_read_and_deleted(home):
    assert roles.read_roles()["config"] == {} and not roles.read_roles()["exists"]
    roles.write_role("coder", {"label": "Coder", "briefing": "B", "auth": {"work": ["write"], "home": ["read"]}})
    roles.write_role("reader", {"auth": {"work": ["read"]}})
    got = roles.read_roles()
    assert got["exists"] and got["file"].endswith("roles.json")
    assert got["config"] == {"coder": {"label": "Coder", "briefing": "B", "auth": {"work": ["write"], "home": ["read"]}},
                             "reader": {"auth": {"work": ["read"]}}}
    assert [p["scope"] for p in got["plugins"]] == ["system", "project"]  # each says which file it is switched in
    roles.delete_role("reader")
    assert list(roles.read_roles()["config"]) == ["coder"]
    with pytest.raises(errors.NotFound):
        roles.delete_role("ghost")


@pytest.mark.parametrize("name, role, error", [
    (".x", {}, "a role's name is"),
    ("coder", [], "must be a JSON object"),
    ("coder", {"plugins": {"certs": {"dir": "/c"}}}, "not plugins: everything else is the project's"),
    ("coder", {"agent": "claude"}, "not agent"),
    ("coder", {"briefing": 1}, ".briefing must be a string"),
    ("coder", {"auth": []}, ".auth must be an object keyed by project group"),
    ("coder", {"auth": {"play": []}}, r"no project group 'play' \(there: work, home\)"),
    ("coder", {"auth": {"work": ["all"]}}, r'\.auth\["work"\]\[0\] is not a valid enum'),
    ("coder", {"auth": {"work": "write"}}, r'\.auth\["work"\] must be a list'),
])
def test_a_role_is_checked_before_it_is_written(home, name, role, error):
    with pytest.raises(ValueError, match=error):
        roles.write_role(name, role)
    assert not (home / "roles.json").exists()


def test_every_role_is_told_in_its_order_with_what_the_page_shows(home):
    assert roles.about() == []  # no file of roles yet
    roles.write_role("reviewer", {})
    roles.write_role("coder", {"label": "Coder", "description": "Codes.", "briefing": "secret-ish"})
    assert roles.about() == [{"name": "reviewer"}, {"name": "coder", "label": "Coder", "description": "Codes."}]


def test_the_machines_settings_hold_only_its_keys(home):
    roles.write_system({"groups": ["work"], "plugins": {"certs": {"dir": "/c"}}}, [])
    assert roles.read_system()["config"] == {"groups": ["work"], "plugins": {"certs": {"dir": "/c"}}}
    with pytest.raises(ValueError, match="belongs in a role"):
        roles.write_system({"plugins": {"token-auth": {"tokens": []}}}, [])
    with pytest.raises(ValueError, match="must be a list of group names"):
        roles.write_system({"groups": ["a b"]}, [])


def test_a_group_a_project_or_a_role_is_in_is_not_removed(home):
    (home / "projects/app.json").write_text(json.dumps({"group": "work"}))
    roles.write_role("coder", {"auth": {"home": []}})
    with pytest.raises(errors.Conflict, match="still used by project app, role coder"):
        roles.write_system({"groups": []}, ["app"])
    with pytest.raises(errors.Conflict, match="still used by role coder"):
        roles.write_system({"groups": ["work"]}, ["app"])
    roles.write_system({"groups": ["work", "home", "new"]}, ["app"])
    assert roles.read_system()["config"]["groups"] == ["work", "home", "new"]


def test_the_groups_are_listed_with_their_projects_those_in_none_last(home):
    for name, group in (("api", "work"), ("blog", "home"), ("shop", "work"), ("stray", "gone")):
        (home / f"projects/{name}.json").write_text(json.dumps({"group": group}))
    assert roles.read_groups(["api", "blog", "shop", "stray"]) == [
        {"name": "work", "projects": ["api", "shop"]}, {"name": "home", "projects": ["blog"]}, {"name": "", "projects": ["stray"]}]
    assert roles.read_groups([]) == [{"name": "work", "projects": []}, {"name": "home", "projects": []}]


def test_a_group_is_added_last_and_deleted_once_nothing_is_in_it(home):
    roles.write_system({"groups": ["work"], "plugins": {"certs": {"dir": "/c"}}}, [])
    roles.add_group("home")
    assert roles.read_system()["config"] == {"groups": ["work", "home"], "plugins": {"certs": {"dir": "/c"}}}
    with pytest.raises(errors.Conflict, match="already"):
        roles.add_group("home")
    with pytest.raises(ValueError, match="a group's name is"):
        roles.add_group("a b")
    (home / "projects/api.json").write_text(json.dumps({"group": "work"}))
    with pytest.raises(errors.Conflict, match="still used by project api"):
        roles.delete_group("work", ["api"])
    roles.delete_group("home", ["api"])
    assert roles.read_system()["config"]["groups"] == ["work"]
    with pytest.raises(errors.NotFound):
        roles.delete_group("home", [])
