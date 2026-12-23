"""drivers/web/domain/roles.py: the roles every project can be started as, and this machine's settings."""
import json

import pytest
from domain import errors, roles
from infra import paths

from interfaces.agent.host import agents as agent_interface
from interfaces.driver.host import config as project_config
from interfaces.plugin.host import plugins as plugin_interface
from support.harness import REPO


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A sandbox declaring its own targetBranch and orchestrates (a role's per group), token-auth (its tokens what a role sets per group), github (the
    role Resolve runs as, this machine's), git-workspace (its
    branch prefix a project group's, its base branch the project's) and one
    system-scoped plugin, two project groups, and its files' places."""
    def put(path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))
    put(tmp_path / "kernel.json", {"settings": [{"key": "targetBranch", "scope": "role", "type": "string"},
                                                {"key": "orchestrates", "scope": "role", "type": "boolean"}]})
    put(tmp_path / "plugins/token-auth/plugin.json", {"settings": [
        {"key": "tokens", "scope": "role", "type": "list", "items": {"type": "enum", "choices": ["read", "write"]}}]})
    put(tmp_path / "plugins/github/plugin.json", {"scope": "group", "settings": [{"key": "resolveRole", "scope": "system", "type": "role"}]})
    put(tmp_path / "plugins/git-workspace/plugin.json", {"settings": [
        {"key": "branchPrefix", "scope": "group", "type": "string"}, {"key": "baseBranch", "type": "string"}]})
    put(tmp_path / "settings.json", {"groups": ["work", "home"]})
    put(tmp_path / "plugins/certs/plugin.json", {"scope": "system", "settings": [{"key": "dir", "type": "path"}]})
    put(tmp_path / "plugins/orchestrator/plugin.json", {"scope": "role", "settings": [
        {"key": "roles", "type": "list", "items": {"type": "role"}}, {"key": "lead", "type": "role"}]})
    (tmp_path / "agents").mkdir()
    monkeypatch.setattr(paths, "EXAMPLE", tmp_path / "example.json")
    # What the sandbox ships, as the driver interface's catalog finds it.
    monkeypatch.setattr(project_config, "KERNEL", tmp_path / "kernel.json")
    monkeypatch.setattr(agent_interface, "ROOT", tmp_path / "agents")
    monkeypatch.setattr(plugin_interface, "ROOT", tmp_path / "plugins")
    monkeypatch.setenv("SANDBOX_SETTINGS_DIR", str(tmp_path))  # auth.json, projects/, roles.json, settings.json, groups/ (SET-31)
    (tmp_path / "projects").mkdir()
    return tmp_path


def tokens(value):
    """A role's settings for a group: token-auth's tokens `value`."""
    return {"plugins": {"token-auth": {"tokens": value}}}


