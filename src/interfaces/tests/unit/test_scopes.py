"""src/interfaces/driver/host/scopes.py and config.load_project: the files a run's configuration is made in
(the system's, the project's, its group's, and what its role sets for that group), each
key in the one its manifest says."""
import json

from pathlib import Path

import pytest
from support.harness import driver

from interfaces.driver.host import config, scopes


@pytest.fixture(autouse=True)
def settings_dir(sb):
    """The settings directory (SET-31) is the test's own directory: sb.config writes its files there."""
    sb.env["SANDBOX_SETTINGS_DIR"] = str(sb.tmp)


@pytest.fixture
def owners(sb):
    return config.declared(sb.env)


def said(*names):
    """What the host stage's environment holds of those variables, printed in a line (unset: "unset")."""
    return lambda stage: print(*(stage.env.get(n, "unset") for n in names))


def test_each_setting_has_the_scope_its_manifest_declares(owners):
    at = lambda *path: scopes.scope_at(path, owners)  # noqa: E731
    assert at("group") == at("plugins", "git-workspace", "repo") == "project"
    assert at("groups") == "system"
    assert scopes.OWN_KEYS["group"] == ()  # a group's file holds declared settings alone
    assert at("briefing") == at("label") == at("description") == at("groupSettings") == "role"
    assert at("agent") == at("agentProfile") == "group"  # which agent a group runs, with which profile (SET-48, SET-49)
    assert at("agentVersion") == at("agents", "claude", "env") == "profile"
    assert at("model") == at("effort") == "role"  # the sandbox's own, a role's per group (SET-57, SET-58), no profile's any more
    assert at("agents", "claude", "auth") == at("agents", "copilot", "auth") == at("agents", "deepseek", "apiUrl") == "profile"
    assert at("agents", "claude", "homeDir") == at("agents", "claude", "homeMount") == "system"  # a setting's own scope
    assert at("agents", "claude", "profiles") == at("agents", "deepseek", "profiles") == "system"  # SET-45
    assert at("plugins", "agent-status", "webhook") == at("plugins", "agent-status", "enabled") == "project"
    assert at("plugins", "token-auth", "tokens") == "role"  # what a role assigns per group
    assert at("plugins", "token-auth", "pollTokens") == "group"  # the tokens without a role, the group's (TOK-54)
    assert at("plugins", "github", "enabled") == "group"  # switched on per project group (GH-01)
    assert at("plugins", "github", "resolveRole") == "system"  # this machine's (GH-19)
    assert at("targetBranch") == "role"  # where a role's work lands, per group: the sandbox's own, git and forges read it
    assert at("plugins", "token-auth", "enabled") == "project"
    assert at("plugins", "git-workspace", "baseBranch") == at("plugins", "git-workspace", "enabled") == "project"
    for key in ("branchGuard", "branchPrefix", "userName", "userEmail"):  # who works on the repo: the group's
        assert at("plugins", "git-workspace", key) == "group", key
    assert at("plugins", "upstream-proxy", "routes") == at("plugins", "permissions", "sudo") == "project"
    assert at("plugins", "vs-code", "cleanup") == at("plugins", "vs-code", "enabled") == "project"
    assert at("plugins", "nobody", "x") == at("whatever") == "project"   # undeclared: the project's


def test_split_and_merge_are_each_others_inverse(owners):
    whole = {"group": "work", "agent": "claude", "agentVersion": "1", "groups": ["work"],
             "agents": {"claude": {"env": {"A": "1"}, "homeDir": "/h"}},
             "plugins": {"token-auth": {"tokens": []}, "git-workspace": {"repo": "u", "baseBranch": "main", "branchGuard": False},
                         "ca-certs": {"enabled": True}}}
    parts = scopes.split(whole, owners)
    assert parts == {
        "system": {"groups": ["work"], "agents": {"claude": {"homeDir": "/h"}}, "plugins": {"ca-certs": {"enabled": True}}},
        "group": {"agent": "claude", "plugins": {"git-workspace": {"branchGuard": False}}},
        "role": {"plugins": {"token-auth": {"tokens": []}}},
        "project": {"group": "work", "plugins": {"git-workspace": {"repo": "u", "baseBranch": "main"}}},
        "profile": {"agentVersion": "1", "agents": {"claude": {"env": {"A": "1"}}}}}
    assert scopes.merge(parts, owners) == whole


def test_merge_takes_from_each_file_only_its_own_keys(owners):
    merged = scopes.merge({"group": {"agent": "copilot", "plugins": {"token-auth": {"tokens": [1]}}},
                           "role": {"agent": "claude", "plugins": {"token-auth": {"tokens": [2]}}}, "system": {}}, owners)
    assert merged == {"agent": "copilot", "plugins": {"token-auth": {"tokens": [2]}}}


