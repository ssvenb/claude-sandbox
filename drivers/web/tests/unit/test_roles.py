"""drivers/web/domain/roles.py: the roles every project can be started as, and this machine's settings."""
import json

import pytest
from domain import errors, projects, roles

from interfaces.agent.host import agents as agent_interface
from interfaces.driver.host import config as project_config
from interfaces.plugin.host import plugins as plugin_interface


AGENT = {"key": "agent", "scope": "group", "type": "enum", "default": "an-agent"}


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A sandbox declaring its own targetBranch and orchestrates (a role's per group), the plugins keys (its tokens what a role sets per group), forge (the
    role an item's button runs as, this machine's), cloner (its branch prefix a project group's, what it cuts from the project's), leads (which names
    roles) and one system-scoped, two project groups, and its files' places."""
    def put(path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))
    put(tmp_path / "kernel.json", {"settings": [AGENT, {"key": "targetBranch", "scope": "role", "type": "string"},
                                                {"key": "orchestrates", "scope": "role", "type": "boolean"}]})
    put(tmp_path / "plugins/keys/plugin.json", {"settings": [
        {"key": "tokens", "scope": "role", "type": "list", "items": {"type": "enum", "choices": ["read", "write"]}}]})
    put(tmp_path / "plugins/forge/plugin.json", {"scope": "group", "settings": [{"key": "ownRole", "scope": "system", "type": "role"}]})
    put(tmp_path / "plugins/cloner/plugin.json", {"settings": [
        {"key": "branchPrefix", "scope": "group", "type": "string"}, {"key": "cutFrom", "type": "string"}]})
    put(tmp_path / "settings.json", {"groups": ["work", "home"]})
    put(tmp_path / "plugins/certs/plugin.json", {"scope": "system", "settings": [{"key": "dir", "type": "path"}]})
    put(tmp_path / "plugins/leads/plugin.json", {"scope": "role", "settings": [
        {"key": "roles", "type": "list", "items": {"type": "role"}}, {"key": "lead", "type": "role"}]})
    (tmp_path / "agents").mkdir()
    # What the sandbox ships, as the driver interface's catalog finds it.
    monkeypatch.setattr(project_config, "KERNEL", tmp_path / "kernel.json")
    monkeypatch.setattr(agent_interface, "ROOT", tmp_path / "agents")
    monkeypatch.setattr(plugin_interface, "ROOT", tmp_path / "plugins")
    monkeypatch.setenv("SANDBOX_SETTINGS_DIR", str(tmp_path))  # auth.json, projects/, roles.json, settings.json, groups/ (SET-31)
    (tmp_path / "projects").mkdir()
    return tmp_path


def tokens(value):
    """A role's settings for a group: keys's tokens `value`."""
    return {"plugins": {"keys": {"tokens": value}}}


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
    assert [p["scope"] for p in got["plugins"]] == ["system", "project", "group", "project", "role"]  # each says which file it is switched in
    roles.delete_role("reader")
    assert list(roles.read_roles()["config"]) == ["coder"]
    with pytest.raises(errors.NotFound):
        roles.delete_role("ghost")


