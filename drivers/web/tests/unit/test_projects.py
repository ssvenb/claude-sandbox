"""drivers/web/domain/projects.py: the projects, their files and their plugins' settings."""
import json
from types import SimpleNamespace

import pytest
from domain import errors, projects, state
from infra import paths

from interfaces.driver.host import config as project_config


def test_the_projects_are_the_files_in_their_directory(tmp_path):
    listing = tmp_path / "projects"
    listing.mkdir()
    for name in ("beta", "alpha"):
        (listing / f"{name}.json").write_text("{}")
    (listing / ".alpha.json.x1").write_text("")  # a save in progress
    (listing / "notes.txt").write_text("")
    assert projects.projects(listing) == ["alpha", "beta"]
    assert projects.projects(tmp_path / "none") == []


@pytest.fixture
def shipped(tmp_path, monkeypatch):
    """A sandbox shipping a kernel, one agent and two plugins (one manifest broken), and a projects directory."""
    def put(path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data if isinstance(data, str) else json.dumps(data))
    put(tmp_path / "kernel.json", {"description": "The sandbox.", "sections": [{"key": "agent", "title": "Agent"}],
                                   "settings": [{"key": "agent", "type": "enum", "choices": ["claude"], "section": "agent"}]})
    put(tmp_path / "agents/claude/agent.json", {"description": "Claude.", "title": "Claude Code", "section": "agents", "takes": ["effort", 1],
                                                "settings": [{"key": "effort", "type": "enum", "choices": ["low", "high"], "section": "agent"}]})
    put(tmp_path / "agents/broken/agent.json", "{")
    put(tmp_path / "plugins/kvm/plugin.json", {"description": "VMs.", "title": "Virtual machines", "scope": "project",
                                               "settings": [{"key": "briefing", "type": "text"}, {"key": "cpus", "type": "integer", "scope": "role"}, "odd"]})
    put(tmp_path / "plugins/gh/plugin.json", {"defaultEnabled": True, "requiredAgent": "claude",  # no such key any more: not handed on
                                              "settings": [{"key": "auth", "type": "auth", "auth": "github-app", "fills": {}}]})
    put(tmp_path / "plugins/list/plugin.json", [])
    put(tmp_path / "example.json", {"plugins": {"kvm": {"briefing": "VMs"}}})
    # What the sandbox ships, as the driver interface's catalog finds it.
    monkeypatch.setattr(project_config, "KERNEL", tmp_path / "kernel.json")
    monkeypatch.setenv("AGENT_ROOT", str(tmp_path / "agents"))
    monkeypatch.setenv("PLUGIN_ROOT", str(tmp_path / "plugins"))
    monkeypatch.setattr(paths, "EXAMPLE", tmp_path / "example.json")
    monkeypatch.setenv("SANDBOX_AUTH_FILE", str(tmp_path / "auth.json"))
    monkeypatch.setenv("SANDBOX_PROJECTS_DIR", str(tmp_path / "projects"))
    monkeypatch.setenv("SANDBOX_SETTINGS_FILE", str(tmp_path / "settings.json"))
    put(tmp_path / "settings.json", {"groups": ["work", "home"]})
    (tmp_path / "projects").mkdir()
    return tmp_path


def test_every_shipped_manifest_is_offered_with_its_settings_and_example(shipped):
    # The sandbox's sections, and where each owner puts its settings (ARCHITECTURE.md, "Declaring settings").
    assert projects.kernel_manifest() == {"description": "The sandbox.", "sections": [{"key": "agent", "title": "Agent"}],
                                          "settings": [{"key": "agent", "type": "enum", "choices": ["claude"], "section": "agent", "scope": "project"}]}
    [claude] = projects.agent_manifests()
    *settings, profiles = claude.pop("settings")
    assert claude == {"name": "claude", "description": "Claude.", "title": "Claude Code", "section": "agents", "takes": ["effort"]}
    assert settings == [{"key": "effort", "type": "enum", "choices": ["low", "high"], "section": "agent", "scope": "project"}]
    assert (profiles["key"], profiles["scope"]) == ("profiles", "system")  # its profiles, this machine's (SET-45)
    gh, kvm = projects.plugin_manifests()
    # Each setting says the file it is made in: its own scope, else its manifest's (scopes.py).
    assert kvm == {"name": "kvm", "description": "VMs.", "scope": "project", "enabledBy": "switch", "title": "Virtual machines", "requiredAgent": None,
                   "example": {"briefing": "VMs"}, "settings": [{"key": "briefing", "type": "text", "scope": "project"},
                                                                {"key": "cpus", "type": "integer", "scope": "role"}]}
    assert (gh["name"], gh["description"], gh["scope"], gh.get("defaultEnabled"), gh["requiredAgent"], gh["example"]) == ("gh", "", "project", None, "claude", None)