def test_misplaced_keys_are_named_with_the_file_they_belong_in(owners):
    assert scopes.misplaced({"briefing": "B", "plugins": {"token-auth": {"tokens": []}, "git-workspace": {"repo": "x"}}}, "project", owners) == [
        ".briefing belongs in a role", '.plugins["token-auth"].tokens belongs in a role']
    assert scopes.misplaced({"plugins": {"git-workspace": {"userName": "Bot"}}}, "project", owners) == [
        '.plugins["git-workspace"].userName belongs in the project group\'s settings']
    assert scopes.misplaced({"plugins": {"git-workspace": {"userName": "Bot"}}}, "role", owners) == [
        '.plugins["git-workspace"].userName belongs in the project group\'s settings']
    assert scopes.misplaced({"plugins": {"git-workspace": {"repo": "x"}}, "groups": []}, "system", owners) == [
        '.plugins["git-workspace"].repo belongs in the project\'s file']
    assert scopes.misplaced({"groups": []}, "project", owners) == [".groups belongs in the sandbox's settings"]


def test_this_machines_settings_keep_a_retired_key_and_no_run_takes_it_and_refuse_an_unknown_one(sb, owners):
    """GH-20: a `.plugins["token-auth"].resolveRole` left in settings.json (token-auth retires it) is
    ignored: neither refused nor taken. Any other key no owner declares is still refused (a typo of
    github's resolveRole, a plugin's that is gone), and a retired one anywhere else."""
    left = {"groups": ["test"], "plugins": {"token-auth": {"resolveRole": "coder"}}}
    assert scopes.misplaced(left, "system", owners) == []
    assert scopes.misplaced({"plugins": {"github": {"resolveRol": "coder"}, "gone": {"x": 1}}}, "system", owners) == [
        '.plugins["github"].resolveRol belongs in the project group\'s settings', '.plugins["gone"].x belongs in the project\'s file']
    assert scopes.misplaced({"plugins": {"token-auth": {"enabled": True}}}, "system", owners) == [
        '.plugins["token-auth"].enabled belongs in the project\'s file']
    assert scopes.misplaced({"plugins": {"token-auth": {"resolveRole": "coder"}}}, "role", owners) == [
        '.plugins["token-auth"].resolveRole belongs in the project\'s file']
    assert "token-auth" not in scopes.merge({"system": left}, owners).get("plugins", {})
    sb.config({"plugins": {"git-workspace": {"repo": "https://github.com/o/r"}}})
    system = json.loads((sb.tmp / "settings.json").read_text())
    (sb.tmp / "settings.json").write_text(json.dumps({**system, "plugins": {"token-auth": {"resolveRole": "coder"}}}))
    project = config.load_project(sb._env({}))
    assert "token-auth" not in project.config["plugins"]


def test_an_agents_and_its_profiles_settings_are_refused_outside_their_files_naming_them(owners):
    """CFG-18: a project's file sets no agent, no version, nothing of a profile; the machine's sets a
    profile's settings only in a profile."""
    assert scopes.misplaced({"group": "g", "agent": "copilot", "agentVersion": "1", "agents": {"claude": {"env": {}}}, "model": "opus"},
                            "project", owners) == [".agent belongs in the project group's settings",
                                                   '.agentVersion belongs in an agent\'s profile (.agents["<agent>"].profiles in the sandbox\'s settings)',
                                                   '.agents["claude"].env belongs in an agent\'s profile (.agents["<agent>"].profiles in the sandbox\'s settings)',
                                                   ".model belongs in a role"]
    assert scopes.misplaced({"agents": {"claude": {"auth": "t", "homeMount": True, "profiles": [{"name": "a", "auth": "t"}]}}},
                            "system", owners) == ['.agents["claude"].auth belongs in an agent\'s profile (.agents["<agent>"].profiles in the sandbox\'s settings)']


def test_a_roles_part_is_what_it_sets_for_the_group(owners):
    work = {"plugins": {"token-auth": {"tokens": [{"kind": "github-app", "auth": "w"}]},
                        "git-workspace": {"branchPrefix": "bot", "branchGuard": False}}}
    role = {"briefing": "B", "groupSettings": {"work": work, "home": {}}}
    assert scopes.role_part(role, "work") == work
    assert scopes.role_part(role, "work") is not work  # a copy: the run's configuration is its own
    assert scopes.role_part(role, "home") == {}
    assert scopes.role_part(role, "other") == scopes.role_part({}, "work") == {}
    with pytest.raises(driver.Die, match="must be an object keyed by project group"):
        scopes.role_part({"groupSettings": []}, "work")
    with pytest.raises(driver.Die, match=r'\.groupSettings\["work"\] must be an object'):
        scopes.role_part({"groupSettings": {"work": []}}, "work")
    with pytest.raises(driver.Die, match=r'\.groupSettings\["work"\] holds settings only, not briefing, group'):
        scopes.role_part({"groupSettings": {"work": {"briefing": "B", "group": "g"}}}, "work")
    # The sandbox's own settings of scope "role" sit at its top level (where every other one is misplaced).
    assert scopes.role_part({"groupSettings": {"work": {"targetBranch": "develop"}}}, "work") == {"targetBranch": "develop"}
    assert scopes.misplaced({"targetBranch": "develop", "agent": "claude"}, "role", owners) == [".agent belongs in the project group's settings"]


