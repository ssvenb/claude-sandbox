"""src/orchestrator/scopes.py and config.load_project: the files a run's configuration is made in
(the system's, the project's, and what its role sets for the project's group), each
key in the one its manifest says."""
import json

import pytest
from support.harness import orchestrator

from orchestrator import config, scopes


@pytest.fixture
def owners(sb):
    return config.declared(sb.env)


def test_each_setting_has_the_scope_its_manifest_declares(owners):
    at = lambda *path: scopes.scope_at(path, owners)  # noqa: E731
    assert at("repo") == at("group") == "project"
    assert at("groups") == "system"
    assert at("briefing") == at("label") == at("description") == at("groupSettings") == "role"
    assert at("agent") == at("agentVersion") == "project"
    assert at("agents", "claude", "effort") == at("agents", "claude", "model") == "project"
    assert at("agents", "claude", "homeDir") == at("agents", "claude", "homeMount") == "system"  # a setting's own scope
    assert at("agents", "claude", "auth") == at("agents", "copilot", "auth") == "system"
    assert at("plugins", "agent-status", "webhook") == at("plugins", "agent-status", "enabled") == "project"
    assert at("plugins", "token-auth", "tokens") == "role"  # what a role assigns per group
    assert at("plugins", "token-auth", "enabled") == "project"
    assert at("plugins", "git-workspace", "baseBranch") == at("plugins", "git-workspace", "enabled") == "project"
    for key in ("branchGuard", "branchPrefix", "userName", "userEmail"):  # who works on the repo: the role's
        assert at("plugins", "git-workspace", key) == "role", key
    assert at("plugins", "upstream-proxy", "routes") == at("plugins", "permissions", "sudo") == "project"
    assert at("plugins", "vs-code", "cleanup") == at("plugins", "vs-code", "enabled") == "project"
    assert at("plugins", "nobody", "x") == at("whatever") == "project"   # undeclared: the project's


def test_split_and_merge_are_each_others_inverse(owners):
    whole = {"repo": "/r", "group": "work", "agent": "claude", "groups": ["work"],
             "agents": {"claude": {"effort": "high", "homeDir": "/h"}},
             "plugins": {"token-auth": {"tokens": []}, "git-workspace": {"baseBranch": "main", "branchGuard": False},
                         "ca-certs": {"enabled": True}}}
    parts = scopes.split(whole, owners)
    assert parts == {
        "system": {"groups": ["work"], "agents": {"claude": {"homeDir": "/h"}}, "plugins": {"ca-certs": {"enabled": True}}},
        "role": {"plugins": {"token-auth": {"tokens": []}, "git-workspace": {"branchGuard": False}}},
        "project": {"repo": "/r", "group": "work", "agent": "claude", "agents": {"claude": {"effort": "high"}},
                    "plugins": {"git-workspace": {"baseBranch": "main"}}}}
    assert scopes.merge(parts, owners) == whole


def test_merge_takes_from_each_file_only_its_own_keys(owners):
    merged = scopes.merge({"project": {"agent": "copilot", "plugins": {"token-auth": {"tokens": [1]}}},
                           "role": {"agent": "claude", "plugins": {"token-auth": {"tokens": [2]}}}, "system": {}}, owners)
    assert merged == {"agent": "copilot", "plugins": {"token-auth": {"tokens": [2]}}}


def test_misplaced_keys_are_named_with_the_file_they_belong_in(owners):
    assert scopes.misplaced({"briefing": "B", "plugins": {"token-auth": {"tokens": []}}, "repo": "x"}, "project", owners) == [
        ".briefing belongs in a role", '.plugins["token-auth"].tokens belongs in a role']
    assert scopes.misplaced({"plugins": {"git-workspace": {"userName": "Bot"}}}, "project", owners) == [
        '.plugins["git-workspace"].userName belongs in a role']
    assert scopes.misplaced({"repo": "x", "groups": []}, "system", owners) == [".repo belongs in the project's file"]
    assert scopes.misplaced({"groups": []}, "project", owners) == [".groups belongs in the sandbox's settings"]


