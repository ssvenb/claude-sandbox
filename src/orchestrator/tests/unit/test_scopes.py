"""src/orchestrator/scopes.py and config.load_project: the three files a run's configuration is
made in (the system's, its role's, the project's), each key in the one its manifest says."""
import json

import pytest
from support.harness import orchestrator

from orchestrator import config, scopes


@pytest.fixture
def owners(sb):
    return config.declared(sb.env)


def test_each_setting_has_the_scope_its_manifest_declares(owners):
    at = lambda *path: scopes.scope_at(path, owners)  # noqa: E731
    assert at("repo") == at("roles") == "project"
    assert at("briefing") == at("label") == at("description") == "role"
    assert at("agent") == at("agentVersion") == "role"
    assert at("agents", "claude", "effort") == at("agents", "claude", "model") == "role"
    assert at("agents", "claude", "homeDir") == at("agents", "claude", "homeMount") == "system"  # a setting's own scope
    assert at("agents", "claude", "auth") == at("agents", "copilot", "auth") == "system"
    assert at("plugins", "agent-status", "webhook") == at("plugins", "agent-status", "enabled") == "role"
    assert at("plugins", "token-auth", "tokens") == at("plugins", "token-auth", "enabled") == "project"
    assert at("plugins", "git-workspace", "baseBranch") == at("plugins", "git-workspace", "enabled") == "project"
    assert at("plugins", "git-workspace", "branchGuard") == "role"
    assert at("plugins", "vs-code", "cleanup") == at("plugins", "vs-code", "enabled") == "role"
    assert at("plugins", "nobody", "x") == at("whatever") == "project"   # undeclared: the project's


def test_split_and_merge_are_each_others_inverse(owners):
    whole = {"repo": "/r", "roles": ["coder"], "agent": "claude", "briefing": "B",
             "agents": {"claude": {"effort": "high", "homeDir": "/h"}},
             "plugins": {"token-auth": {"tokens": []}, "git-workspace": {"baseBranch": "main", "branchGuard": False},
                         "ca-certs": {"enabled": True}}}
    parts = scopes.split(whole, owners)
    assert parts == {
        "system": {"agents": {"claude": {"homeDir": "/h"}}, "plugins": {"ca-certs": {"enabled": True}}},
        "role": {"agent": "claude", "briefing": "B", "agents": {"claude": {"effort": "high"}},
                 "plugins": {"git-workspace": {"branchGuard": False}}},
        "project": {"repo": "/r", "roles": ["coder"],
                    "plugins": {"token-auth": {"tokens": []}, "git-workspace": {"baseBranch": "main"}}}}
    assert scopes.merge(parts, owners) == whole


def test_merge_takes_from_each_file_only_its_own_keys(owners):
    merged = scopes.merge({"project": {"agent": "copilot", "plugins": {"project-setup": {"node": "22"}}},
                           "role": {"agent": "claude"}, "system": {}}, owners)
    assert merged == {"agent": "claude", "plugins": {"project-setup": {"node": "22"}}}


def test_misplaced_keys_are_named_with_the_file_they_belong_in(owners):
    assert scopes.misplaced({"agent": "claude", "plugins": {"permissions": {"sudo": True}}, "repo": "x"}, "project", owners) == [
        ".agent belongs in a role", '.plugins["permissions"].sudo belongs in a role']
    assert scopes.misplaced({"repo": "x", "plugins": {"token-auth": {"tokens": []}}}, "role", owners) == [
        ".repo belongs in the project's file", '.plugins["token-auth"].tokens belongs in the project\'s file']


# --- load_project: the run's configuration ---------------------------------------------------

def files(sb, project=None, roles=None, system=None):
    for name, data, var in (("project.json", project, "PROJECT_CONFIG_FILE"), ("roles.json", roles, "SANDBOX_ROLES_FILE"),
                            ("settings.json", system, "SANDBOX_SETTINGS_FILE")):
        path = sb.tmp / name
        if data is not None:
            path.write_text(json.dumps(data))
        sb.env[var] = str(path)