def test_the_groups_are_the_systems_names():
    assert scopes.groups({}) == [] and scopes.groups({"groups": ["a", "b-2"]}) == ["a", "b-2"]
    for bad in ("a", ["a b"], [1]):
        with pytest.raises(driver.Die, match="must be a list of group names"):
            scopes.groups({"groups": bad})


# --- load_project: the run's configuration ---------------------------------------------------

def files(sb, project=None, roles=None, system=None, groups=None):
    """The run's files: the project's, the roles, the system's, and `groups`, {name: its settings}; the
    last three in the settings directory (SET-31), sb.tmp."""
    sb.env["PROJECT_CONFIG_FILE"] = str(sb.tmp / "project.json")
    for name, data in (("project.json", project), ("roles.json", roles), ("settings.json", system)):
        path = sb.tmp / name
        if data is not None:
            path.write_text(json.dumps(data))
    (sb.tmp / "groups").mkdir(exist_ok=True)
    for name, data in (groups or {}).items():
        (sb.tmp / "groups" / f"{name}.json").write_text(json.dumps(data))


WORK = {"groups": ["work", "home"], "plugins": {"ca-certs": {"dir": "/certs"}}}
TOKENS = {"work": [{"kind": "github-app", "auth": "w"}], "home": [{"kind": "github-app", "auth": "h"}]}


def per_group(tokens=TOKENS):
    """A role's "groupSettings": in each group its tokens there."""
    return {g: {"plugins": {"token-auth": {"tokens": t}}} for g, t in tokens.items()}


def git(**settings):
    """A group's settings: git-workspace's `settings`."""
    return {"plugins": {"git-workspace": settings}}


def passed(stage) -> dict:
    """What a host stage (the hosted fixture's) hands the container's environment."""
    return dict(e[len("env:"):].split("=", 1) for e in stage.spec.entries if e.startswith("env:"))


def test_the_run_takes_the_first_role_its_auth_for_the_projects_group_the_groups_and_the_systems_settings(sb, hosted):
    files(sb, {"group": "work", "plugins": {"git-workspace": {"baseBranch": "trunk"}}},
          {"coder": {"briefing": ["Write tests.", "Open a PR."], "groupSettings": per_group()},
           "reviewer": {"groupSettings": per_group({"home": TOKENS["home"]})}}, WORK,
          {"work": git(branchPrefix="coder"), "home": git(branchPrefix="home")})
    project = config.load_project(sb._env({}))
    assert (project.role, project.briefing, project.own) == ("coder", "Write tests.\nOpen a PR.", True)
    assert project.config == {"group": "work", "groups": ["work", "home"],
                              "plugins": {"git-workspace": {"baseBranch": "trunk", "branchPrefix": "coder"},
                                          "ca-certs": {"dir": "/certs"}, "token-auth": {"tokens": TOKENS["work"]}}}
    reviewer = config.load_project(sb._env({}), "reviewer")  # any project may be started as any role
    assert (reviewer.role, reviewer.briefing) == ("reviewer", "")
    assert "token-auth" not in reviewer.config["plugins"]  # it has none for this group
    assert reviewer.config["plugins"]["git-workspace"] == {"baseBranch": "trunk", "branchPrefix": "coder"}  # the group's, whatever the role
    run = sb.staged(said("GH_AUTH", "BASE_BRANCH", "CA_CERTS_DIR"), SANDBOX_ROLE="coder").ok()
    assert run.out.endswith("w trunk /certs\n")
    for role in ("coder", "reviewer"):
        assert passed(hosted("git-workspace", SANDBOX_ROLE=role))["BRANCH_PREFIX"] == "coder"


def test_a_roles_target_branch_for_the_projects_group_reaches_the_stages(sb):
    """targetBranch: what a role sets for each project group, as its tokens are; the project's own
    base branch stays the project's."""
    files(sb, {"group": "work", "plugins": {"git-workspace": {"baseBranch": "trunk"}}},
          {"coder": {"groupSettings": {"work": {"targetBranch": "develop"}, "home": {"targetBranch": "next"}}},
           "hotfix": {"groupSettings": {"work": {"targetBranch": "release"}}}}, WORK)
    staged = lambda role: sb.staged(said("BASE_BRANCH", "TARGET_BRANCH"), SANDBOX_ROLE=role).ok().out  # noqa: E731
    assert staged("coder").endswith("trunk develop\n")
    assert staged("hotfix").endswith("trunk release\n")