def test_without_an_example_or_a_kernel_the_manifests_are_still_offered(shipped):
    (shipped / "example.json").write_text("{")
    (shipped / "kernel.json").unlink()
    assert projects.kernel_manifest() == {"description": "", "sections": [], "settings": []}
    assert [p["example"] for p in projects.plugin_manifests()] == [None, None]


def test_an_auth_setting_is_offered_as_the_names_of_the_authentications_of_its_type(shipped):
    (shipped / "auth.json").write_text(json.dumps({"b": {"type": "github-app"}, "a": {"type": "github-app"}, "k": {"type": "api-key"}}))
    (shipped / "auth.json").chmod(0o600)
    gh = projects.plugin_manifests()[0]
    assert gh["settings"] == [{"key": "auth", "type": "enum", "choices": ["a", "b"], "authTypes": ["github-app"], "description": "", "scope": "project"}]
    (shipped / "auth.json").chmod(0o644)  # refused by run.sh: the page says why
    assert "readable by you alone" in projects.plugin_manifests()[0]["settings"][0]["description"]


def test_an_auth_setting_without_an_authentication_of_its_type_says_so():
    spec = {"key": "k", "type": "auth", "auth": ["api-key", "claude-token"], "description": "The key."}
    got = projects.offered(spec, {"x": {"type": "github-app"}})
    assert got["choices"] == [] and got["authTypes"] == ["api-key", "claude-token"]
    assert got["description"].startswith("The key. None of type api-key or claude-token in ")


def test_an_auth_setting_inside_a_list_or_an_object_is_offered_too():
    auth = {"key": "a", "type": "auth", "auth": "api-key"}
    entries = {"k": {"type": "api-key"}}
    assert projects.offered({"type": "list", "items": auth}, entries)["items"]["choices"] == ["k"]
    assert projects.offered({"type": "object", "fields": [auth]}, entries)["fields"][0]["choices"] == ["k"]
    assert projects.offered({"type": "string"}, entries) == {"type": "string"}


@pytest.mark.parametrize("spec, value", [
    ({"type": "boolean"}, True),
    ({}, "x"),
    ({"type": "path"}, "/a"),
    ({"type": "string", "pattern": "[a-z]+"}, "abc"),
    ({"type": "text"}, "x"),
    ({"type": "text"}, ["a", "b"]),
    ({"type": "integer", "min": 1, "max": 3}, 3),
    ({"type": "integer"}, -5),
    ({"type": "enum", "choices": ["a", 1]}, 1),
    ({"type": "list"}, ["a"]),
    ({"type": "list", "items": {"type": "integer"}}, [1, 2]),
    ({"type": "map"}, {"A": "x", "B": 1, "C": 1.5}),
    ({"type": "map", "choices": ["read", "write"]}, {"contents": "write", "pages": "read"}),
    ({"type": "list", "items": {"type": "role"}}, ["coder", "re.viewer"]),
    ({"type": "json"}, [{"x": None}]),
    ({"type": "object", "fields": [{"key": "a", "required": True}]}, {"a": "x", "other": 1}),
    ({"type": "object", "fields": [{"key": "kind", "default": "a"}, {"key": "b", "required": True, "when": {"kind": ["b"]}}]}, {}),
    ({"type": "enum", "choices": ["k"], "authTypes": ["api-key"]}, "k"),
])
def test_a_setting_of_its_declared_type_is_taken(spec, value):
    projects.check_setting(spec, value, ".s")


