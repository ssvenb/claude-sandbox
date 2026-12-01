"""src/orchestrator/migrate.py: projects' files of before roles, moved to the system's settings,
roles and what is the project's own."""
import json

import pytest

from orchestrator import config, migrate

LEGACY = {
    "repo": "https://github.com/acme/app",
    "agents": {"claude": {"effort": "high", "homeDir": "/h/.claude"}},
    "plugins": {
        "token-auth": {"tokens": [{"kind": "github-app", "auth": "coder"}]},
        "permissions": {"enabled": True, "sudo": True, "docker": True, "kvm": False},
        "git-workspace": {"baseBranch": "trunk", "branchPrefix": "bot"},
        "agent-workspace": {"cleanup": False},  # vs-code's name before
        "upstream-proxy": {"routes": [{"name": "llm", "port": 8082, "upstream": "https://llm", "allowMethods": ["POST"],
                                       "auth": {"credential": "key"}, "containerEnv": {"LLM": "http://127.0.0.1:8082"}}]},
        "project-setup": {"node": "22"},
        "dev-server": {"command": "make dev", "agentHome": True},
        "pr-review": {"enabled": True, "auth": "reviewer", "prompt": "Approve it if it is good."},
    },
}


@pytest.fixture
def home(sb):
    """A projects directory, and the roles and settings files beside it, as run.sh finds them."""
    projects = sb.home / ".config/claude-sandbox/projects"
    projects.mkdir(parents=True)
    env = sb._env({})
    for k in ("SANDBOX_ROLES_FILE", "SANDBOX_SETTINGS_FILE", "PROJECT_CONFIG_FILE"):
        env.pop(k, None)

    def write(name, data):
        (projects / f"{name}.json").write_text(json.dumps(data))
    home.dir, home.env, home.write = projects, env, write
    home.read = lambda name: json.loads((projects / f"{name}.json").read_text())
    home.roles = lambda: json.loads((sb.home / ".config/claude-sandbox/roles.json").read_text())
    home.system = lambda: json.loads((sb.home / ".config/claude-sandbox/settings.json").read_text())
    return home


def test_a_project_of_before_roles_is_moved_where_each_setting_belongs(home):
    home.write("app", LEGACY)
    said = []
    assert migrate.migrate(home.env, say=said.append) == ["app"]
    assert home.read("app") == {
        "repo": "https://github.com/acme/app", "roles": ["coder", "reviewer"],
        "plugins": {"git-workspace": {"baseBranch": "trunk"},
                    "upstream-proxy": {"routes": [{"name": "llm", "port": 8082, "upstream": "https://llm",
                                                   "containerEnv": {"LLM": "http://127.0.0.1:8082"}}]},
                    "project-setup": {"node": "22"}, "dev-server": {"command": "make dev"},
                    "virtualization": {"docker": True, "kvm": False, "enabled": True}}}
    assert home.system() == {"agents": {"claude": {"homeDir": "/h/.claude"}}}
    roles = home.roles()
    coder, reviewer = roles["coder"], roles["reviewer"]
    assert coder["agents"] == {"claude": {"effort": "high"}}
    assert coder["plugins"] == {
        "token-auth": {"tokens": [{"kind": "github-app", "auth": "coder"}]},
        "permissions": {"enabled": True, "sudo": True}, "git-workspace": {"branchPrefix": "bot"},
        "upstream-proxy": {"grants": [{"route": "llm", "auth": {"credential": "key"}, "allowMethods": ["POST"]}]},
        "dev-server": {"agentHome": True}, "vs-code": {"cleanup": False}}  # by its name now, a role's
    # What every session was told before: the testing rules, and with an App the pull request and its
    # CI: the coder example's briefing (examples/roles/coder.json), whole.
    assert coder["briefing"] == migrate.example_briefing("coder").strip()
    assert "Fix bugs test first" in coder["briefing"] and "## Pull request and CI" in coder["briefing"]
    assert reviewer["plugins"]["token-auth"] == {"tokens": [{"kind": "github-app", "auth": "reviewer", "access": "merge"}]}
    assert reviewer["plugins"]["permissions"] == reviewer["plugins"]["data-mounts"] == {"enabled": False}
    assert reviewer["plugins"]["upstream-proxy"] == {"grants": []}
    assert reviewer["plugins"]["dev-server"] == {"agentHome": True, "run": False}
    assert reviewer["briefing"].startswith(migrate.example_briefing("reviewer").strip())  # examples/roles/reviewer.json
    assert reviewer["briefing"].endswith("## What to do\n\nApprove it if it is good.")
    assert "Pull request and CI" not in reviewer["briefing"]
    # The file as it was, kept.
    [backup] = home.dir.glob(".backup-*/app.json")
    assert json.loads(backup.read_text()) == LEGACY
    assert said[0] == "📦 Moved project 'app' to roles: coder, reviewer"
    # run.sh reads the result as it read the old file, as the coder.
    env = {**home.env, "PROJECT_CONFIG_FILE": str(home.dir / "app.json")}
    project = config.load_project(env)
    assert project.role == "coder" and project.config["plugins"]["git-workspace"] == {"baseBranch": "trunk", "branchPrefix": "bot"}