def test_roles_are_written_read_and_deleted(home):
    assert roles.read_roles()["config"] == {} and not roles.read_roles()["exists"]
    coder = {"label": "Coder", "briefing": "B",
             "groupSettings": {"work": tokens(["write"]), "home": tokens(["read"])}}
    roles.write_role("coder", coder)
    roles.write_role("reader", {"groupSettings": {"work": tokens(["read"])}})
    roles.write_role("hotfix", {"groupSettings": {"work": {"targetBranch": "release"}}})  # the sandbox's own, a role's
    assert roles.read_roles()["config"]["hotfix"] == {"groupSettings": {"work": {"targetBranch": "release"}}}
    roles.delete_role("hotfix")
    got = roles.read_roles()
    assert got["exists"] and got["file"].endswith("roles.json")
    assert got["config"] == {"coder": coder, "reader": {"groupSettings": {"work": tokens(["read"])}}}
    assert [p["scope"] for p in got["plugins"]] == ["system", "project", "group", "role", "project"]  # each says which file it is switched in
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
    ("coder", {"demo": "yes"}, r"role 'coder': \.demo must be true or false \(got: \"yes\"\)"),  # DEV-76
    ("coder", {"demo": 1}, r"role 'coder': \.demo must be true or false"),
    ("coder", {"groupSettings": {"work": {"demo": True}}}, r"holds settings only, not demo"),  # the role's, every group alike
    ("coder", {"triggers": {"event": "e", "message": "m"}}, r"\.triggers must be a list"),  # WEB-327
    ("coder", {"triggers": None}, r"\.triggers must be a list"),
    ("coder", {"triggers": [{"event": "e", "message": "m"}, {"event": ""}, "e", {"event": "e", "message": "m", "x": 1}, {"event": 1, "message": "m"}]},
     r"\.triggers: .* not so at index 1, 2, 3, 4$"),
    ("coder", {"groupSettings": {"work": {"triggers": []}}}, r"holds settings only, not triggers"),  # the role's, every group alike
    ("coder", {"groupSettings": []}, ".groupSettings must be an object keyed by project group"),
    ("coder", {"groupSettings": {"play": {}}}, r"no project group 'play' \(there: work, home\)"),
    ("coder", {"groupSettings": {"work": []}}, r'\.groupSettings\["work"\] must be an object'),
    ("coder", {"groupSettings": {"work": {"briefing": "B"}}}, r"holds settings only, not briefing"),
    ("coder", {"groupSettings": {"work": {"agent": "copilot"}}}, r"\.agent belongs in the project's file"),
    ("coder", {"groupSettings": {"work": tokens(["all"])}}, r'\.groupSettings\["work"\]: .*tokens\[0\] is not a valid enum'),
    ("coder", {"groupSettings": {"work": tokens("write")}}, r'\.groupSettings\["work"\]: .*tokens must be a list'),
    ("coder", {"groupSettings": {"work": {"plugins": {"git-workspace": {"branchPrefix": "x"}}}}},
     r"branchPrefix belongs in the project group's settings"),  # the group's, whatever the role
    ("coder", {"groupSettings": {"work": {"plugins": {"git-workspace": {"baseBranch": "x"}}}}},
     r"baseBranch belongs in the project's file"),  # the repo's, not who works on it
    ("coder", {"groupSettings": {"work": {"plugins": {"certs": {"dir": "/c"}}}}}, r"dir belongs in the sandbox's settings"),
])
def test_a_role_is_checked_before_it_is_written(home, name, role, error):
    with pytest.raises(ValueError, match=error):
        roles.write_role(name, role)
    assert not (home / "roles.json").exists()


def test_a_roles_triggers_are_written_as_they_are(home):
    """WEB-327, ORC-269: a list of {event, message}, any event name, both non-empty strings; or none."""
    triggers = [{"event": "github.pr.ci-passed", "message": "CI passed on #{number}."}, {"event": "my.own", "message": "Mine."}]
    roles.write_role("coder", {"triggers": triggers})
    roles.write_role("plain", {"triggers": []})
    assert roles.read_roles()["config"] == {"coder": {"triggers": triggers}, "plain": {"triggers": []}}


def test_default_role_is_defaultRole_only_where_it_names_a_role(home, tmp_path):
    """WEB-309, WEB-311: unset, or naming no role of roles.json: none (the first role)."""
    roles.write_role("coder", {})
    roles.write_role("reviewer", {})
    assert roles.default_role() is None
    (tmp_path / "settings.json").write_text(json.dumps({"groups": ["work"], "defaultRole": "reviewer"}))
    assert roles.default_role() == "reviewer"
    roles.delete_role("reviewer")
    assert roles.default_role() is None


def test_a_roles_demo_switch_is_written_and_read_as_it_is(home):
    """WEB-74, DEV-74: on, off, or unset (off)."""
    roles.write_role("coder", {"label": "Coder", "demo": True})
    roles.write_role("reviewer", {"demo": False})
    roles.write_role("plain", {"demo": None})
    assert roles.read_roles()["config"] == {"coder": {"label": "Coder", "demo": True}, "reviewer": {"demo": False}, "plain": {"demo": None}}