@pytest.mark.parametrize("spec, value, error", [
    ({}, None, ".s must not be null"),
    ({"type": "boolean"}, 1, ".s is not a valid boolean"),
    ({}, 1, ".s is not a valid string"),
    ({"type": "string", "pattern": "[a-z]+"}, "abc1", "not a valid string"),
    ({"type": "text"}, ["a", 1], "not a valid text"),
    ({"type": "integer"}, True, "not a valid integer"),
    ({"type": "integer"}, "1", "not a valid integer"),
    ({"type": "integer", "min": 1, "max": 3}, 4, "not a valid integer"),
    ({"type": "integer", "min": 1}, 0, "not a valid integer"),
    ({"type": "enum", "choices": ["a", "b"]}, "c", r"not a valid enum \(one of a, b\)"),
    ({"type": "list"}, "a", ".s must be a list"),
    ({"type": "list", "items": {"type": "integer"}}, [1, "2"], r".s\[1\] is not a valid integer"),
    ({"type": "map"}, {"A": True}, "not a valid map"),
    ({"type": "map"}, {"A": [1]}, "not a valid map"),
    ({"type": "map"}, [], "not a valid map"),
    ({"type": "map", "choices": ["read", "write"]}, {"contents": "admin"}, r"not a valid map \(each value one of read, write\)"),
    ({"type": "map", "keys": ["contents"]}, {"contents": "read", "nope": "read"}, r"\.s: no such key: nope"),
    ({"type": "role"}, "-x", "not a valid role"),
    ({"type": "role"}, 1, "not a valid role"),
    ({"type": "object"}, [], ".s must be an object"),
    ({"type": "object", "fields": [{"key": "a", "required": True}]}, {}, ".s.a is required"),
    ({"type": "object", "fields": [{"key": "a", "type": "integer"}]}, {"a": "x"}, ".s.a is not a valid integer"),
    ({"type": "enum", "choices": [], "authTypes": ["api-key"]}, "k", "no api-key called 'k' in .* \\(there: none\\)"),
])
def test_a_setting_not_of_its_declared_type_is_refused_saying_where(spec, value, error):
    with pytest.raises(ValueError, match=error):
        projects.check_setting(spec, value, ".s")


@pytest.mark.parametrize("field, siblings, applies", [
    ({"key": "b"}, {}, True),
    ({"key": "b", "when": {"kind": ["x"]}}, {"kind": "x"}, True),
    ({"key": "b", "when": {"kind": ["x"]}}, {"kind": "y"}, False),
    ({"key": "b", "when": {"kind": ["d"]}}, {}, True),  # the sibling's default
    ({"key": "b", "when": {"other": ["x"]}}, {}, False),
])
def test_a_field_applies_when_its_siblings_have_the_values_it_names(field, siblings, applies):
    assert projects.shown(field, siblings, [{"key": "kind", "default": "d"}, field]) is applies


@pytest.mark.parametrize("config, error", [
    ([], "must be a JSON object"),
    # A key its plugin no longer declares that the sandbox does: named with where it is now.
    ({"plugins": []}, ".plugins must be an object"),
    ({"plugins": {"kvm": "on"}}, r'.plugins\["kvm"\] must be an object'),
    ({"plugins": {"kvm": {"enabled": "maybe"}}}, "enabled must be true or false"),
    ({"agents": []}, ".agents must be an object of objects"),
    ({"agents": {"claude": "high"}}, ".agents must be an object of objects"),
    ({"agent": "codex"}, ".agent is not a valid enum"),
    ({"agents": {"claude": {"effort": "huge"}}}, r'.agents\["claude"\].effort is not a valid enum'),
    ({"plugins": {"kvm": {"briefing": 1}}}, r'.plugins\["kvm"\].briefing is not a valid text'),
    ({"plugins": {"kvm": {"cpus": 2}}}, r'.plugins\["kvm"\].cpus belongs in a role'),  # a key of another file
    ({"label": "Coder"}, ".label belongs in a role"),
    ({"groups": ["work"]}, ".groups belongs in the sandbox's settings"),
    ({"group": None}, r".group must name one of the project groups \(work, home: made in the sandbox's settings\), not None"),
    ({"group": "play"}, "not 'play'"),
])
def test_a_configuration_run_sh_would_refuse_is_refused_before_it_is_saved(shipped, config, error):
    config = {"group": "work", **config} if isinstance(config, dict) else config
    with pytest.raises(ValueError, match=error):
        projects.write_config("p", config)
    assert not (shipped / "projects/p.json").exists()


