"""src/server/domain/roles.py: the roles a project names, and this machine's settings."""
import json

import pytest
from domain import errors, roles
from infra import paths


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A sandbox declaring one role-scoped plugin and one system-scoped one, and its files' places."""
    def put(path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))
    put(tmp_path / "kernel.json", {"settings": []})
    put(tmp_path / "plugins/tokens/plugin.json", {"scope": "role", "settings": [{"key": "access", "type": "enum", "choices": ["read", "write"]}]})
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
    roles.write_role("coder", {"label": "Coder", "plugins": {"tokens": {"access": "write"}}})
    roles.write_role("reader", {"plugins": {"tokens": {"access": "read"}}})
    got = roles.read_roles()
    assert got["exists"] and got["file"].endswith("roles.json")
    assert got["config"] == {"coder": {"label": "Coder", "plugins": {"tokens": {"access": "write"}}},
                             "reader": {"plugins": {"tokens": {"access": "read"}}}}
    assert [p["scope"] for p in got["plugins"]] == ["system", "role"]  # each says which file it is made in
    roles.delete_role("reader", [])
    assert list(roles.read_roles()["config"]) == ["coder"]


@pytest.mark.parametrize("name, role, error", [
    (".x", {}, "a role's name is"),
    ("coder", {"plugins": {"certs": {"dir": "/c"}}}, r'.plugins\["certs"\].dir belongs in the sandbox\'s settings'),
    ("coder", {"plugins": {"tokens": {"access": "all"}}}, "is not a valid enum"),
])
def test_a_role_is_checked_before_it_is_written(home, name, role, error):
    with pytest.raises(ValueError, match=error):
        roles.write_role(name, role)
    assert not (home / "roles.json").exists()


def test_a_role_a_project_names_is_not_deleted(home):
    roles.write_role("coder", {})
    (home / "projects/app.json").write_text(json.dumps({"roles": ["coder"]}))
    with pytest.raises(errors.Conflict, match="still a role of app"):
        roles.delete_role("coder", ["app"])
    with pytest.raises(errors.NotFound):
        roles.delete_role("ghost", ["app"])


def test_a_projects_roles_are_told_in_its_order_with_what_the_page_shows(home):
    assert roles.about("app") == []  # no file of roles yet
    roles.write_role("coder", {"label": "Coder", "description": "Codes.", "briefing": "secret-ish"})
    roles.write_role("reviewer", {})
    (home / "projects/app.json").write_text(json.dumps({"roles": ["reviewer", "gone", "coder"]}))
    assert roles.about("app") == [{"name": "reviewer"}, {"name": "coder", "label": "Coder", "description": "Codes."}]


def test_the_machines_settings_hold_only_its_keys(home):
    roles.write_system({"plugins": {"certs": {"dir": "/c"}}})
    assert roles.read_system()["config"] == {"plugins": {"certs": {"dir": "/c"}}}
    with pytest.raises(ValueError, match="belongs in a role"):
        roles.write_system({"plugins": {"tokens": {"access": "read"}}})