def test_a_project_can_keep_its_default_branch_whatever_its_groups_role_target(sb):
    """roleTargetBranch off: a project of the group with no such flow lands on its default branch;
    --set TARGET_BRANCH still names one for a run (#199)."""
    files(sb, {"group": "work", "roleTargetBranch": False},
          {"coder": {"groupSettings": {"work": {"targetBranch": "integration/{branch}"}}}}, WORK)
    env = sb._env({"SANDBOX_ROLE": "coder"})
    config.apply_settings(env, config.load_project(env))
    assert "TARGET_BRANCH" not in env
    config.apply_settings(env, config.load_project(env), {"TARGET_BRANCH": "develop"})
    assert env["TARGET_BRANCH"] == "develop"
    files(sb, {"group": "work", "roleTargetBranch": True},
          {"coder": {"groupSettings": {"work": {"targetBranch": "integration/{branch}"}}}}, WORK)
    assert sb.staged(said("TARGET_BRANCH"), SANDBOX_ROLE="coder").ok().out.endswith("integration/{branch}\n")


def test_a_target_branch_is_refused_in_a_groups_file(sb):
    files(sb, {"group": "work"}, {}, WORK, {"work": {"targetBranch": "develop"}})
    sb.staged().dies("targetBranch belongs in a role")


def test_another_group_takes_the_roles_settings_and_its_own(sb, hosted):
    files(sb, {"group": "home"}, {"coder": {"groupSettings": per_group()}}, WORK, {"work": git(userName="W"), "home": git(userName="H")})
    plugins = config.load_project(sb._env({})).config["plugins"]
    assert plugins["token-auth"] == {"tokens": TOKENS["home"]} and plugins["git-workspace"] == {"userName": "H"}
    assert passed(hosted("git-workspace"))["GIT_USER_NAME"] == "H"


def test_without_roles_a_project_runs_as_none(sb):
    files(sb, {"group": "work"}, {}, {"groups": ["work"]})
    project = config.load_project(sb._env({}))
    assert (project.role, project.config) == ("", {"group": "work", "groups": ["work"]})  # no group file: nothing of it


def test_a_run_without_a_projects_file_takes_a_roles_briefing_but_no_authentication(sb):
    files(sb, None, {"coder": {"briefing": "B", "groupSettings": per_group()}}, {})
    sb.env["PROJECT_CONFIG_FILE"] = ""
    project = config.load_project(sb._env({}), "coder")
    assert (project.briefing, project.config) == ("B", None)


@pytest.mark.parametrize("project, roles, asked, message, groups", [
    ({"group": "work"}, {"coder": {}}, "reviewer", "No role 'reviewer'", None),
    ({}, {}, "", ".group must name one of the project groups", None),
    ({"group": "nope"}, {}, "", ".group must name one of the project groups in", None),
    ({"group": "work"}, {"coder": {"groupSettings": {"work": "x"}}}, "", "Role 'coder' in", None),
    ({"group": "work"}, {"coder": {"groupSettings": {"work": git(baseBranch="x")}}}, "",
     "baseBranch belongs in the project's file", None),  # the repo's, not who works on it
    ({"group": "work"}, {"coder": {"groupSettings": {"work": git(branchPrefix="x")}}}, "",
     "branchPrefix belongs in the project group's settings", None),  # the group's, whatever the role
    ({"group": "work", "plugins": {"git-workspace": {"branchPrefix": "p"}}}, {}, "", ".branchPrefix belongs in the project group's", None),
    ({"group": "work"}, {}, "", "Group 'work' settings", {"work": git(baseBranch="x")}),
    ({"group": "work"}, {}, "", "baseBranch belongs in the project's file", {"work": git(baseBranch="x")}),
    ({"group": "work"}, {}, "", "Group 'work' settings", {"work": []}),
    ({"group": "work", "agent": "claude", "briefing": "B"}, {}, "", ".briefing belongs in a role", None),
    ({"group": "work"}, {"bad name": {}}, "", "'bad name' is not a role name", None),
    ({"group": "work"}, {"coder": []}, "", ".coder must be an object", None),
    ({"group": "work"}, [], "", "must be a JSON object", None),
])
def test_what_a_run_refuses(sb, project, roles, asked, message, groups):
    files(sb, project, roles, WORK, groups)
    with pytest.raises(driver.Die, match=message.replace("(", r"\(").replace(".", r"\.")):
        config.load_project(sb._env({}), asked)


def test_the_systems_settings_hold_only_system_keys(sb):
    files(sb, {}, {}, {"plugins": {"token-auth": {"tokens": []}}})
    with pytest.raises(driver.Die, match="belongs in a role"):
        config.load_project(sb._env({}))
    files(sb, {}, {}, {"groups": "work"})
    with pytest.raises(driver.Die, match="must be a list of group names"):
        config.load_project(sb._env({}))


