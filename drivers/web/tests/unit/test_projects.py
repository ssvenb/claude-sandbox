"""drivers/web/domain/projects.py: the projects, their files and their plugins' settings."""
import json
from types import SimpleNamespace

import pytest
from domain import errors, projects, state

from interfaces.agent.host import agents as agent_interface
from interfaces.driver.host import catalog
from interfaces.driver.host import config as project_config
from interfaces.plugin.host import plugins as plugin_interface
from support.standins import A_PLUGIN, PLUGINS


def test_the_projects_are_the_files_in_their_directory(tmp_path, monkeypatch):
    listing = tmp_path / "projects"
    monkeypatch.setenv("SANDBOX_SETTINGS_DIR", str(tmp_path))
    assert projects.projects() == []
    listing.mkdir()
    for name in ("beta", "alpha"):
        (listing / f"{name}.json").write_text("{}")
    (listing / ".alpha.json.x1").write_text("")  # a save in progress
    (listing / "notes.txt").write_text("")
    assert projects.projects() == ["alpha", "beta"]


@pytest.fixture
def shipped(tmp_path, monkeypatch):
    """A sandbox shipping a kernel, one agent and two plugins (one manifest broken), and a projects directory."""
    def put(path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data if isinstance(data, str) else json.dumps(data))
    put(tmp_path / "kernel.json", {"description": "The sandbox.", "sections": [{"key": "agent", "title": "Agent"}],
                                   "settings": [{"key": "agent", "type": "enum", "choices": ["an-agent"], "section": "agent"}]})
    put(tmp_path / "agents/an-agent/agent.json", {"description": "An agent.", "title": "An Agent", "section": "agents", "takes": ["effort", 1],
                                                "settings": [{"key": "effort", "type": "enum", "choices": ["low", "high"], "section": "agent"}]})
    put(tmp_path / "agents/an-agent/chat.mjs", "")  # a chat bridge: offered here (WEB-134)
    put(tmp_path / "agents/broken/agent.json", "{")
    put(tmp_path / "plugins/kvm/plugin.json", {"description": "VMs.", "title": "Virtual machines", "scope": "project",
                                               "settings": [{"key": "briefing", "type": "text"}, {"key": "cpus", "type": "integer", "scope": "role"}, "odd"]})
    put(tmp_path / "plugins/gh/plugin.json", {"defaultEnabled": True, "requiredAgent": "an-agent",  # no such key any more: not handed on
                                              "events": {"pulls": ["gh.pr.merged", "", 3], "broken": "gh.x"},  # PLG-68, what is no name left out
                                              "settings": [{"key": "auth", "type": "auth", "auth": "github-app", "fills": {}}]})
    put(tmp_path / "plugins/list/plugin.json", [])
    # What the sandbox ships, as the driver interface's catalog finds it.
    monkeypatch.setattr(project_config, "KERNEL", tmp_path / "kernel.json")
    monkeypatch.setattr(agent_interface, "ROOT", tmp_path / "agents")
    monkeypatch.setattr(plugin_interface, "ROOT", tmp_path / "plugins")
    monkeypatch.setenv("SANDBOX_SETTINGS_DIR", str(tmp_path))  # auth.json, projects/, settings.json (SET-31)
    put(tmp_path / "settings.json", {"groups": ["work", "home"]})
    (tmp_path / "projects").mkdir()
    return tmp_path