def test_every_role_is_told_in_its_order_with_what_the_page_shows(home):
    assert roles.about() == []  # no file of roles yet
    roles.write_role("reviewer", {})
    roles.write_role("coder", {"label": "Coder", "description": "Codes.", "briefing": "secret-ish"})
    assert roles.about() == [{"name": "reviewer", "orchestrates": []},
                             {"name": "coder", "label": "Coder", "description": "Codes.", "orchestrates": []}]


def test_each_role_says_which_project_groups_it_orchestrates(home):
    """ORC-222, WEB-292: the groups whose part of it sets `orchestrates`; the orchestrator plugin's switch
    alone is none."""
    roles.write_role("lead", {"groupSettings": {"work": {"orchestrates": True}, "home": {"orchestrates": False}}})
    roles.write_role("coder", {"groupSettings": {"home": {"orchestrates": True}}})
    roles.write_role("plugged", {"groupSettings": {"work": {"plugins": {"orchestrator": {"enabled": True}}}}})
    roles.write_role("plain", {})
    assert {r["name"]: r["orchestrates"] for r in roles.about()} == {"lead": ["work"], "coder": ["home"], "plugged": [], "plain": []}


def test_a_setting_of_type_role_names_a_role_there_is(home):
    """WEB-185: one roles.json lacks is refused, named, alone or in a list of roles."""
    roles.write_role("coder", {})
    roles.write_role("lead", {"groupSettings": {"work": {"plugins": {"orchestrator": {"lead": "coder", "roles": ["coder"]}}}}})
    with pytest.raises(ValueError, match=r"lead: no role 'ghost' in .*roles.json \(there: coder, lead\)"):
        roles.write_role("lead", {"groupSettings": {"work": {"plugins": {"orchestrator": {"lead": "ghost"}}}}})
    with pytest.raises(ValueError, match=r"roles\[1\]: no role 'gone' in .*roles.json \(there: coder, lead\)"):
        roles.write_role("lead", {"groupSettings": {"work": {"plugins": {"orchestrator": {"roles": ["coder", "gone"]}}}}})


def test_a_role_another_names_is_deleted_and_the_other_left_as_it_is(home):
    """WEB-279: deleting a role a list of another names goes through; that other one is refused until it is taken out."""
    lead = {"groupSettings": {"work": {"plugins": {"orchestrator": {"roles": ["coder", "reviewer"]}}}}}
    for name, role in (("coder", {}), ("reviewer", {}), ("lead", lead)):
        roles.write_role(name, role)
    roles.delete_role("reviewer")
    assert roles.read_roles()["config"]["lead"] == lead
    with pytest.raises(ValueError, match="no role 'reviewer'"):
        roles.write_role("lead", lead)


def test_the_role_resolve_runs_as_is_one_there_is(home):
    """GH-19, WEB-185: github's resolveRole, this machine's, names a role of roles.json or is refused."""
    roles.write_role("coder", {})
    roles.write_system({"groups": ["work", "home"], "plugins": {"github": {"resolveRole": "coder"}}}, [])
    assert roles.read_system()["config"]["plugins"] == {"github": {"resolveRole": "coder"}}
    with pytest.raises(ValueError, match=r'\.plugins\["github"\]\.resolveRole: no role \'ghost\' .*\(there: coder\)'):
        roles.write_system({"groups": ["work", "home"], "plugins": {"github": {"resolveRole": "ghost"}}}, [])
    assert roles.read_system()["config"]["plugins"]["github"] == {"resolveRole": "coder"}


def test_a_key_no_owner_declares_in_the_machines_settings_is_refused(home):
    """CFG-26: token-auth's old resolveRole, or a typo, is refused, naming the project file."""
    for stray in ({"token-auth": {"resolveRole": "ghost"}}, {"github": {"resolveRol": "coder"}}):
        with pytest.raises(ValueError, match=r"belongs in the project's file"):
            roles.write_system({"groups": ["work", "home"], "plugins": stray}, [])