def test_the_files_are_in_the_settings_directory_at_their_fixed_names(sb):
    """SET-31: SANDBOX_SETTINGS_DIR, default ~/.config/claude-sandbox; XDG_CONFIG_HOME,
    SANDBOX_ROLES_FILE, SANDBOX_SETTINGS_FILE and SANDBOX_GROUPS_DIR name nothing."""
    env = {"HOME": "/home/u", "XDG_CONFIG_HOME": "/x", "SANDBOX_ROLES_FILE": "/r.json", "SANDBOX_SETTINGS_FILE": "/s.json",
           "SANDBOX_GROUPS_DIR": "/g"}
    assert (str(scopes.roles_file(env)), str(scopes.system_file(env)), str(scopes.group_file(env, "w"))) == (
        "/home/u/.config/claude-sandbox/roles.json", "/home/u/.config/claude-sandbox/settings.json",
        "/home/u/.config/claude-sandbox/groups/w.json")
    env["SANDBOX_SETTINGS_DIR"] = "/d"
    assert (str(scopes.roles_file(env)), str(scopes.system_file(env)), str(scopes.group_file(env, "w"))) == (
        "/d/roles.json", "/d/settings.json", "/d/groups/w.json")


def test_AUTH_24_a_relative_settings_directory_is_taken_as_an_absolute_path(tmp_path, monkeypatch):
    """AUTH-24: the host stages are handed it so; it is taken from the working directory."""
    monkeypatch.chdir(tmp_path)
    assert scopes.settings_dir({"SANDBOX_SETTINGS_DIR": "conf"}) == tmp_path / "conf"
    assert scopes.settings_dir({"HOME": "/home/u"}) == Path("/home/u/.config/claude-sandbox")


# --- the agent's profiles (SET-45..52, SET-54) ------------------------------------------------

PROFILES = {"groups": ["work"], "agents": {"claude": {"homeMount": True, "profiles": [
    {"name": "login", "env": {"OTHER": "1"}},
    {"name": "team", "auth": "team-token", "agentVersion": "2.0.1", "env": {"MY_FLAG": "1"}}]}}}


def test_a_group_runs_its_agent_with_the_profile_it_names(sb):
    """SET-45, SET-46, SET-48, SET-49: the group's agent; the profile laid in where each setting is
    declared (the sandbox's agentVersion at the top, the agent's in its section)."""
    files(sb, {"group": "work"}, {}, PROFILES, {"work": {"agent": "claude", "agentProfile": "team"}})
    env = sb._env({})
    team = config.load_project(env)
    assert (team.agent, team.profile, team.config["agentVersion"]) == ("claude", "team", "2.0.1")
    config.apply_settings(env, team)
    assert (env["AGENT"], env["CLAUDE_AUTH"], env["AGENT_VERSION"]) == ("claude", "team-token", "2.0.1")
    assert json.loads(env["CLAUDE_ENV"]) == {"MY_FLAG": "1"}  # SET-55: the claude agent's own, a profile's too; not the other profile's


def test_a_group_naming_no_profile_runs_on_the_defaults_even_if_the_agent_has_profiles(sb):
    """SET-50, SET-52: nothing laid in, not even the agent's first profile; its login is the machine's."""
    files(sb, {"group": "work"}, {}, PROFILES, {"work": {}})
    env = sb._env({})
    project = config.load_project(env)
    assert (project.agent, project.profile, project.config["agents"]["claude"]) == ("claude", "", PROFILES["agents"]["claude"])
    config.apply_settings(env, project)
    assert env["AGENT"] == "claude" and "CLAUDE_ENV" not in env and "CLAUDE_AUTH" not in env


def test_an_agent_without_profiles_runs_on_the_defaults(sb):
    """SET-50, SET-52: nothing laid in; the agent's login (homeMount) is the machine's."""
    files(sb, {"group": "work"}, {}, PROFILES, {"work": {"agent": "copilot"}})
    env = sb._env({})
    project = config.load_project(env)
    assert (project.agent, project.profile) == ("copilot", "")
    config.apply_settings(env, project)
    assert env["AGENT"] == "copilot" and "COPILOT_AUTH" not in env and "AGENT_VERSION" not in env


def test_a_profile_the_group_names_that_is_not_there_is_refused_naming_the_agents_profiles(sb):
    """SET-51."""
    files(sb, {"group": "work"}, {}, PROFILES, {"work": {"agentProfile": "gone"}})
    with pytest.raises(driver.Die, match=r"the profile 'gone' of the claude agent.*\(its profiles: login, team\)"):
        config.load_project(sb._env({}))
    files(sb, {"group": "work"}, {}, PROFILES, {"work": {"agent": "copilot", "agentProfile": "login"}})
    with pytest.raises(driver.Die, match=r"its profiles: none"):
        config.load_project(sb._env({}))


@pytest.mark.parametrize("profiles, message", [
    ([{"name": ""}], r"profiles\[0\]\.name must be 1 to 64 letters"),
    ([{"name": "a b"}], r"profiles\[0\]\.name must be 1 to 64"),
    ([{"name": "x" * 65}], r"profiles\[0\]\.name must be 1 to 64"),
    ([{}], r"profiles\[0\]\.name must be"),
    ([{"name": "a"}, {"name": "a"}], "a second profile named 'a'"),
    ({"name": "a"}, "must be a list of profiles"),
    ([{"name": "a", "homeMount": True}], "holds homeMount, which is no setting of a profile"),
])
def test_a_profile_badly_named_or_named_twice_is_refused(sb, profiles, message):
    """SET-47, SET-46."""
    files(sb, {"group": "work"}, {}, {"groups": ["work"], "agents": {"claude": {"profiles": profiles}}}, {"work": {"agentProfile": "a"}})
    with pytest.raises(driver.Die, match=message):
        config.load_project(sb._env({}))
    assert config.PROFILE_NAME.fullmatch("A_b-9" + "x" * 59)