def test_moving_again_changes_nothing(home):
    home.write("app", LEGACY)
    migrate.migrate(home.env, say=lambda _: None)
    before = (home.read("app"), home.roles(), home.system())
    assert migrate.migrate(home.env, say=lambda _: None) == []
    assert (home.read("app"), home.roles(), home.system()) == before
    assert len(list(home.dir.glob(".backup-*"))) == 1


def test_projects_with_the_same_settings_share_a_role(home):
    same = {"plugins": {"token-auth": {"tokens": [{"kind": "github-app", "auth": "coder"}]}}}
    home.write("a", {**same, "repo": "/a"})
    home.write("b", {**same, "repo": "/b"})
    home.write("c", {"plugins": {"permissions": {"enabled": True, "sudo": True}}})
    migrate.migrate(home.env, say=lambda _: None)
    assert (home.read("a")["roles"], home.read("b")["roles"], home.read("c")["roles"]) == (["coder"], ["coder"], ["coder-c"])
    # Without a GitHub App, nothing to open a pull request with: the testing rules alone.
    assert "Pull request and CI" not in home.roles()["coder-c"]["briefing"]


def test_a_project_naming_no_roles_gets_the_coder_one(home):
    """Not even a setting of a role's: every session was briefed on the testing rules before."""
    home.write("plain", {"repo": "/p"})
    migrate.migrate(home.env, say=lambda _: None)
    assert home.read("plain") == {"repo": "/p", "roles": ["coder"]}
    assert set(home.roles()["coder"]) == {"label", "description", "briefing"}


def test_a_project_already_of_roles_is_left_alone(home):
    home.write("new", {"repo": "/n", "roles": []})
    assert migrate.migrate(home.env, say=lambda _: None) == []
    assert home.read("new") == {"repo": "/n", "roles": []} and not list(home.dir.glob(".backup-*"))


def test_the_sandboxs_settings_keep_what_they_say(home):
    home.write("a", {"roles": [], "plugins": {}})
    (home.dir.parent / "settings.json").write_text(json.dumps({"plugins": {"ca-certs": {"dir": "/mine"}}}))
    home.write("b", {"plugins": {"ca-certs": {"dir": "/theirs", "enabled": True}}})
    said = []
    migrate.migrate(home.env, say=said.append)
    assert home.system() == {"plugins": {"ca-certs": {"dir": "/mine", "enabled": True}}}
    assert '⚠️  b: .plugins["ca-certs"].dir differs from the sandbox\'s settings, which keep theirs' in said


def test_pr_review_switched_off_makes_no_reviewer(home):
    home.write("app", {"plugins": {"pr-review": {"enabled": False, "auth": "reviewer"}}})
    migrate.migrate(home.env, say=lambda _: None)
    assert home.read("app")["roles"] == ["coder"] and "reviewer" not in home.roles()