def test_the_groups_tokens_without_a_role_are_refused_unless_of_a_roles_tokens_shape(home):
    """TOK-57, TOK-54: the group's hostTokens, checked as a role's tokens are (TOK-03, TOK-38),
    naming the entry; github's switch is the group's (GH-01)."""
    (home / "plugins/token-auth/plugin.json").write_text((REPO / "plugins/token-auth/plugin.json").read_text())
    (home / "plugins/token-auth/github-app").mkdir(exist_ok=True)  # the permissions its manifest's keysFrom reads
    (home / "plugins/token-auth/github-app/permissions.json").write_text(
        (REPO / "plugins/token-auth/github-app/permissions.json").read_text())
    (home / "plugins/github/plugin.json").write_text((REPO / "plugins/github/plugin.json").read_text())
    (home / "auth.json").write_text(json.dumps({"coder": {"type": "github-app", "appId": "1"},
                                                "data": {"type": "gcp-service-account"}}))
    (home / "auth.json").chmod(0o600)
    poll = lambda *entries: {"plugins": {"token-auth": {"hostTokens": list(entries)}, "github": {"enabled": True}}}  # noqa: E731
    roles.write_group("work", poll({"kind": "github-app", "auth": "coder", "permissions": {"issues": "read"}}))
    assert roles.read_group("work")["config"]["plugins"]["token-auth"]["hostTokens"][0]["auth"] == "coder"
    for entries, error in (
        ([{"kind": "github-app", "auth": "coder", "permissions": {"issues": "admin"}}], r'hostTokens\[0\]\.permissions is not a valid map'),
        ([{"kind": "github-app", "auth": "coder", "access": "all"}], r'hostTokens\[0\]\.access is not a valid enum'),
        ([{"kind": "github-app"}], r'hostTokens\[0\]\.auth is required'),
        ([{"kind": "github-app", "auth": "data"}], r"hostTokens\[0\]: 'data' is a gcp-service-account, not a github-app"),
        ([{"kind": "github-app", "auth": "coder"}, {"kind": "github-app", "auth": "coder"}], r"hostTokens\[1\]: a second github-app entry"),
    ):
        with pytest.raises(ValueError, match=error):
            roles.write_group("work", poll(*entries))
    with pytest.raises(ValueError, match=r'hostTokens belongs in the project group'):
        roles.write_role("coder", {"groupSettings": {"work": {"plugins": {"token-auth": {"hostTokens": []}}}}})


def test_the_machines_settings_hold_only_its_keys(home):
    roles.write_system({"groups": ["work"], "plugins": {"certs": {"dir": "/c"}}}, [])
    assert roles.read_system()["config"] == {"groups": ["work"], "plugins": {"certs": {"dir": "/c"}}}
    with pytest.raises(ValueError, match="belongs in a role"):
        roles.write_system({"plugins": {"token-auth": {"tokens": []}}}, [])
    with pytest.raises(ValueError, match="must be a list of group names"):
        roles.write_system({"groups": ["a b"]}, [])


def test_a_group_a_project_or_a_role_is_in_is_not_removed(home):
    (home / "projects/app.json").write_text(json.dumps({"group": "work"}))
    roles.write_role("coder", {"groupSettings": {"home": {}}})
    with pytest.raises(errors.Conflict, match="still used by project app, role coder"):
        roles.write_system({"groups": []}, ["app"])
    with pytest.raises(errors.Conflict, match="still used by role coder"):
        roles.write_system({"groups": ["work"]}, ["app"])
    roles.write_system({"groups": ["work", "home", "new"]}, ["app"])
    assert roles.read_system()["config"]["groups"] == ["work", "home", "new"]