def test_a_resumed_run_keeps_the_agent_and_profile_it_started_with(sb):
    """SET-54: whatever the group names by then; a profile gone since is refused, none stays none."""
    files(sb, {"group": "work"}, {}, PROFILES, {"work": {"agent": "copilot"}})
    pinned = config.load_project(sb._env({}), pinned={"agent": "claude", "profile": "team"})
    assert (pinned.agent, pinned.profile, pinned.config["agent"]) == ("claude", "team", "claude")
    none = config.load_project(sb._env({}), pinned={"agent": "claude", "profile": ""})
    assert (none.agent, none.profile, "env" in none.config["agents"]["claude"]) == ("claude", "", False)
    with pytest.raises(driver.Die, match="The run was started with the profile 'old'"):
        config.load_project(sb._env({}), pinned={"agent": "claude", "profile": "old"})
    env = sb._env({})
    config.pin(env, "abc123", pinned)
    assert config.read_pinned(env, "abc123") == {"agent": "claude", "profile": "team", "model": "", "effort": ""}
    assert config.read_pinned(env, "def456") is None
    assert config.pinned_file(env, "abc123") == sb.home / ".local/state/claude-sandbox/runs/abc123.json"


# --- the role's model and reasoning effort (SET-75, SET-57..SET-64) ---------------------------------

def role_sets(group="work", **part):
    """roles.json with one role, "coder", setting `part` for `group`."""
    return {"coder": {"briefing": "B", "groupSettings": {group: part}}}


def test_the_role_sets_the_model_and_the_effort_per_project_group(sb):
    """SET-57, SET-58: at the top of the role's part for the group; the stages read AGENT_MODEL, AGENT_EFFORT."""
    files(sb, {"group": "work"}, {"coder": {"groupSettings": {"work": {"model": "claude-fable-5-2", "effort": "high"},
                                                               "home": {"model": "haiku", "effort": "low"}}}},
          {"groups": ["work", "home"]}, {"work": {"agent": "claude"}})
    env = sb._env({})
    project = config.load_project(env)
    assert (project.config["model"], project.config["effort"]) == ("claude-fable-5-2", "high")
    config.apply_settings(env, project)
    assert (env["AGENT_MODEL"], env["AGENT_EFFORT"]) == ("claude-fable-5-2", "high")
    files(sb, {"group": "work"}, role_sets(), {"groups": ["work"]})
    env = sb._env({})
    config.apply_settings(env, config.load_project(env))
    assert "AGENT_MODEL" not in env and "AGENT_EFFORT" not in env  # none: the agent's defaults (SET-59, SET-60)


def test_a_profiles_leftover_model_and_effort_are_ignored_without_a_word(sb, capsys):
    """SET-62: no refusal, no warning, no change to the file; the role's are the run's."""
    system = {"groups": ["work"], "agents": {"claude": {"profiles": [{"name": "old", "model": "opus", "effort": "max", "agentVersion": "2"}]},
                                             "deepseek": {"profiles": [{"name": "old", "model": "deepseek-v4-flash"}]}}}
    files(sb, {"group": "work"}, role_sets(effort="low"), system, {"work": {"agentProfile": "old"}})
    before = (sb.tmp / "settings.json").read_text()
    env = sb._env({})
    project = config.load_project(env)
    config.apply_settings(env, project)
    assert (env["AGENT_VERSION"], env["AGENT_EFFORT"], "AGENT_MODEL" in env) == ("2", "low", False)
    assert "model" not in project.config.get("agents", {}).get("claude", {}) and project.config["effort"] == "low"
    files(sb, {"group": "work"}, role_sets(), None, {"work": {"agent": "deepseek", "agentProfile": "old"}})
    env = sb._env({})
    config.apply_settings(env, config.load_project(env))
    assert "AGENT_MODEL" not in env and "DEEPSEEK_MODEL" not in env
    assert (sb.tmp / "settings.json").read_text() == before and capsys.readouterr() == ("", "")


@pytest.mark.parametrize("effort", ["turbo", "", "HIGH", 3])
def test_an_effort_that_is_not_a_level_is_refused_naming_the_levels(sb, effort):
    """SET-61."""
    files(sb, {"group": "work"}, role_sets(effort=effort), {"groups": ["work"]})
    with pytest.raises(driver.Die, match=r"Role 'coder' in .*\.groupSettings\[\"work\"\]: \.effort must be one of: "
                                         r"low, medium, high, xhigh, max"):
        config.load_project(sb._env({}))


