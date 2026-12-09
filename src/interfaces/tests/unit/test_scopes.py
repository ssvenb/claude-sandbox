"""src/interfaces/driver/host/scopes.py and config.load_project: the files a run's configuration is made in
(the system's, the project's, its group's, and what its role sets for that group), each
key in the one its manifest says."""
import json

import pytest
from support.harness import driver

from interfaces.driver.host import config, scopes


@pytest.fixture
def owners(sb):
    return config.declared(sb.env)


def test_each_setting_has_the_scope_its_manifest_declares(owners):
    at = lambda *path: scopes.scope_at(path, owners)  # noqa: E731
    assert at("group") == at("plugins", "git-workspace", "repo") == "project"
    assert at("groups") == "system"
    assert scopes.OWN_KEYS["group"] == ()  # a group's file holds declared settings alone
    assert at("briefing") == at("label") == at("description") == at("groupSettings") == "role"
    assert at("agent") == at("agentProfile") == "group"  # which agent a group runs, with which profile (SET-48, SET-49)
    assert at("agentVersion") == at("agents", "claude", "effort") == at("agents", "claude", "model") == "profile"
    assert at("agents", "claude", "auth") == at("agents", "copilot", "auth") == at("agents", "deepseek", "apiUrl") == "profile"
    assert at("agents", "claude", "homeDir") == at("agents", "claude", "homeMount") == "system"  # a setting's own scope
    assert at("agents", "claude", "profiles") == at("agents", "deepseek", "profiles") == "system"  # SET-45
    assert at("plugins", "agent-status", "webhook") == at("plugins", "agent-status", "enabled") == "project"
    assert at("plugins", "token-auth", "tokens") == "role"  # what a role assigns per group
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
             "agents": {"claude": {"effort": "high", "homeDir": "/h"}},
             "plugins": {"token-auth": {"tokens": []}, "git-workspace": {"repo": "u", "baseBranch": "main", "branchGuard": False},
                         "ca-certs": {"enabled": True}}}
    parts = scopes.split(whole, owners)
    assert parts == {
        "system": {"groups": ["work"], "agents": {"claude": {"homeDir": "/h"}}, "plugins": {"ca-certs": {"enabled": True}}},
        "group": {"agent": "claude", "plugins": {"git-workspace": {"branchGuard": False}}},
        "role": {"plugins": {"token-auth": {"tokens": []}}},
        "project": {"group": "work", "plugins": {"git-workspace": {"repo": "u", "baseBranch": "main"}}},
        "profile": {"agentVersion": "1", "agents": {"claude": {"effort": "high"}}}}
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


def test_an_agents_and_its_profiles_settings_are_refused_outside_their_files_naming_them(owners):
    """CFG-18: a project's file sets no agent, no version, nothing of a profile; the machine's sets a
    profile's settings only in a profile."""
    assert scopes.misplaced({"group": "g", "agent": "copilot", "agentVersion": "1", "agents": {"claude": {"model": "opus"}}},
                            "project", owners) == [".agent belongs in the project group's settings",
                                                   '.agentVersion belongs in an agent\'s profile (.agents["<agent>"].profiles in the sandbox\'s settings)',
                                                   '.agents["claude"].model belongs in an agent\'s profile (.agents["<agent>"].profiles in the sandbox\'s settings)']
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
    """The run's files: the project's, the roles, the system's, and `groups`, {name: its settings}."""
    for name, data, var in (("project.json", project, "PROJECT_CONFIG_FILE"), ("roles.json", roles, "SANDBOX_ROLES_FILE"),
                            ("settings.json", system, "SANDBOX_SETTINGS_FILE")):
        path = sb.tmp / name
        if data is not None:
            path.write_text(json.dumps(data))
        sb.env[var] = str(path)
    sb.env["SANDBOX_GROUPS_DIR"] = str(sb.tmp / "groups")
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


def test_the_run_takes_the_first_role_its_auth_for_the_projects_group_the_groups_and_the_systems_settings(sb):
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
    run = sb.staged('echo "$GH_AUTH $BASE_BRANCH $CA_CERTS_DIR"', SANDBOX_ROLE="coder").ok()
    assert run.out.endswith("w trunk /certs\n")
    for role in ("coder", "reviewer"):
        assert sb.plugin("git-workspace", SANDBOX_ROLE=role).ok().env["BRANCH_PREFIX"] == "coder"