def test_the_groups_are_listed_with_their_projects_those_in_none_last(home):
    for name, group in (("api", "work"), ("blog", "home"), ("shop", "work"), ("stray", "gone")):
        (home / f"projects/{name}.json").write_text(json.dumps({"group": group}))
    (home / "groups").mkdir(exist_ok=True)
    (home / "groups/home.json").write_text(json.dumps({"agent": "copilot"}))
    assert roles.read_groups(["api", "blog", "shop", "stray"]) == [
        {"name": "work", "agent": "claude", "projects": ["api", "shop"]}, {"name": "home", "agent": "copilot", "projects": ["blog"]},
        {"name": "", "projects": ["stray"]}]
    assert roles.read_groups([]) == [{"name": "work", "agent": "claude", "projects": []}, {"name": "home", "agent": "copilot", "projects": []}]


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


def test_a_groups_settings_are_read_written_and_go_with_it(home):
    assert roles.read_group("work")["config"] == {} and not roles.read_group("work")["exists"]
    roles.write_group("work", {"plugins": {"git-workspace": {"branchPrefix": "bot"}}})
    got = roles.read_group("work")
    assert got["exists"] and got["file"].endswith("groups/work.json")
    assert got["config"] == {"plugins": {"git-workspace": {"branchPrefix": "bot"}}}
    assert roles.read_group("home")["config"] == {}  # each group its own
    roles.delete_group("work", [])
    assert not (home / "groups/work.json").exists()
    roles.add_group("work")
    assert roles.read_group("work")["config"] == {}  # a group made again starts anew


@pytest.mark.parametrize("name, config, error", [
    ("play", {}, "no project group 'play'"),
    ("work", {"plugins": {"git-workspace": {"baseBranch": "x"}}}, "baseBranch belongs in the project's file"),
    ("work", {"plugins": {"token-auth": {"tokens": []}}}, "tokens belongs in a role"),
    ("work", {"plugins": {"certs": {"dir": "/c"}}}, "dir belongs in the sandbox's settings"),
    ("work", {"plugins": {"git-workspace": {"repo": "/r"}}}, "repo belongs in the project's file"),
    ("work", {"plugins": {"git-workspace": {"branchPrefix": 1}}}, "branchPrefix is not a valid string"),
])
def test_a_groups_settings_are_checked_before_they_are_written(home, name, config, error):
    with pytest.raises((ValueError, errors.NotFound), match=error):
        roles.write_group(name, config)
    assert not (home / "groups").exists()


@pytest.fixture
def profiles(home):
    """Two agents, the sandbox's agent and agentProfile a group's, claude's model a profile's."""
    (home / "kernel.json").write_text(json.dumps({"settings": [
        {"key": "agent", "scope": "group", "type": "enum", "default": "claude"},
        {"key": "agentProfile", "scope": "group", "type": "enum", "choicesOf": "agent"}]}))
    for name in ("claude", "copilot"):
        (home / f"agents/{name}").mkdir()
        (home / f"agents/{name}/agent.json").write_text(json.dumps({"settings": [{"key": "model", "scope": "profile", "type": "string"}]}))
        (home / f"agents/{name}/chat.mjs").write_text("")  # a chat bridge: an agent the page offers (WEB-134)
    roles.write_system({"groups": ["work", "home"], "agents": {"claude": {"profiles": [{"name": "a"}, {"name": "b", "model": "opus"}]}}}, [])
    return home


def test_a_groups_agent_profile_is_one_of_its_agents_profiles(profiles):
    """WEB-158: the group's form offers its agent's profiles; the server takes nothing else."""
    from domain import projects
    [spec] = [s for s in projects.kernel_manifest()["settings"] if s["key"] == "agentProfile"]
    assert spec["choicesBy"] == {"claude": ["a", "b"], "copilot": []}
    roles.write_group("work", {"agentProfile": "b"})  # claude's, the default agent
    with pytest.raises(ValueError, match=r"\.agentProfile is not a valid enum"):
        roles.write_group("work", {"agent": "copilot", "agentProfile": "b"})
    roles.write_group("work", {"agent": "copilot"})