@pytest.mark.parametrize("agent, part, refused", [
    ("copilot", {"effort": "high"}, "effort"),
    ("copilot", {"model": "gpt-5"}, "model"),
    ("deepseek", {"effort": "high"}, "effort"),
    ("deepseek", {"model": "deepseek-v4-flash"}, None),
    ("claude", {"model": "opus", "effort": "max"}, None),
])
def test_a_model_or_effort_for_an_agent_that_takes_none_is_refused_naming_it(sb, agent, part, refused):
    """SET-64: claude takes both, deepseek a model, copilot neither."""
    files(sb, {"group": "work"}, role_sets(**part), {"groups": ["work"]}, {"work": {"agent": agent}})
    if refused is None:
        assert config.load_project(sb._env({})).agent == agent
        return
    with pytest.raises(driver.Die, match=rf"\.{refused} is set, but the {agent} agent takes no {refused}"):
        config.load_project(sb._env({}))


def test_a_model_name_that_is_no_name_is_refused(sb):
    files(sb, {"group": "work"}, role_sets(model="opus; rm -rf /"), {"groups": ["work"]})
    with pytest.raises(driver.Die, match=r"\.model is not a model name"):
        config.load_project(sb._env({}))


def test_a_resumed_run_keeps_the_model_and_effort_it_started_with(sb):
    """SET-75: whatever the role sets by then; one started on none stays on none (the agent's defaults)."""
    files(sb, {"group": "work"}, role_sets(model="claude-fable-5-2", effort="high"), {"groups": ["work"]})
    env = sb._env({})
    started = config.load_project(env)
    config.pin(env, "abc123", started)
    assert config.read_pinned(env, "abc123") == {"agent": "claude", "profile": "", "model": "claude-fable-5-2", "effort": "high"}
    files(sb, {"group": "work"}, role_sets(model="haiku", effort="low"))
    resumed = config.load_project(env, pinned=config.read_pinned(env, "abc123"), chat=False)  # on a terminal
    assert (resumed.config["model"], resumed.config["effort"]) == ("claude-fable-5-2", "high")
    config.apply_settings(env, resumed)
    assert (env["AGENT_MODEL"], env["AGENT_EFFORT"]) == ("claude-fable-5-2", "high")
    for chat in (False, True):
        none = config.load_project(sb._env({}), pinned={"agent": "claude", "profile": "", "model": "", "effort": ""}, chat=chat)
        assert "model" not in none.config and "effort" not in none.config


def test_a_resumed_chat_starts_on_its_roles_current_model_and_is_told_the_one_it_started_on(sb):
    """SET-75, WEB-219: behind the chat bridge the model it started on is a command (last_model), so a
    model no longer offered is a warning and the agent stays on the role's current one, else its
    default; the effort it started with is laid in as before."""
    files(sb, {"group": "work"}, role_sets(model="haiku", effort="low"), {"groups": ["work"]})
    pinned = {"agent": "claude", "profile": "", "model": "claude-fable-5-2", "effort": "high"}
    resumed = config.load_project(sb._env({}), pinned=pinned)
    assert (resumed.config["model"], resumed.config["effort"]) == ("haiku", "high")
    assert config.last_model(pinned) == "claude-fable-5-2"
    assert config.last_model({**pinned, "picked": {"model": "sonnet"}}) == "sonnet"  # the later pick wins
    assert config.last_model({**pinned, "model": ""}) is None and config.last_model(None) is None  # the agent's default
    files(sb, {"group": "work"}, role_sets(), {"groups": ["work"]})
    assert "model" not in config.load_project(sb._env({}), pinned=pinned).config  # no role model: the agent's default


def test_a_pick_in_the_composer_is_kept_with_the_run_and_its_start_pin_keeps_it(sb):
    """WEB-216, WEB-217, SET-75: beside what the run started with, the last pick of each winning;
    never in roles.json."""
    files(sb, {"group": "work"}, role_sets(model="claude-fable-5-2"), {"groups": ["work"]})
    env = sb._env({})
    roles = (sb.tmp / "roles.json").read_text()
    config.pick(env, "abc123", "effort", "low")  # before run.sh pinned what it starts with: kept
    config.pin(env, "abc123", config.load_project(env))
    config.pick(env, "abc123", "model", "sonnet")
    config.pick(env, "abc123", "model", "haiku")
    assert config.read_pinned(env, "abc123") == {"agent": "claude", "profile": "", "model": "claude-fable-5-2", "effort": "",
                                                "picked": {"effort": "low", "model": "haiku"}}
    assert config.read_picked(env, "abc123") == {"effort": "low", "model": "haiku"}
    assert (sb.tmp / "roles.json").read_text() == roles  # WEB-217: no pick reaches roles.json
    assert config.read_picked(env, "def456") == {}
    config.pinned_file(env, "def456").write_text(json.dumps({"picked": {"model": "a\nb", "effort": "max", "agent": "x"}}))
    assert config.read_picked(env, "def456") == {"effort": "max"}  # edited by hand: what is no name left out
    for key, value in (("agent", "copilot"), ("model", ""), ("model", "a\nb"), ("model", "x" * 201), ("effort", "High")):
        with pytest.raises(ValueError):
            config.pick(env, "abc123", key, value)
    assert config.read_picked(env, "abc123") == {"effort": "low", "model": "haiku"}
    assert (sb.tmp / "roles.json").read_text() == roles  # WEB-217: no pick reaches roles.json