def test_the_run_takes_the_projects_first_role_and_the_systems_settings(sb):
    files(sb, {"roles": ["coder", "reviewer"], "plugins": {"git-workspace": {"baseBranch": "trunk"}}},
          {"coder": {"briefing": ["Write tests.", "Open a PR."], "agents": {"claude": {"effort": "high"}}},
           "reviewer": {"agents": {"claude": {"effort": "max"}}}},
          {"plugins": {"ca-certs": {"dir": "/certs"}}})
    project = config.load_project(sb._env({}))
    assert (project.role, project.briefing, project.own) == ("coder", "Write tests.\nOpen a PR.", True)
    assert project.config == {"roles": ["coder", "reviewer"], "briefing": ["Write tests.", "Open a PR."],
                               "agents": {"claude": {"effort": "high"}},
                               "plugins": {"git-workspace": {"baseBranch": "trunk"}, "ca-certs": {"dir": "/certs"}}}
    reviewer = config.load_project(sb._env({}), "reviewer")
    assert (reviewer.role, reviewer.briefing, reviewer.config["agents"]) == ("reviewer", "", {"claude": {"effort": "max"}})
    run = sb.staged('echo "$CLAUDE_EFFORT $BASE_BRANCH $CA_CERTS_DIR"', SANDBOX_ROLE="reviewer").ok()
    assert run.out.endswith("max trunk /certs\n")


def test_a_project_without_roles_runs_as_none(sb):
    files(sb, {"repo": ""}, {"coder": {"agent": "copilot"}})
    project = config.load_project(sb._env({}))
    assert (project.role, project.config) == ("", {"repo": ""})


def test_a_run_without_a_projects_file_may_take_any_role(sb):
    files(sb, None, {"coder": {"agent": "copilot"}})
    sb.env["PROJECT_CONFIG_FILE"] = ""
    assert config.load_project(sb._env({}), "coder").config == {"agent": "copilot"}
    assert config.load_project(sb._env({})).config is None


@pytest.mark.parametrize("project, roles, asked, message", [
    ({"roles": ["coder"]}, {"coder": {}}, "reviewer", "No role 'reviewer'"),
    ({"roles": ["coder"]}, {"coder": {}, "reviewer": {}}, "reviewer", "may not be started as 'reviewer': its roles are coder"),
    ({"roles": "coder"}, {"coder": {}}, "", "must be a list of role names"),
    ({"roles": ["coder"]}, {"coder": {"repo": "x"}}, "", "Role 'coder' in"),
    ({"agent": "claude"}, {}, "", ".agent belongs in a role"),
    ({}, {"bad name": {}}, "", "'bad name' is not a role name"),
    ({}, {"coder": []}, "", ".coder must be an object"),
    ({}, [], "", "must be a JSON object"),
])
def test_what_a_run_refuses(sb, project, roles, asked, message):
    files(sb, project, roles)
    with pytest.raises(orchestrator.Die, match=message.replace("(", r"\(").replace(".", r"\.")):
        config.load_project(sb._env({}), asked)


def test_the_systems_settings_hold_only_system_keys(sb):
    files(sb, {}, {}, {"plugins": {"permissions": {"sudo": True}}})
    with pytest.raises(orchestrator.Die, match="belongs in a role"):
        config.load_project(sb._env({}))


def test_the_files_are_next_to_the_authentications_by_default(sb):
    env = {"HOME": "/home/u"}
    assert (str(scopes.roles_file(env)), str(scopes.system_file(env))) == (
        "/home/u/.config/claude-sandbox/roles.json", "/home/u/.config/claude-sandbox/settings.json")
    assert str(scopes.roles_file({**env, "XDG_CONFIG_HOME": "/x", "SANDBOX_ROLES_FILE": ""})) == "/x/claude-sandbox/roles.json"
    assert str(scopes.system_file({"SANDBOX_SETTINGS_FILE": "/s.json"})) == "/s.json"