@pytest.mark.parametrize("found, error", [
    ([{"name": "a b"}], r"profiles\[0\]\.name must be 1 to 64 letters"),
    ([{"name": "a"}, {"name": "a"}], "a second profile named 'a'"),
    ([{"model": "x"}], r"profiles\[0\]\.name must be"),
    ([{"name": "a", "model": 1}], r"\.model is not a valid string"),
])
def test_a_profile_is_checked_before_it_is_written(profiles, found, error):
    """SET-47, WEB-159: its name, once per agent; each of its settings as declared."""
    with pytest.raises(ValueError, match=error):
        roles.write_system({"groups": ["work", "home"], "agents": {"claude": {"profiles": found}}}, [])
    with pytest.raises(ValueError, match=r"\.model belongs in an agent's profile"):  # CFG-18
        roles.write_system({"groups": ["work", "home"], "agents": {"claude": {"model": "opus"}}}, [])


def test_a_profile_a_group_runs_with_is_not_deleted(profiles):
    """WEB-160: refused, naming the group; moved or renamed but for that one, fine."""
    roles.write_group("work", {"agentProfile": "b"})
    with pytest.raises(errors.Conflict, match=r"the one group work \(claude b\) run with"):
        roles.write_system({"groups": ["work", "home"], "agents": {"claude": {"profiles": [{"name": "a"}]}}}, [])
    roles.write_system({"groups": ["work", "home"], "agents": {"claude": {"profiles": [{"name": "b"}, {"name": "c"}]}}}, [])
    roles.write_group("work", {"agent": "copilot"})  # another agent's group: claude's b is no longer named
    roles.write_system({"groups": ["work", "home"], "agents": {"claude": {"profiles": []}}}, [])


# ---- a role's model and reasoning effort per project group (SET-57..SET-64, WEB-186..WEB-191) ----------

@pytest.fixture
def taking(home):
    """The sandbox's own model and effort (only for an agent that takes them), claude taking both,
    deepseek a model, copilot neither; group work runs claude, home copilot."""
    (home / "kernel.json").write_text(json.dumps({"settings": [
        {"key": "targetBranch", "scope": "role", "type": "string"},
        {"key": "model", "scope": "role", "type": "string", "agentTakes": True, "pattern": "[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}"},
        {"key": "effort", "scope": "role", "type": "enum", "agentTakes": True, "choices": ["low", "medium", "high", "xhigh", "max"]}]}))
    for name, takes in (("claude", ["model", "effort"]), ("deepseek", ["model"]), ("copilot", [])):
        (home / f"agents/{name}").mkdir()
        (home / f"agents/{name}/agent.json").write_text(json.dumps({"takes": takes}))
    (home / "groups").mkdir()
    (home / "groups/home.json").write_text(json.dumps({"agent": "copilot"}))
    return home


def test_a_role_sets_the_model_and_the_effort_where_the_groups_agent_takes_them(taking):
    """SET-57, SET-77, WEB-74: at the top of the group's part, as written."""
    roles.write_role("coder", {"groupSettings": {"work": {"model": "claude-fable-5-2", "effort": "high"}}})
    assert roles.read_roles()["config"]["coder"] == {"groupSettings": {"work": {"model": "claude-fable-5-2", "effort": "high"}}}
    roles.write_role("coder", {"groupSettings": {"work": {"effort": "low"}}})  # WEB-191: the model left out is gone
    assert roles.read_roles()["config"]["coder"] == {"groupSettings": {"work": {"effort": "low"}}}