def test_a_resumed_run_that_kept_no_agent_runs_on_what_its_composer_picked(sb):
    """SET-75 (with SET-73): no agent and no profile kept, a model and an effort picked since: on a
    terminal it runs on them over the role's; behind the chat bridge they reach the agent from
    sessions.py, so the role's stay laid in; nothing picked: the role's."""
    files(sb, {"group": "work"}, role_sets(model="haiku", effort="low"), {"groups": ["work"]})
    picked = {"model": "opus", "effort": "max"}
    terminal = config.load_project(sb._env({}), chat=False, picked=picked)
    assert (terminal.config["model"], terminal.config["effort"]) == ("opus", "max")
    chat = config.load_project(sb._env({}), picked=picked)
    assert (chat.config["model"], chat.config["effort"]) == ("haiku", "low")
    none = config.load_project(sb._env({}), chat=False, picked={})
    assert (none.config["model"], none.config["effort"]) == ("haiku", "low")


def test_a_resumed_chat_whose_model_was_picked_starts_on_its_roles_current_one(sb):
    """WEB-219: the pick reaches the chat bridge as a command, which warns of a model no longer offered
    and leaves the agent on the one it started on: the role's current model, else its default. The
    effort it started with stays, the picked one following as a command too."""
    files(sb, {"group": "work"}, role_sets(model="haiku", effort="low"), {"groups": ["work"]})
    pinned = {"agent": "claude", "profile": "", "model": "claude-fable-5-2", "effort": "high", "picked": {"model": "sonnet", "effort": "max"}}
    resumed = config.load_project(sb._env({}), pinned=pinned)
    assert (resumed.config["model"], resumed.config["effort"]) == ("haiku", "high")
    files(sb, {"group": "work"}, role_sets(), {"groups": ["work"]})
    assert "model" not in config.load_project(sb._env({}), pinned=pinned).config  # the agent's default
    # On a terminal no command reaches the agent: the picks it takes are laid in.
    terminal = config.load_project(sb._env({}), pinned=pinned, chat=False)
    assert (terminal.config["model"], terminal.config["effort"]) == ("sonnet", "max")
    # One that is no setting's value (a DeepSeek model's id is JSON) is left out rather than refused.
    odd = {**pinned, "picked": {"model": '["deepseek-official","v4"]'}}
    assert config.load_project(sb._env({}), pinned=odd, chat=False).config["model"] == "claude-fable-5-2"


def test_a_pick_of_what_the_agent_takes_no_setting_for_is_left_to_its_chat_bridge(sb):
    """SET-64: DeepSeek takes no effort from the role, so a picked one is never laid in its settings
    (which would be refused): it reaches the agent as a command only."""
    files(sb, {"group": "work"}, role_sets(), {"groups": ["work"]}, {"work": {"agent": "deepseek"}})
    pinned = {"agent": "deepseek", "profile": "", "model": "", "effort": "", "picked": {"effort": "high", "model": "deepseek-v4-flash"}}
    terminal = config.load_project(sb._env({}), pinned=pinned, chat=False)
    assert "effort" not in terminal.config and terminal.config["model"] == "deepseek-v4-flash"


def test_a_run_resumed_that_kept_no_model_or_effort_takes_its_roles_current_ones(sb):
    """SET-63: started before runs kept them."""
    files(sb, {"group": "work"}, role_sets(model="haiku", effort="low"), {"groups": ["work"]})
    resumed = config.load_project(sb._env({}), pinned={"agent": "claude", "profile": ""})
    assert (resumed.config["model"], resumed.config["effort"]) == ("haiku", "low")
    files(sb, {"group": "work"}, role_sets(), {"groups": ["work"]})
    resumed = config.load_project(sb._env({}), pinned={"agent": "claude", "profile": ""})
    assert "model" not in resumed.config and "effort" not in resumed.config  # else the agent's defaults


def test_a_groups_agent_and_profile_are_what_its_models_are_listed_with(sb):
    """WEB-188: the group's agent, its profile's settings; no project, no role."""
    files(sb, None, role_sets(effort="max"), PROFILES, {"work": {"agent": "claude", "agentProfile": "team"}})
    project = config.load_group_agent(sb._env({}), "work")
    assert (project.agent, project.profile, project.config["agents"]["claude"]["auth"]) == ("claude", "team", "team-token")
    assert "effort" not in project.config and config.group_agent(sb._env({}), "work") == "claude"
    assert config.group_agent(sb._env({}), "nogroupfile") == "claude"
    with pytest.raises(driver.Die, match="No project group 'gone'"):
        config.load_group_agent(sb._env({}), "gone")