def test_every_shipped_manifest_is_offered_with_its_settings(shipped):
    # The sandbox's sections, and where each owner puts its settings (ARCHITECTURE.md, "Declaring settings").
    assert projects.kernel_manifest(projects.known()) == {"description": "The sandbox.", "sections": [{"key": "agent", "title": "Agent"}],
                                          "settings": [{"key": "agent", "type": "enum", "choices": ["an-agent"], "section": "agent", "scope": "project"}]}
    [agent] = projects.agent_manifests(projects.known())
    *settings, profiles = agent.pop("settings")
    assert agent == {"name": "an-agent", "description": "An agent.", "title": "An Agent", "section": "agents", "takes": ["effort"]}
    assert settings == [{"key": "effort", "type": "enum", "choices": ["low", "high"], "section": "agent", "scope": "project"}]
    assert (profiles["key"], profiles["scope"]) == ("profiles", "system")  # its profiles, this machine's (SET-45)
    gh, kvm = projects.plugin_manifests(projects.known())
    # Each setting says the file it is made in: its own scope, else its manifest's (scopes.py).
    assert kvm == {"name": "kvm", "description": "VMs.", "scope": "project", "enabledBy": "switch", "title": "Virtual machines", "requiredAgent": None,
                   "events": {}, "settings": [{"key": "briefing", "type": "text", "scope": "project"},
                                                                {"key": "cpus", "type": "integer", "scope": "role"}]}
    assert (gh["name"], gh["description"], gh["scope"], gh.get("defaultEnabled"), gh["requiredAgent"]) == ("gh", "", "project", None, "an-agent")
    assert gh["events"] == {"pulls": ["gh.pr.merged"]}  # the event names it declares, which a role's triggers are offered (WEB-326)


def test_an_agent_without_a_chat_bridge_is_no_choice_of_a_groups_agent(shipped):
    """WEB-134: termonly has no chat.mjs: run.sh runs it in a terminal; the page does not offer it."""
    (shipped / "agents/termonly").mkdir()
    (shipped / "agents/termonly/agent.json").write_text("{}")
    assert catalog.chats() == {"an-agent"}
    [agent] = projects.kernel_manifest(projects.known())["settings"]
    assert agent["choices"] == ["an-agent"]


def test_without_a_kernel_the_manifests_are_still_offered(shipped):
    (shipped / "kernel.json").unlink()
    assert projects.kernel_manifest(projects.known()) == {"description": "", "sections": [], "settings": []}
    assert [p["name"] for p in projects.plugin_manifests(projects.known())] == ["gh", "kvm"]


def test_an_auth_setting_is_offered_as_the_names_of_the_authentications_of_its_type(shipped):
    (shipped / "auth.json").write_text(json.dumps({"b": {"type": "github-app"}, "a": {"type": "github-app"}, "k": {"type": "api-key"}}))
    (shipped / "auth.json").chmod(0o600)
    gh = projects.plugin_manifests(projects.known())[0]
    assert gh["settings"] == [{"key": "auth", "type": "enum", "choices": ["a", "b"], "authTypes": ["github-app"], "description": "", "scope": "project"}]
    (shipped / "auth.json").chmod(0o644)  # refused by run.sh: the page says why
    assert "readable by you alone" in projects.plugin_manifests(projects.known())[0]["settings"][0]["description"]