@pytest.mark.parametrize("effort", ["turbo", "", 3])
def test_an_effort_that_is_not_a_level_is_not_saved_naming_the_levels(taking, effort):
    """SET-61."""
    with pytest.raises(ValueError, match=r'\.groupSettings\["work"\]: \.effort is not a valid enum \(one of low, medium, high, xhigh, max\)'):
        roles.write_role("coder", {"groupSettings": {"work": {"effort": effort}}})
    assert not (taking / "roles.json").exists()


@pytest.mark.parametrize("agent, part, refused", [
    ("copilot", {"effort": "high"}, "effort"), ("copilot", {"model": "gpt-5"}, "model"),
    ("deepseek", {"effort": "high"}, "effort"), ("deepseek", {"model": "deepseek-v4-pro"}, None),
])
def test_a_model_or_effort_for_an_agent_that_takes_none_is_not_saved(taking, agent, part, refused):
    """SET-64, naming the setting."""
    (taking / "groups/home.json").write_text(json.dumps({"agent": agent}))
    if refused is None:
        roles.write_role("coder", {"groupSettings": {"home": part}})
        return
    with pytest.raises(ValueError, match=rf'\.groupSettings\["home"\]\.{refused}: the {agent} agent, group home\'s, takes no {refused}'):
        roles.write_role("coder", {"groupSettings": {"home": part}})


def test_a_groups_models_are_its_agents_listed_or_why_not(taking, monkeypatch):
    """WEB-187..WEB-189: what the driver interface lists with the group's credential; a group there
    is not, or an agent that takes no model, is the request's fault."""
    from interfaces.driver.host import Die, agents
    monkeypatch.setattr(agents, "models", lambda g: {"agent": "claude", "models": [{"id": "claude-fable-5-2", "name": "Fable"}]})
    assert roles.group_models("work") == {"agent": "claude", "models": [{"id": "claude-fable-5-2", "name": "Fable"}]}
    with pytest.raises(errors.NotFound, match="no project group 'gone'"):
        roles.group_models("gone")

    def refuse(error):
        def models(g):
            raise error
        return models
    monkeypatch.setattr(agents, "models", refuse(agents.HookFailed("the copilot agent takes no model")))
    with pytest.raises(ValueError, match="takes no model"):
        roles.group_models("home")
    monkeypatch.setattr(agents, "models", refuse(Die("the profile 'gone' of the claude agent")))
    assert roles.group_models("work") == {"agent": "claude", "error": "the profile 'gone' of the claude agent"}


def test_a_model_the_groups_agent_does_not_list_is_not_saved_unless_held_or_unlisted(taking, monkeypatch):
    """WEB-281: refused naming the model and the group, unless roles.json already holds it for that
    role and group, or the agent's models cannot be listed (WEB-189)."""
    from interfaces.driver.host import Die, agents
    listed = {"agent": "claude", "models": [{"id": "claude-fable-5-2", "name": "Fable"}]}
    monkeypatch.setattr(agents, "models", lambda g: listed)
    roles.write_role("coder", {"groupSettings": {"work": {"model": "claude-fable-5-2"}}})
    for role in ("coder", "other"):
        with pytest.raises(ValueError, match=r'\.groupSettings\["work"\]\.model: .* group work lists no model \'claude-gone\' \(there: claude-fable-5-2\)'):
            roles.write_role(role, {"groupSettings": {"work": {"model": "claude-gone"}}})
    (taking / "roles.json").write_text(json.dumps({"coder": {"groupSettings": {"work": {"model": "claude-gone"}}}}))
    roles.write_role("coder", {"label": "Coder", "groupSettings": {"work": {"model": "claude-gone"}}})
    monkeypatch.setattr(agents, "models", lambda g: {"agent": "claude", "error": "no credential"})
    roles.write_role("other", {"groupSettings": {"work": {"model": "claude-gone"}}})

    def refuse(g):
        raise Die("the profile 'gone' of the claude agent")
    monkeypatch.setattr(agents, "models", refuse)
    roles.write_role("third", {"groupSettings": {"work": {"model": "claude-gone"}}})