def test_a_roles_part_is_what_it_sets_for_the_group(owners):
    work = {"plugins": {"token-auth": {"tokens": [{"kind": "github-app", "auth": "w"}]},
                        "git-workspace": {"branchPrefix": "bot", "branchGuard": False}}}
    role = {"briefing": "B", "groupSettings": {"work": work, "home": {}}}
    assert scopes.role_part(role, "work") == work
    assert scopes.role_part(role, "work") is not work  # a copy: the run's configuration is its own
    assert scopes.role_part(role, "home") == {}
    assert scopes.role_part(role, "other") == scopes.role_part({}, "work") == {}
    with pytest.raises(orchestrator.Die, match="must be an object keyed by project group"):
        scopes.role_part({"groupSettings": []}, "work")
    with pytest.raises(orchestrator.Die, match=r'\.groupSettings\["work"\] must be an object'):
        scopes.role_part({"groupSettings": {"work": []}}, "work")
    with pytest.raises(orchestrator.Die, match=r'\.groupSettings\["work"\] holds only agents and plugins, not briefing'):
        scopes.role_part({"groupSettings": {"work": {"briefing": "B"}}}, "work")


def test_the_groups_are_the_systems_names():
    assert scopes.groups({}) == [] and scopes.groups({"groups": ["a", "b-2"]}) == ["a", "b-2"]
    for bad in ("a", ["a b"], [1]):
        with pytest.raises(orchestrator.Die, match="must be a list of group names"):
            scopes.groups({"groups": bad})


# --- load_project: the run's configuration ---------------------------------------------------

def files(sb, project=None, roles=None, system=None):
    for name, data, var in (("project.json", project, "PROJECT_CONFIG_FILE"), ("roles.json", roles, "SANDBOX_ROLES_FILE"),
                            ("settings.json", system, "SANDBOX_SETTINGS_FILE")):
        path = sb.tmp / name
        if data is not None:
            path.write_text(json.dumps(data))
        sb.env[var] = str(path)


WORK = {"groups": ["work", "home"], "plugins": {"ca-certs": {"dir": "/certs"}}}
TOKENS = {"work": [{"kind": "github-app", "auth": "w"}], "home": [{"kind": "github-app", "auth": "h"}]}


def per_group(tokens=TOKENS, **git):
    """A role's "groupSettings": in each group its tokens there, and git-workspace's `git` settings for it."""
    return {g: {"plugins": {"token-auth": {"tokens": t}, **({"git-workspace": git[g]} if g in git else {})}}
            for g, t in tokens.items()}


def test_the_run_takes_the_first_role_its_auth_for_the_projects_group_and_the_systems_settings(sb):
    files(sb, {"group": "work", "plugins": {"git-workspace": {"baseBranch": "trunk"}}},
          {"coder": {"briefing": ["Write tests.", "Open a PR."], "groupSettings": per_group(work={"branchPrefix": "coder"})},
           "reviewer": {"groupSettings": per_group({"home": TOKENS["home"]})}}, WORK)
    project = config.load_project(sb._env({}))
    assert (project.role, project.briefing, project.own) == ("coder", "Write tests.\nOpen a PR.", True)
    assert project.config == {"group": "work", "groups": ["work", "home"],
                              "plugins": {"git-workspace": {"baseBranch": "trunk", "branchPrefix": "coder"},
                                          "ca-certs": {"dir": "/certs"}, "token-auth": {"tokens": TOKENS["work"]}}}
    reviewer = config.load_project(sb._env({}), "reviewer")  # any project may be started as any role
    assert (reviewer.role, reviewer.briefing) == ("reviewer", "")
    assert "token-auth" not in reviewer.config["plugins"]  # it has none for this group
    assert reviewer.config["plugins"]["git-workspace"] == {"baseBranch": "trunk"}
    run = sb.staged('echo "$GH_AUTH $BASE_BRANCH $CA_CERTS_DIR"', SANDBOX_ROLE="coder").ok()
    assert run.out.endswith("w trunk /certs\n")
    assert sb.plugin("git-workspace", HOST_CWD="", SANDBOX_ROLE="coder").ok().env["BRANCH_PREFIX"] == "coder"
    assert "BRANCH_PREFIX" not in sb.plugin("git-workspace", HOST_CWD="", SANDBOX_ROLE="reviewer").ok().env