@pytest.mark.parametrize("config, error", [
    ([], "is a JSON object"),
    # A key its plugin no longer declares that the sandbox does: named with where it is now.
    ({"plugins": []}, ".plugins must be an object"),
    ({"plugins": {"kvm": "on"}}, r'.plugins\["kvm"\] must be an object'),
    ({"plugins": {"kvm": {"enabled": "maybe"}}}, "enabled must be true or false"),
    ({"agents": []}, ".agents must be an object of objects"),
    ({"agents": {"an-agent": "high"}}, ".agents must be an object of objects"),
    ({"agent": "codex"}, ".agent is not a valid enum"),
    ({"agents": {"an-agent": {"effort": "huge"}}}, r'.agents\["an-agent"\].effort is not a valid enum'),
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


@pytest.mark.parametrize("value", ["false", 0])
def test_a_plugins_switch_that_is_not_true_or_false_is_refused_before_it_is_saved(shipped, value):
    """By the manifest the plugin ships, naming the setting."""
    (shipped / "plugins" / A_PLUGIN).mkdir()
    (shipped / "plugins" / A_PLUGIN / "plugin.json").write_text((PLUGINS / A_PLUGIN / "plugin.json").read_text())
    with pytest.raises(ValueError, match=rf'^\.plugins\["{A_PLUGIN}"\]\.careful is not a valid boolean'):
        projects.write_config("p", {"group": "work", "plugins": {A_PLUGIN: {"careful": value}}})
    assert not (shipped / "projects/p.json").exists()
    projects.write_config("p", {"group": "work", "plugins": {A_PLUGIN: {"careful": False}}})


def test_a_configuration_is_saved_with_whatever_else_it_holds(shipped):
    config = {"group": "home", "agent": "an-agent", "agents": {"an-agent": {"effort": "high"}, "other": {"x": 1}},
              "plugins": {"kvm": {"enabled": True, "briefing": ["a"]}, "unknown": {"enabled": 0}}, "mine": [1]}
    projects.write_config("p", config)
    got = projects.read_config("p")
    assert (got["file"], got["exists"], got["config"]) == (str(shipped / "projects/p.json"), True, config)
    assert [a["name"] for a in got["agents"]] == ["an-agent"] and len(got["plugins"]) == 2 and got["kernel"]["settings"]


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
        {"group": "work", "repo": "https://github.com/o/new"}, {"group": "home"}, {"group": "work"}]  # WEB-293: no plugin switched on
    with pytest.raises(errors.Conflict):
        projects.add_project("new", "https://github.com/o/r", "work")


U = "https://github.com/o/r"


@pytest.mark.parametrize("name, repo, group", [("../x", U, "work"), (".x", U, "work"), ("-x", U, "work"), ("", U, "work"),
                                               ("x y", U, "work"), ("x", 1, "work"), ("x", "/r", "work"), ("x", "~/code/x", "work"),
                                               ("x", U, "play"), ("x", U, None)])
def test_a_project_without_a_plain_name_a_repo_or_a_group_there_is_is_not_added(shipped, name, repo, group):
    with pytest.raises(ValueError):
        projects.add_project(name, repo, group)
    assert projects.projects() == []


def test_a_project_is_deleted_with_what_its_plugins_said_unless_it_has_sessions(shipped, monkeypatch):
    projects.add_project("p", None, "work")
    monkeypatch.setattr(state, "described", {"p": {}, "q": {}})
    monkeypatch.setattr(state, "sessions", {"s": SimpleNamespace(project="p")})
    with pytest.raises(errors.Conflict, match="still has sessions"):
        projects.delete_project("p")
    state.sessions.clear()
    projects.delete_project("p")
    assert projects.projects() == [] and state.described == {"q": {}}
    with pytest.raises(errors.NotFound):
        projects.delete_project("p")


def test_any_role_there_is_may_be_taken(shipped, monkeypatch):
    assert projects.session_role("") == ""  # no roles yet: none
    (shipped / "roles.json").write_text(json.dumps({"reviewer": {}, "coder": {}}))
    assert projects.session_role("") == "reviewer" and projects.session_role("coder") == "coder"
    with pytest.raises(ValueError, match="No role 'ghost'"):
        projects.session_role("ghost")
    assert projects.session_role("ghost", resumed=True) == "ghost"  # a resumed run keeps its own


def test_an_agents_lists_that_suggest_say_where_from(shipped):
    put = {"settings": [{"key": "mcp", "type": "object", "fields": [
        {"key": "servers", "type": "list", "items": {"type": "string", "suggest": "servers"}}]},
        {"key": "plain", "type": "list"}]}
    (shipped / "agents/an-agent/agent.json").write_text(json.dumps(put))
    mcp, plain, _profiles = projects.agent_manifests(projects.known())[0]["settings"]
    assert mcp["fields"][0]["items"] == {"type": "string", "suggest": "servers", "suggestFrom": "/api/agents/an-agent/suggestions"}
    assert plain == {"key": "plain", "type": "list", "scope": "project"}