def test_a_file_that_is_no_json_is_left_for_you(home):
    (home.dir / "bad.json").write_text("{")
    with pytest.raises(migrate.Die, match="bad.json is not valid JSON"):
        migrate.migrate(home.env)


def test_by_hand_it_says_whether_there_was_anything(home, monkeypatch, capsys):
    for k in ("SANDBOX_PROJECTS_DIR", "SANDBOX_ROLES_FILE", "SANDBOX_SETTINGS_FILE"):  # another test's, left behind
        monkeypatch.delenv(k, raising=False)
    for k, v in home.env.items():
        monkeypatch.setenv(k, v)
    home.write("app", {"repo": "/a"})
    assert migrate.main() == 0 and "Moved project 'app'" in capsys.readouterr().out
    assert migrate.main() == 0 and "Nothing to move" in capsys.readouterr().out


# --- a setting whose scope changed: moved between the roles and this machine's settings ---------

def test_a_roles_setting_now_made_on_this_machine_moves_there(home):
    """Mount ~/.claude and the agents' tokens were a role's, and are this machine's now."""
    (home.dir.parent / "roles.json").write_text(json.dumps({
        "coder": {"label": "C", "agents": {"claude": {"effort": "high", "homeMount": False, "auth": "mine"}}},
        "reviewer": {"agents": {"claude": {"homeMount": True}}}}))
    said = []
    assert migrate.migrate(home.env, say=said.append) == []
    assert home.roles() == {"coder": {"label": "C", "agents": {"claude": {"effort": "high"}}}, "reviewer": {}}
    assert home.system() == {"agents": {"claude": {"homeMount": False, "auth": "mine"}}}  # the first role's
    assert '⚠️  reviewer: .agents["claude"].homeMount differs from the sandbox\'s settings, which keep theirs' in said
    assert any(line.startswith("📦 The files as they were: ") for line in said)


def test_a_machines_setting_now_made_in_a_role_goes_to_every_role(home):
    """agent-status's webhook was this machine's, and is a role's now: each role keeps its own."""
    (home.dir.parent / "settings.json").write_text(json.dumps({
        "plugins": {"agent-status": {"webhook": "https://hook", "enabled": True}, "ca-certs": {"dir": "/c"}}}))
    (home.dir.parent / "roles.json").write_text(json.dumps({
        "coder": {}, "quiet": {"plugins": {"agent-status": {"enabled": False}}}}))
    migrate.migrate(home.env, say=lambda _: None)
    assert home.system() == {"plugins": {"ca-certs": {"dir": "/c"}}}
    assert home.roles() == {"coder": {"plugins": {"agent-status": {"webhook": "https://hook", "enabled": True}}},
                            "quiet": {"plugins": {"agent-status": {"enabled": False, "webhook": "https://hook"}}}}


def test_files_already_in_place_are_left_alone(home):
    (home.dir.parent / "roles.json").write_text(json.dumps({"coder": {"agents": {"claude": {"effort": "high"}}}}))
    (home.dir.parent / "settings.json").write_text(json.dumps({"agents": {"claude": {"homeMount": False}}}))
    said = []
    migrate.migrate(home.env, say=said.append)
    assert said == [] and not list(home.dir.parent.glob(".backup-*"))


def test_a_renamed_plugins_settings_go_by_its_new_name(home):
    """agent-workspace is vs-code now, and a role's: this machine's settings for it go to every role."""
    (home.dir.parent / "settings.json").write_text(json.dumps({"plugins": {"agent-workspace": {"enabled": False, "cleanup": False}}}))
    (home.dir.parent / "roles.json").write_text(json.dumps({"coder": {"plugins": {"agent-workspace": {"cleanup": True}}}, "plain": {}}))
    migrate.migrate(home.env, say=lambda _: None)
    assert home.system() == {}
    assert home.roles() == {"coder": {"plugins": {"vs-code": {"cleanup": True, "enabled": False}}},
                            "plain": {"plugins": {"vs-code": {"enabled": False, "cleanup": False}}}}