@pytest.mark.parametrize("name, role, error", [
    (".x", {}, "a role's name is"),
    ("coder", [], "is a JSON object"),
    ("coder", {"plugins": {"certs": {"dir": "/c"}}}, "not plugins: everything else is the project's"),
    ("coder", {"agent": "an-agent"}, "not agent"),
    ("coder", {"briefing": 1}, ".briefing must be a string"),
    ("coder", {"demo": "yes"}, r"role 'coder': \.demo must be true or false \(got: \"yes\"\)"),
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
    ("coder", {"groupSettings": {"work": {"agent": "another-agent"}}}, r"\.agent belongs in the project group's settings"),
    ("coder", {"groupSettings": {"work": tokens(["all"])}}, r'\.groupSettings\["work"\]: .*tokens\[0\] is not a valid enum'),
    ("coder", {"groupSettings": {"work": tokens("write")}}, r'\.groupSettings\["work"\]: .*tokens must be a list'),
    ("coder", {"groupSettings": {"work": {"plugins": {"cloner": {"branchPrefix": "x"}}}}},
     r"branchPrefix belongs in the project group's settings"),  # the group's, whatever the role
    ("coder", {"groupSettings": {"work": {"plugins": {"cloner": {"cutFrom": "x"}}}}},
     r"cutFrom belongs in the project's file"),  # the repo's, not who works on it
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
    assert roles.default_role(projects.all_roles()) is None
    (tmp_path / "settings.json").write_text(json.dumps({"groups": ["work"], "defaultRole": "reviewer"}))
    assert roles.default_role(projects.all_roles()) == "reviewer"
    roles.delete_role("reviewer")
    assert roles.default_role(projects.all_roles()) is None


def test_a_roles_demo_switch_is_written_and_read_as_it_is(home):
    """WEB-74: on, off, or unset (off)."""
    roles.write_role("coder", {"label": "Coder", "demo": True})
    roles.write_role("reviewer", {"demo": False})
    roles.write_role("plain", {"demo": None})
    assert roles.read_roles()["config"] == {"coder": {"label": "Coder", "demo": True}, "reviewer": {"demo": False}, "plain": {"demo": None}}


def test_every_role_is_told_in_its_order_with_what_the_page_shows(home):
    assert roles.about(projects.all_roles()) == []  # no file of roles yet
    roles.write_role("reviewer", {})
    roles.write_role("coder", {"label": "Coder", "description": "Codes.", "briefing": "secret-ish"})
    assert roles.about(projects.all_roles()) == [{"name": "reviewer", "orchestrates": []},
                             {"name": "coder", "label": "Coder", "description": "Codes.", "orchestrates": []}]


def test_each_role_says_which_project_groups_it_orchestrates(home):
    """WEB-292: the groups whose part of it sets `orchestrates`; a plugin's switch
    alone is none."""
    roles.write_role("lead", {"groupSettings": {"work": {"orchestrates": True}, "home": {"orchestrates": False}}})
    roles.write_role("coder", {"groupSettings": {"home": {"orchestrates": True}}})
    roles.write_role("plugged", {"groupSettings": {"work": {"plugins": {"leads": {"enabled": True}}}}})
    roles.write_role("plain", {})
    assert {r["name"]: r["orchestrates"] for r in roles.about(projects.all_roles())} == {"lead": ["work"], "coder": ["home"], "plugged": [], "plain": []}


def test_a_setting_of_type_role_names_a_role_there_is(home):
    """WEB-185: one roles.json lacks is refused, named, alone or in a list of roles."""
    roles.write_role("coder", {})
    roles.write_role("lead", {"groupSettings": {"work": {"plugins": {"leads": {"lead": "coder", "roles": ["coder"]}}}}})
    with pytest.raises(ValueError, match=r"lead: no role 'ghost' in .*roles.json \(there: coder, lead\)"):
        roles.write_role("lead", {"groupSettings": {"work": {"plugins": {"leads": {"lead": "ghost"}}}}})
    with pytest.raises(ValueError, match=r"roles\[1\]: no role 'gone' in .*roles.json \(there: coder, lead\)"):
        roles.write_role("lead", {"groupSettings": {"work": {"plugins": {"leads": {"roles": ["coder", "gone"]}}}}})


def test_a_role_another_names_is_deleted_and_the_other_left_as_it_is(home):
    """WEB-279: deleting a role a list of another names goes through; that other one is refused until it is taken out."""
    lead = {"groupSettings": {"work": {"plugins": {"leads": {"roles": ["coder", "reviewer"]}}}}}
    for name, role in (("coder", {}), ("reviewer", {}), ("lead", lead)):
        roles.write_role(name, role)
    roles.delete_role("reviewer")
    assert roles.read_roles()["config"]["lead"] == lead
    with pytest.raises(ValueError, match="no role 'reviewer'"):
        roles.write_role("lead", lead)


def test_the_role_resolve_runs_as_is_one_there_is(home):
    """WEB-185: a plugin's setting of type role, this machine's, names a role of roles.json or is refused."""
    roles.write_role("coder", {})
    roles.write_system({"groups": ["work", "home"], "plugins": {"forge": {"ownRole": "coder"}}})
    assert roles.read_system()["config"]["plugins"] == {"forge": {"ownRole": "coder"}}
    with pytest.raises(ValueError, match=r'\.plugins\["forge"\]\.ownRole: no role \'ghost\' .*\(there: coder\)'):
        roles.write_system({"groups": ["work", "home"], "plugins": {"forge": {"ownRole": "ghost"}}})
    assert roles.read_system()["config"]["plugins"]["forge"] == {"ownRole": "coder"}


def test_a_key_no_owner_declares_in_the_machines_settings_is_refused(home):
    """CFG-26: a setting of another plugin's, or a typo, is refused, naming the project file."""
    for stray in ({"keys": {"ownRole": "ghost"}}, {"forge": {"ownRol": "coder"}}):
        with pytest.raises(ValueError, match=r"belongs in the project's file"):
            roles.write_system({"groups": ["work", "home"], "plugins": stray})


def test_a_groups_list_of_kinds_is_refused_unless_each_entry_is_of_its_shape(home):
    """A list of tokens by kind, a group's, is checked as a role's is, naming the entry; the plugin's switch is the group's."""
    (home / "plugins/keys/names.json").write_text(json.dumps({"names": {"issues": "Issues", "contents": "Contents"}}))  # what its manifest's keysFrom reads
    kinds = ["github-app", "gcp-service-account"]
    entry = {"type": "object", "title": "kind", "fields": [
        {"key": "kind", "type": "enum", "choices": kinds, "required": True}, {"key": "auth", "type": "auth", "auth": kinds, "required": True},
        {"key": "access", "type": "enum", "choices": ["write", "read"]}, {"key": "grants", "type": "map", "choices": ["read", "write"], "keysFrom": ["names.json", "names"]}]}
    (home / "plugins/keys/plugin.json").write_text(json.dumps({
        "authTypes": {"github-app": {"required": ["appId"], "optional": [], "secrets": []}, "gcp-service-account": {"required": [], "optional": [], "secrets": []}},
        "settings": [{"key": "groupTokens", "scope": "group", "type": "list", "withoutRole": True, "items": entry,
                      "kinds": {kind: {"env": f"K{n}", "fills": {}} for n, kind in enumerate(kinds)}}]}))
    (home / "auth.json").write_text(json.dumps({"coder": {"type": "github-app", "appId": "1"},
                                                "data": {"type": "gcp-service-account"}}))
    (home / "auth.json").chmod(0o600)
    poll = lambda *entries: {"plugins": {"keys": {"groupTokens": list(entries)}, "forge": {"enabled": True}}}  # noqa: E731
    roles.write_group("work", poll({"kind": "github-app", "auth": "coder", "grants": {"issues": "read"}}))
    assert roles.read_group("work")["config"]["plugins"]["keys"]["groupTokens"][0]["auth"] == "coder"
    for entries, error in (
        ([{"kind": "github-app", "auth": "coder", "grants": {"issues": "admin"}}], r'groupTokens\[0\]\.grants is not a valid map'),
        ([{"kind": "github-app", "auth": "coder", "access": "all"}], r'groupTokens\[0\]\.access is not a valid enum'),
        ([{"kind": "github-app"}], r'groupTokens\[0\]\.auth is required'),
        ([{"kind": "github-app", "auth": "data"}], r"groupTokens\[0\]: 'data' is a gcp-service-account, not a github-app"),
        ([{"kind": "github-app", "auth": "coder"}, {"kind": "github-app", "auth": "coder"}], r"groupTokens\[1\]: a second github-app entry"),
    ):
        with pytest.raises(ValueError, match=error):
            roles.write_group("work", poll(*entries))
    with pytest.raises(ValueError, match=r'groupTokens belongs in the project group'):
        roles.write_role("coder", {"groupSettings": {"work": {"plugins": {"keys": {"groupTokens": []}}}}})


def test_the_machines_settings_hold_only_its_keys(home):
    roles.write_system({"groups": ["work"], "plugins": {"certs": {"dir": "/c"}}})
    assert roles.read_system()["config"] == {"groups": ["work"], "plugins": {"certs": {"dir": "/c"}}}
    with pytest.raises(ValueError, match="belongs in a role"):
        roles.write_system({"plugins": {"keys": {"tokens": []}}})
    with pytest.raises(ValueError, match="must be a list of group names"):
        roles.write_system({"groups": ["a b"]})


def test_a_group_a_project_or_a_role_is_in_is_not_removed(home):
    (home / "projects/app.json").write_text(json.dumps({"group": "work"}))
    roles.write_role("coder", {"groupSettings": {"home": {}}})
    with pytest.raises(errors.Conflict, match="still used by project app, role coder"):
        roles.write_system({"groups": []})
    with pytest.raises(errors.Conflict, match="still used by role coder"):
        roles.write_system({"groups": ["work"]})
    roles.write_system({"groups": ["work", "home", "new"]})
    assert roles.read_system()["config"]["groups"] == ["work", "home", "new"]


def test_the_groups_are_listed_with_their_projects_those_in_none_last(home):
    for name, group in (("api", "work"), ("blog", "home"), ("shop", "work"), ("stray", "gone")):
        (home / f"projects/{name}.json").write_text(json.dumps({"group": group}))
    (home / "groups").mkdir(exist_ok=True)
    (home / "groups/home.json").write_text(json.dumps({"agent": "another-agent"}))
    assert roles.read_groups() == [
        {"name": "work", "agent": "an-agent", "projects": ["api", "shop"]}, {"name": "home", "agent": "another-agent", "projects": ["blog"]},
        {"name": "", "projects": ["stray"]}]


def test_a_group_is_added_last_and_deleted_once_nothing_is_in_it(home):
    roles.write_system({"groups": ["work"], "plugins": {"certs": {"dir": "/c"}}})
    roles.add_group("home")
    assert roles.read_system()["config"] == {"groups": ["work", "home"], "plugins": {"certs": {"dir": "/c"}}}
    with pytest.raises(errors.Conflict, match="already"):
        roles.add_group("home")
    with pytest.raises(ValueError, match="a group's name is"):
        roles.add_group("a b")
    (home / "projects/api.json").write_text(json.dumps({"group": "work"}))
    with pytest.raises(errors.Conflict, match="still used by project api"):
        roles.delete_group("work")
    roles.delete_group("home")
    assert roles.read_system()["config"]["groups"] == ["work"]
    with pytest.raises(errors.NotFound):
        roles.delete_group("home")


def test_a_groups_settings_are_read_written_and_go_with_it(home):
    assert roles.read_group("work")["config"] == {} and not roles.read_group("work")["exists"]
    roles.write_group("work", {"plugins": {"cloner": {"branchPrefix": "bot"}}})
    got = roles.read_group("work")
    assert got["exists"] and got["file"].endswith("groups/work.json")
    assert got["config"] == {"plugins": {"cloner": {"branchPrefix": "bot"}}}
    assert roles.read_group("home")["config"] == {}  # each group its own
    roles.delete_group("work")
    assert not (home / "groups/work.json").exists()
    roles.add_group("work")
    assert roles.read_group("work")["config"] == {}  # a group made again starts anew


@pytest.mark.parametrize("name, config, error", [
    ("play", {}, "no project group 'play'"),
    ("work", {"plugins": {"cloner": {"cutFrom": "x"}}}, "cutFrom belongs in the project's file"),
    ("work", {"plugins": {"keys": {"tokens": []}}}, "tokens belongs in a role"),
    ("work", {"plugins": {"certs": {"dir": "/c"}}}, "dir belongs in the sandbox's settings"),
    ("work", {"plugins": {"cloner": {"repo": "/r"}}}, "repo belongs in the project's file"),
    ("work", {"plugins": {"cloner": {"branchPrefix": 1}}}, "branchPrefix is not a valid string"),
])
def test_a_groups_settings_are_checked_before_they_are_written(home, name, config, error):
    with pytest.raises((ValueError, errors.NotFound), match=error):
        roles.write_group(name, config)
    assert not (home / "groups").exists()


@pytest.fixture
def profiles(home):
    """Two agents, the sandbox's agent and agentProfile a group's, an-agent's model a profile's."""
    (home / "kernel.json").write_text(json.dumps({"settings": [
        AGENT,
        {"key": "agentProfile", "scope": "group", "type": "enum", "choicesOf": "agent"}]}))
    for name in ("an-agent", "another-agent"):
        (home / f"agents/{name}").mkdir()
        (home / f"agents/{name}/agent.json").write_text(json.dumps({"settings": [{"key": "model", "scope": "profile", "type": "string"}]}))
        (home / f"agents/{name}/chat.mjs").write_text("")  # a chat bridge: an agent the page offers (WEB-134)
    roles.write_system({"groups": ["work", "home"], "agents": {"an-agent": {"profiles": [{"name": "a"}, {"name": "b", "model": "opus"}]}}})
    return home


def test_a_groups_agent_profile_is_one_of_its_agents_profiles(profiles):
    """WEB-158: the group's form offers its agent's profiles; the server takes nothing else."""
    [spec] = [s for s in projects.kernel_manifest(projects.known())["settings"] if s["key"] == "agentProfile"]
    assert spec["choicesBy"] == {"an-agent": ["a", "b"], "another-agent": []}
    roles.write_group("work", {"agentProfile": "b"})  # an-agent's, the default agent
    with pytest.raises(ValueError, match=r"\.agentProfile is not a valid enum"):
        roles.write_group("work", {"agent": "another-agent", "agentProfile": "b"})
    roles.write_group("work", {"agent": "another-agent"})


@pytest.mark.parametrize("found, error", [
    ([{"name": "a b"}], r"profiles\[0\]\.name must be 1 to 64 letters"),
    ([{"name": "a"}, {"name": "a"}], "a second profile named 'a'"),
    ([{"model": "x"}], r"profiles\[0\]\.name must be"),
    ([{"name": "a", "model": 1}], r"\.model is not a valid string"),
])
def test_a_profile_is_checked_before_it_is_written(profiles, found, error):
    """SET-47, WEB-159: its name, once per agent; each of its settings as declared."""
    with pytest.raises(ValueError, match=error):
        roles.write_system({"groups": ["work", "home"], "agents": {"an-agent": {"profiles": found}}})
    with pytest.raises(ValueError, match=r"\.model belongs in an agent's profile"):  # CFG-18
        roles.write_system({"groups": ["work", "home"], "agents": {"an-agent": {"model": "opus"}}})


def test_a_profile_a_group_runs_with_is_not_deleted(profiles):
    """WEB-160: refused, naming the group; moved or renamed but for that one, fine."""
    roles.write_group("work", {"agentProfile": "b"})
    with pytest.raises(errors.Conflict, match=r"the one group work \(an-agent b\) run with"):
        roles.write_system({"groups": ["work", "home"], "agents": {"an-agent": {"profiles": [{"name": "a"}]}}})
    roles.write_system({"groups": ["work", "home"], "agents": {"an-agent": {"profiles": [{"name": "b"}, {"name": "c"}]}}})
    roles.write_group("work", {"agent": "another-agent"})  # another agent's group: an-agent's b is no longer named
    roles.write_system({"groups": ["work", "home"], "agents": {"an-agent": {"profiles": []}}})


# ---- a role's model and reasoning effort per project group (SET-57..SET-64, WEB-186..WEB-191) ----------

@pytest.fixture
def taking(home):
    """The sandbox's own model and effort (only for an agent that takes them), an-agent taking both,
    a-third-agent a model, another-agent neither; group work runs an-agent, home another-agent."""
    (home / "kernel.json").write_text(json.dumps({"settings": [
        AGENT, {"key": "targetBranch", "scope": "role", "type": "string"},
        {"key": "model", "scope": "role", "type": "string", "agentTakes": True, "pattern": "[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}"},
        {"key": "effort", "scope": "role", "type": "enum", "agentTakes": True, "choices": ["low", "medium", "high", "xhigh", "max"]}]}))
    for name, takes in (("an-agent", ["model", "effort"]), ("a-third-agent", ["model"]), ("another-agent", [])):
        (home / f"agents/{name}").mkdir()
        (home / f"agents/{name}/agent.json").write_text(json.dumps({"takes": takes}))
    (home / "groups").mkdir()
    (home / "groups/home.json").write_text(json.dumps({"agent": "another-agent"}))
    return home


def test_a_role_sets_the_model_and_the_effort_where_the_groups_agent_takes_them(taking):
    """SET-57, SET-77, WEB-74: at the top of the group's part, as written."""
    roles.write_role("coder", {"groupSettings": {"work": {"model": "large-5", "effort": "high"}}})
    assert roles.read_roles()["config"]["coder"] == {"groupSettings": {"work": {"model": "large-5", "effort": "high"}}}
    roles.write_role("coder", {"groupSettings": {"work": {"effort": "low"}}})  # WEB-191: the model left out is gone
    assert roles.read_roles()["config"]["coder"] == {"groupSettings": {"work": {"effort": "low"}}}


@pytest.mark.parametrize("effort", ["turbo", "", 3])
def test_an_effort_that_is_not_a_level_is_not_saved_naming_the_levels(taking, effort):
    """SET-61."""
    with pytest.raises(ValueError, match=r'\.groupSettings\["work"\]: \.effort is not a valid enum \(one of low, medium, high, xhigh, max\)'):
        roles.write_role("coder", {"groupSettings": {"work": {"effort": effort}}})
    assert not (taking / "roles.json").exists()


@pytest.mark.parametrize("agent, part, refused", [
    ("another-agent", {"effort": "high"}, "effort"), ("another-agent", {"model": "gpt-5"}, "model"),
    ("a-third-agent", {"effort": "high"}, "effort"), ("a-third-agent", {"model": "mid-4"}, None),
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
    """WEB-187, WEB-188, WEB-189: what the driver interface lists with the group's credential; a group there
    is not, or an agent that takes no model, is the request's fault."""
    from interfaces.driver.host import agents
    monkeypatch.setattr(agents, "models", lambda g: {"agent": "an-agent", "models": [{"id": "large-5", "name": "Fable"}]})
    assert roles.group_models("work") == {"agent": "an-agent", "models": [{"id": "large-5", "name": "Fable"}]}
    with pytest.raises(errors.NotFound, match="no project group 'gone'"):
        roles.group_models("gone")

    def refuse(error):
        def models(g):
            raise error
        return models
    monkeypatch.setattr(agents, "models", refuse(agents.HookFailed("the another-agent agent takes no model")))
    with pytest.raises(ValueError, match="takes no model"):
        roles.group_models("home")
    monkeypatch.setattr(agents, "models", lambda g: {"agent": "an-agent", "error": "the profile 'gone' of the an-agent agent"})
    assert roles.group_models("work") == {"agent": "an-agent", "error": "the profile 'gone' of the an-agent agent"}


def test_a_model_the_groups_agent_does_not_list_is_not_saved_unless_held_or_unlisted(taking, monkeypatch):
    """WEB-281: refused naming the model and the group, unless roles.json already holds it for that
    role and group, or the agent's models cannot be listed (WEB-189)."""
    from interfaces.driver.host import Die, agents
    listed = {"agent": "an-agent", "models": [{"id": "large-5", "name": "Fable"}]}
    monkeypatch.setattr(agents, "models", lambda g: listed)
    roles.write_role("coder", {"groupSettings": {"work": {"model": "large-5"}}})
    for role in ("coder", "other"):
        with pytest.raises(ValueError, match=r'\.groupSettings\["work"\]\.model: .* group work lists no model \'gone-1\' \(there: large-5\)'):
            roles.write_role(role, {"groupSettings": {"work": {"model": "gone-1"}}})
    (taking / "roles.json").write_text(json.dumps({"coder": {"groupSettings": {"work": {"model": "gone-1"}}}}))
    roles.write_role("coder", {"label": "Coder", "groupSettings": {"work": {"model": "gone-1"}}})
    monkeypatch.setattr(agents, "models", lambda g: {"agent": "an-agent", "error": "no credential"})
    roles.write_role("other", {"groupSettings": {"work": {"model": "gone-1"}}})

    def refuse(g):
        raise Die("the profile 'gone' of the an-agent agent")
    monkeypatch.setattr(agents, "models", refuse)
    roles.write_role("third", {"groupSettings": {"work": {"model": "gone-1"}}})