def test_a_roles_target_branch_for_the_projects_group_reaches_the_stages(sb):
    """targetBranch: what a role sets for each project group, as its tokens are; the project's own
    base branch stays the project's."""
    files(sb, {"group": "work", "plugins": {"git-workspace": {"baseBranch": "trunk"}}},
          {"coder": {"groupSettings": {"work": {"targetBranch": "develop"}, "home": {"targetBranch": "next"}}},
           "hotfix": {"groupSettings": {"work": {"targetBranch": "release"}}}}, WORK)
    staged = lambda role: sb.staged('echo "$BASE_BRANCH $TARGET_BRANCH"', SANDBOX_ROLE=role).ok().out  # noqa: E731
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
    assert sb.staged('echo "$TARGET_BRANCH"', SANDBOX_ROLE="coder").ok().out.endswith("integration/{branch}\n")


def test_a_target_branch_is_refused_in_a_groups_file(sb):
    files(sb, {"group": "work"}, {}, WORK, {"work": {"targetBranch": "develop"}})
    sb.staged("true").dies("targetBranch belongs in a role")


def test_another_group_takes_the_roles_settings_and_its_own(sb):
    files(sb, {"group": "home"}, {"coder": {"groupSettings": per_group()}}, WORK, {"work": git(userName="W"), "home": git(userName="H")})
    plugins = config.load_project(sb._env({})).config["plugins"]
    assert plugins["token-auth"] == {"tokens": TOKENS["home"]} and plugins["git-workspace"] == {"userName": "H"}
    assert sb.plugin("git-workspace").ok().env["GIT_USER_NAME"] == "H"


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


def test_the_files_are_next_to_the_authentications_by_default(sb):
    env = {"HOME": "/home/u"}
    assert (str(scopes.roles_file(env)), str(scopes.system_file(env))) == (
        "/home/u/.config/claude-sandbox/roles.json", "/home/u/.config/claude-sandbox/settings.json")
    assert str(scopes.roles_file({**env, "XDG_CONFIG_HOME": "/x", "SANDBOX_ROLES_FILE": ""})) == "/x/claude-sandbox/roles.json"
    assert str(scopes.system_file({"SANDBOX_SETTINGS_FILE": "/s.json"})) == "/s.json"


# --- the agent's profiles (SET-45..52, SET-54) ------------------------------------------------

PROFILES = {"groups": ["work"], "agents": {"claude": {"homeMount": True, "profiles": [
    {"name": "login", "effort": "high"},
    {"name": "team", "auth": "team-token", "model": "opus", "agentVersion": "2.0.1", "env": {"MY_FLAG": "1"}}]}}}


def test_a_group_runs_its_agent_with_the_profile_it_names(sb):
    """SET-45, SET-46, SET-48, SET-49: the group's agent; the profile laid in where each setting is
    declared (the sandbox's agentVersion at the top, the agent's in its section)."""
    files(sb, {"group": "work"}, {}, PROFILES, {"work": {"agent": "claude", "agentProfile": "team"}})
    env = sb._env({})
    team = config.load_project(env)
    assert (team.agent, team.profile, team.config["agentVersion"]) == ("claude", "team", "2.0.1")
    config.apply_settings(env, team)
    assert (env["AGENT"], env["CLAUDE_AUTH"], env["CLAUDE_MODEL"], env["AGENT_VERSION"]) == ("claude", "team-token", "opus", "2.0.1")
    assert json.loads(env["CLAUDE_ENV"]) == {"MY_FLAG": "1"}  # SET-55: the claude agent's own, a profile's too
    assert "CLAUDE_EFFORT" not in env  # the other profile's


def test_a_group_naming_no_profile_runs_on_the_defaults_even_if_the_agent_has_profiles(sb):
    """SET-50, SET-52: nothing laid in, not even the agent's first profile; its login is the machine's."""
    files(sb, {"group": "work"}, {}, PROFILES, {"work": {}})
    env = sb._env({})
    project = config.load_project(env)
    assert (project.agent, project.profile, project.config["agents"]["claude"]) == ("claude", "", PROFILES["agents"]["claude"])
    config.apply_settings(env, project)
    assert env["AGENT"] == "claude" and "CLAUDE_EFFORT" not in env and "CLAUDE_AUTH" not in env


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
    assert (none.agent, none.profile, "effort" in none.config["agents"]["claude"]) == ("claude", "", False)
    with pytest.raises(driver.Die, match="The run was started with the profile 'old'"):
        config.load_project(sb._env({}), pinned={"agent": "claude", "profile": "old"})
    env = sb._env({})
    config.pin(env, "abc123", pinned)
    assert config.read_pinned(env, "abc123") == {"agent": "claude", "profile": "team"}
    assert config.read_pinned(env, "def456") is None
    assert config.pinned_file(env, "abc123") == sb.home / ".local/state/claude-sandbox/runs/abc123.json"