@pytest.mark.parametrize("key", ["run", "agentHome"])
@pytest.mark.parametrize("value", ["yes", "false", "true", 0, 1])
def test_a_dev_server_switch_that_is_not_true_or_false_is_refused_before_it_is_saved(shipped, key, value):
    """DEV-94 (`run`), DEV-95 (`agentHome`): by the manifest dev-server ships (both booleans), naming the setting."""
    (shipped / "plugins/dev-server").mkdir()
    (shipped / "plugins/dev-server/plugin.json").write_text((paths.ROOT / "plugins/dev-server/plugin.json").read_text())
    with pytest.raises(ValueError, match=rf'^\.plugins\["dev-server"\]\.{key} is not a valid boolean'):
        projects.write_config("p", {"group": "work", "plugins": {"dev-server": {key: value}}})
    assert not (shipped / "projects/p.json").exists()
    projects.write_config("p", {"group": "work", "plugins": {"dev-server": {key: False}}})  # DEV-93's switch, DEV-66's off


def test_a_configuration_is_saved_with_whatever_else_it_holds(shipped):
    config = {"group": "home", "agent": "claude", "agents": {"claude": {"effort": "high"}, "other": {"x": 1}},
              "plugins": {"kvm": {"enabled": True, "briefing": ["a"]}, "unknown": {"enabled": 0}}, "mine": [1]}
    projects.write_config("p", config)
    got = projects.read_config("p")
    assert (got["file"], got["exists"], got["config"]) == (str(shipped / "projects/p.json"), True, config)
    assert [a["name"] for a in got["agents"]] == ["claude"] and len(got["plugins"]) == 2 and got["kernel"]["settings"]


def test_a_project_without_its_file_holds_nothing_and_one_not_json_is_left_to_be_fixed_by_hand(shipped):
    got = projects.read_config("none")
    assert (got["exists"], got["config"]) == (False, {})
    for text, error in (("{not json", "not valid JSON"), ("[]", "must hold a JSON object")):
        (shipped / "projects/p.json").write_text(text)
        with pytest.raises(ValueError, match=error):
            projects.read_config("p")


def test_a_project_is_added_naming_its_group_and_its_repo_or_none(shipped):
    projects.add_project("new", "https://github.com/o/new", "work")
    projects.add_project("scratch", " ", "home")
    projects.add_project("bare", None, "work")
    assert [json.loads((shipped / f"projects/{n}.json").read_text()) for n in ("new", "scratch", "bare")] == [
        {"group": "work", "plugins": {"git-workspace": {"repo": "https://github.com/o/new"}}}, {"group": "home"}, {"group": "work"}]
    with pytest.raises(errors.Conflict):
        projects.add_project("new", "https://github.com/o/r", "work")


U = "https://github.com/o/r"


@pytest.mark.parametrize("name, repo, group", [("../x", U, "work"), (".x", U, "work"), ("-x", U, "work"), ("", U, "work"),
                                               (1, U, "work"), ("x", 1, "work"), ("x", "/r", "work"), ("x", "~/code/x", "work"),
                                               ("x", U, "play"), ("x", U, None)])
def test_a_project_without_a_plain_name_a_repo_or_a_group_there_is_is_not_added(shipped, name, repo, group):
    with pytest.raises(ValueError):
        projects.add_project(name, repo, group)
    assert projects.projects(shipped / "projects") == []