def test_another_group_takes_the_roles_settings_of_its_own(sb):
    files(sb, {"group": "home"}, {"coder": {"groupSettings": per_group(work={"userName": "W"}, home={"userName": "H"})}}, WORK)
    plugins = config.load_project(sb._env({})).config["plugins"]
    assert plugins["token-auth"] == {"tokens": TOKENS["home"]} and plugins["git-workspace"] == {"userName": "H"}
    assert sb.plugin("git-workspace", HOST_CWD="").ok().env["GIT_USER_NAME"] == "H"


def test_without_roles_a_project_runs_as_none(sb):
    files(sb, {"group": "work", "repo": ""}, {}, {"groups": ["work"]})
    project = config.load_project(sb._env({}))
    assert (project.role, project.config) == ("", {"group": "work", "repo": "", "groups": ["work"]})


def test_a_run_without_a_projects_file_takes_a_roles_briefing_but_no_authentication(sb):
    files(sb, None, {"coder": {"briefing": "B", "groupSettings": per_group()}}, {})
    sb.env["PROJECT_CONFIG_FILE"] = ""
    project = config.load_project(sb._env({}), "coder")
    assert (project.briefing, project.config) == ("B", None)


@pytest.mark.parametrize("project, roles, asked, message", [
    ({"group": "work"}, {"coder": {}}, "reviewer", "No role 'reviewer'"),
    ({}, {}, "", ".group must name one of the project groups"),
    ({"group": "nope"}, {}, "", ".group must name one of the project groups in"),
    ({"group": "work"}, {"coder": {"groupSettings": {"work": "x"}}}, "", "Role 'coder' in"),
    ({"group": "work"}, {"coder": {"groupSettings": {"work": {"plugins": {"git-workspace": {"baseBranch": "x"}}}}}}, "",
     "baseBranch belongs in the project's file"),  # the repo's, not who works on it
    ({"group": "work", "plugins": {"git-workspace": {"branchPrefix": "p"}}}, {}, "", ".branchPrefix belongs in a role"),
    ({"group": "work", "agent": "claude", "briefing": "B"}, {}, "", ".briefing belongs in a role"),
    ({"group": "work"}, {"bad name": {}}, "", "'bad name' is not a role name"),
    ({"group": "work"}, {"coder": []}, "", ".coder must be an object"),
    ({"group": "work"}, [], "", "must be a JSON object"),
])
def test_what_a_run_refuses(sb, project, roles, asked, message):
    files(sb, project, roles, WORK)
    with pytest.raises(orchestrator.Die, match=message.replace("(", r"\(").replace(".", r"\.")):
        config.load_project(sb._env({}), asked)


def test_the_systems_settings_hold_only_system_keys(sb):
    files(sb, {}, {}, {"plugins": {"token-auth": {"tokens": []}}})
    with pytest.raises(orchestrator.Die, match="belongs in a role"):
        config.load_project(sb._env({}))
    files(sb, {}, {}, {"groups": "work"})
    with pytest.raises(orchestrator.Die, match="must be a list of group names"):
        config.load_project(sb._env({}))


def test_the_files_are_next_to_the_authentications_by_default(sb):
    env = {"HOME": "/home/u"}
    assert (str(scopes.roles_file(env)), str(scopes.system_file(env))) == (
        "/home/u/.config/claude-sandbox/roles.json", "/home/u/.config/claude-sandbox/settings.json")
    assert str(scopes.roles_file({**env, "XDG_CONFIG_HOME": "/x", "SANDBOX_ROLES_FILE": ""})) == "/x/claude-sandbox/roles.json"
    assert str(scopes.system_file({"SANDBOX_SETTINGS_FILE": "/s.json"})) == "/s.json"