def test_a_project_is_deleted_with_what_its_plugins_said_unless_it_has_sessions(shipped, monkeypatch):
    projects.add_project("p", None, "work")
    monkeypatch.setattr(state, "described", {"p": {}, "q": {}})
    monkeypatch.setattr(state, "sessions", {"s": SimpleNamespace(project="p")})
    with pytest.raises(errors.Conflict, match="still has sessions"):
        projects.delete_project("p")
    state.sessions.clear()
    projects.delete_project("p")
    assert projects.projects(shipped / "projects") == [] and state.described == {"q": {}}
    with pytest.raises(FileNotFoundError):
        projects.delete_project("p")


def test_any_role_there_is_may_be_taken(shipped, monkeypatch):
    monkeypatch.setenv("SANDBOX_ROLES_FILE", str(shipped / "roles.json"))
    assert projects.session_role("") == ""  # no roles yet: none
    (shipped / "roles.json").write_text(json.dumps({"reviewer": {}, "coder": {}}))
    assert projects.session_role("") == "reviewer" and projects.session_role("coder") == "coder"
    with pytest.raises(ValueError, match="No role 'ghost'"):
        projects.session_role("ghost")
    assert projects.session_role("ghost", resumed=True) == "ghost"  # a resumed run keeps its own


def test_a_projects_group_is_what_its_file_names(shipped):
    projects.add_project("p", None, "work")
    assert projects.group_of("p") == "work" and projects.group_of("none") == ""
    (shipped / "projects/p.json").write_text("{")
    assert projects.group_of("p") == ""


@pytest.mark.parametrize("config, error", [
    ({"plugins": {"kvm": {"enabled": True}}}, r".plugins\[\"kvm\"\].enabled belongs in the project's file"),
    ({"group": "work"}, ".group belongs in the project's file"),
    ({"groups": "work"}, "must be a list of group names"),
])
def test_the_machines_settings_hold_only_their_own_keys(shipped, config, error):
    with pytest.raises(ValueError, match=error):
        projects.check_config(config, "system")


def test_an_agents_lists_that_suggest_say_where_from(shipped):
    put = {"settings": [{"key": "mcp", "type": "object", "fields": [
        {"key": "servers", "type": "list", "items": {"type": "string", "suggest": "servers"}}]},
        {"key": "plain", "type": "list"}]}
    (shipped / "agents/claude/agent.json").write_text(json.dumps(put))
    mcp, plain, _profiles = projects.agent_manifests()[0]["settings"]
    assert mcp["fields"][0]["items"] == {"type": "string", "suggest": "servers", "suggestFrom": "/api/agents/claude/suggestions"}
    assert plain == {"key": "plain", "type": "list", "scope": "project"}


def test_tok_57_a_maps_key_not_among_its_keys_is_refused_naming_it():
    spec = {"type": "map", "choices": ["read", "write"], "keys": ["contents", "issues"]}
    projects.check_setting(spec, {"contents": "write"}, ".s")
    with pytest.raises(ValueError, match=r"\.s: .*members"):
        projects.check_setting(spec, {"issues": "read", "members": "read"}, ".s")


def test_with_keys_makes_keys_from_the_plugins_file_in_items_and_fields(tmp_path):
    (tmp_path / "p.json").write_text(json.dumps({"names": {"contents": "Contents", "issues": "Issues"}}))
    spec = {"type": "list", "items": {"type": "object", "fields": [{"key": "m", "type": "map", "keysFrom": ["p.json", "names"]}]}}
    assert projects.with_keys(spec, tmp_path)["items"]["fields"][0]["keys"] == ["contents", "issues"]


def test_the_token_auth_manifests_permissions_take_githubs_repository_permissions_only():
    token_auth = next(p for p in projects.plugin_manifests() if p["name"] == "token-auth")
    for setting in token_auth["settings"]:
        keys = next(f for f in setting["items"]["fields"] if f["key"] == "permissions")["keys"]
        assert "contents" in keys and "pull_requests" in keys and "members" not in keys
