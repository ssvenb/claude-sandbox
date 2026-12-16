"""src/interfaces/driver/host/config.py and auth.py: the project's file, its settings and their precedence,
and named authentications."""
import json
import re

import pytest
from support.harness import REPO, driver

from interfaces.agent.host import agents

from interfaces.driver.host import config

from interfaces.plugin.host import plugins

# --- the project's file -------------------------------------------------------------------

@pytest.fixture(autouse=True)
def settings_dir(sb):
    """The settings directory (SET-31) is the test's own directory: sb.config writes its files there."""
    sb.env["SANDBOX_SETTINGS_DIR"] = str(sb.tmp)


def said(*names):
    """What the host stage's environment holds of those variables, printed in a line (unset: "unset")."""
    return lambda stage: print(*(stage.env.get(n, "unset") for n in names))


@pytest.mark.parametrize("content, message", [
    ("[]", "must be a JSON object"),
    ("not json", "must be a JSON object"),
    ('{"plugins": []}', ".plugins must be an object"),
    ('{"agents": {"claude": 1}}', ".agents must be an object of objects"),
])
def test_malformed_project_config_fails(sb, content, message):
    sb.config({}).write_text(content)
    sb.staged().dies(message)


def test_project_config_file_location_can_be_overridden(sb):
    other = sb.tmp / "elsewhere.json"
    other.write_text(json.dumps({"group": "g", "plugins": {"demo": {"v": "here"}}}))
    (sb.tmp / "settings.json").write_text(json.dumps({"groups": ["g"]}))
    project = config.load_project(sb._env({"PROJECT_CONFIG_FILE": other}))  # settings.json: the settings directory's
    assert project.plugin_setting("demo", "v") == "here"


# --- settings: precedence -----------------------------------------------------------------

def test_the_file_sets_each_setting_under_its_owners_key(sb):
    """The sandbox's own at the top, an agent's under .agents, a plugin's in its section; the
    stages read them as the variables they declare, a switch as 1 or 0. The agent's profile (its
    version) is laid in where each of its settings is declared; the role's effort for the group too."""
    sb.config({"agent": "claude", "agentVersion": 1.5, "effort": "max", "agents": {"claude": {"homeMount": False}},
               "plugins": {"git-workspace": {"baseBranch": "trunk"}, "permissions": {"sudo": True}}})
    run = sb.staged(said("AGENT", "AGENT_VERSION", "AGENT_EFFORT", "CLAUDE_HOME_MOUNT", "BASE_BRANCH", "PERMISSIONS_SUDO"), AGENT=None).ok()
    assert run.out.endswith("claude 1.5 max 0 trunk 1\n")
    env = sb._env({})
    assert config.apply_settings(env, config.load_project(env), {"AGENT_EFFORT": "high"}) == [
        "AGENT_EFFORT", "agent", "agentVersion", "agents.claude.homeMount", "effort",
        "plugins.git-workspace.baseBranch", "plugins.permissions.sudo"]
    assert env["AGENT_EFFORT"] == "high"  # --set: this run alone
    sb.config({"agent": "copilot", "agents": {"claude": {"env": {"A": "1"}}}})  # another agent's profile: not this run's
    assert sb.staged(said("AGENT", "CLAUDE_ENV"), AGENT=None).ok().out.endswith("copilot unset\n")


def test_set_takes_only_the_names_settings_are_read_from(sb):
    env = sb._env({})
    with pytest.raises(driver.Die, match="--set NOT_A_SETTING: not a sandbox setting"):
        config.apply_settings(env, config.load_project(env), {"NOT_A_SETTING": "1"})


@pytest.mark.parametrize("var", ["GH_APP_ID", "GH_PRIVATE_KEY_FILE", "GCP_VM_SERVICE_ACCOUNT"])
def test_AUTH_26_set_of_a_variable_an_authentication_fills_is_refused_naming_it(sb, var):
    """AUTH-26: a variable an auth setting (gcp-vm's) or a kind (token-auth's) fills is set from
    the entry alone, never by --set; an enabled plugin's or not."""
    env = sb._env({})
    with pytest.raises(driver.Die, match=f"--set {var}:.*authentication"):
        config.apply_settings(env, config.load_project(env), {var: "forged"})
    assert var not in env


def test_your_environment_sets_nothing(sb):
    """Neither an export nor a .env: a setting's variable, or one an authentication fills, is
    dropped from what run.sh starts with; the rest of your environment stays."""
    owners = config.declared({})
    environ = {"AGENT_EFFORT": "high", "GH_APP_ID": "99", "GH_AUTH": "coder", "HOME": "/h", "PATH": "/bin"}
    assert config.without_settings(environ, owners) == {"HOME": "/h", "PATH": "/bin"}
    sb.dotenv("SECRET_API_KEY=hunter2\nAGENT_EFFORT=high\n")
    run = sb.staged(lambda stage: print(stage.env.get("AGENT_EFFORT", "unset"), sum("hunter2" in v for v in stage.env.values()))).ok()
    assert run.out.endswith("unset 0\n")


# --- src/interfaces/driver/host/auth.py: authentications ------------------------------------------------

def test_an_auth_setting_names_an_entry_whose_fields_fill_its_owners_variables(sb):
    """auth.json, outside every project: the entry a setting names (GH_AUTH) fills the variables its
    `fills` maps, of the enabled plugins and of the agent, over whatever was there."""
    from interfaces.driver.host import auth
    found = {p.name: p for p in plugins.discover(REPO / "plugins")}
    owners = [(n, found[n].settings) for n in ("token-auth", "git-workspace")] + [
        ("agents/claude", agents.resolve_agent({"AGENT": "claude"}).manifest["settings"])]
    file = sb.home / ".config/claude-sandbox/auth.json"
    file.parent.mkdir(parents=True)
    file.write_text(json.dumps({
        "coder": {"type": "github-app", "appId": 123, "privateKeyFile": "~/keys/ignored.pem"},  # a path: not read
        "reviewer": {"type": "github-app", "appId": "456", "username": "rev"},
        "data": {"type": "gcp-service-account", "serviceAccount": "sa@p.iam.gserviceaccount.com"},
        "max": {"type": "claude-token", "token": "oat-1"},
        "broken": {"type": "github-app"},
        "bad/name": {"type": "github-app", "appId": "8"}}))
    file.chmod(0o600)
    env = {"HOME": str(sb.home), "GH_APP_ID": "999", "GH_HOST": "ghe.example"}
    assert auth.apply_auth(env, owners) == [] and env["GH_APP_ID"] == "999"  # none named: nothing filled
    env.update(GH_AUTH="reviewer", GCP_AUTH="data", CLAUDE_AUTH="max")
    assert auth.apply_auth(env, owners) == ["reviewer", "data", "max"]
    files = sb.home / ".config/claude-sandbox/auth-files"
    # A file has its one place under the entry's name; a required one is filled while missing too.
    assert (env["GH_APP_ID"], env["GH_PRIVATE_KEY_FILE"]) == ("456", str(files / "reviewer/privateKey"))
    assert "rev" not in env.values()  # a field no type holds any more (AUTH-16's username): filled into nothing
    assert env["GH_HOST"] == "ghe.example"  # what the entry leaves out stays as it was
    assert env["GCP_SERVICE_ACCOUNT"] == "sa@p.iam.gserviceaccount.com"
    # The claude agent's token fills nothing: its proxy reads the entry itself, which is checked all the same.
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in env and "oat-1" not in env.values()
    env["GH_AUTH"] = "coder"
    auth.apply_auth(env, owners)
    assert (env["GH_APP_ID"], env["GH_PRIVATE_KEY_FILE"]) == ("123", str(files / "coder/privateKey"))
    # An optional one only while it is there.
    assert auth.apply_auth(env, owners) and "GCP_CREDENTIAL_FILE" not in env
    (files / "data").mkdir(parents=True)
    (files / "data/credential").write_text("{}")
    auth.apply_auth(env, owners)
    assert env["GCP_CREDENTIAL_FILE"] == str(files / "data/credential")
    assert auth.names(env, "github-app") == ["bad/name", "broken", "coder", "reviewer"]
    for name, message in (("nobody", "No authentication 'nobody' in .* \\(it has: bad/name, broken, coder, data, max, reviewer\\)"),
                          ("data", "Authentication 'data' in .* is a gcp-service-account, not a github-app"),
                          ("broken", "Authentication 'broken' in .* lacks appId"),
                          ("bad/name", "Authentication .bad/name.: a name with a file takes letters")):
        with pytest.raises(driver.Die, match=f"token-auth: GH_AUTH={name}: {message}"):
            auth.apply_auth({**env, "GH_AUTH": name}, owners)
    file.chmod(0o644)  # it holds keys and tokens
    with pytest.raises(driver.Die, match="readable by you alone"):
        auth.apply_auth(env, owners)
    file.chmod(0o600)
    file.write_text("[]")
    with pytest.raises(driver.Die, match="must be a JSON object"):
        auth.apply_auth(env, owners)
    assert auth.load({**env, "SANDBOX_SETTINGS_DIR": str(sb.tmp / "none")}) == {}  # no file: none configured


def test_an_authentications_file_must_be_a_readable_file_and_a_file_field_its_own_place(sb):
    from interfaces.driver.host import auth
    (sb.tmp / "auth.json").mkdir(mode=0o700)
    with pytest.raises(driver.Die, match="must be a JSON object"):
        auth.load({"SANDBOX_SETTINGS_DIR": str(sb.tmp)})
    with pytest.raises(driver.Die, match="appId is not a file of an authentication"):
        auth.file_path({"HOME": str(sb.home)}, "coder", "appId")


def declare(root, owner, kinds, manifest="plugin.json"):
    (root / owner).mkdir(parents=True)
    (root / owner / manifest).write_text(json.dumps({"name": owner, "authTypes": kinds}))


def test_the_authentication_types_are_those_the_plugins_and_agents_declare(sb):
    """No central list: each plugin or agent declares the types it takes, several the same one alike."""
    from interfaces.driver.host import auth
    sb.roots(plugins_dir=sb.tmp / "plugins", agents_dir=sb.tmp / "agents")  # the checkout's, for this test (SEC-28)
    env = {}
    declare(sb.tmp / "plugins", "vault", {"vault-token": {"required": ["token"], "optional": ["roleFile"], "secrets": ["token"]}})
    declare(sb.tmp / "plugins", "mirror", {"vault-token": {"required": ["token"], "optional": ["roleFile"], "secrets": ["token"]},
                                           "plain": {}})
    declare(sb.tmp / "agents", "bot", {"bot-key": {"required": ["key"]}}, "agent.json")
    (sb.tmp / "plugins/none").mkdir()
    (sb.tmp / "plugins/none/plugin.json").write_text("[]")  # not an object: declares nothing
    assert auth.types(env) == {
        "bot-key": {"required": ("key",), "optional": (), "secrets": ()},
        "plain": {"required": (), "optional": (), "secrets": ()},
        "vault-token": {"required": ("token",), "optional": ("roleFile",), "secrets": ("token",)}}
    assert auth.secrets(auth.types(env)) == {"token"}


def test_the_repos_plugins_and_agents_declare_every_type_the_core_used_to_list():
    from interfaces.driver.host import auth
    assert set(auth.types({})) == {"github-app", "gcp-service-account", "api-key", "oauth2-client",
                                   "netbird-pat", "netbird-setup-key", "anyconnect-password", "claude-token",
                                   "copilot-token"}


@pytest.mark.parametrize("kinds, message", [
    ({"Bad_Name": {}}, "lowercase letters"),
    ({"t": []}, "lowercase letters"),
    ({"t": {"fields": ["a"]}}, "hold only required, optional, secrets"),
    ({"t": {"required": "a"}}, "must be lists of field names"),
    ({"t": {"required": ["a b"]}}, "must be lists of field names"),
    ({"t": {"required": ["a"], "optional": ["a"]}}, "either required or optional, once"),
    ({"t": {"optional": ["type"]}}, "none is named 'type'"),
    ({"t": {"required": ["a"], "secrets": ["b"]}}, "a secret is one of its fields"),
    ({"t": {"required": ["keyFile"], "secrets": ["keyFile"]}}, "and not a file"),
])
def test_a_malformed_authentication_type_is_refused(sb, kinds, message):
    from interfaces.driver.host import auth
    declare(sb.tmp / "plugins", "odd", kinds)
    sb.roots(plugins_dir=sb.tmp / "plugins", agents_dir=sb.tmp / "agents")
    with pytest.raises(driver.Die, match=f"plugins/odd: authentication type .*{message}"):
        auth.types({})


def test_a_type_declared_differently_twice_or_a_malformed_manifest_is_refused(sb):
    from interfaces.driver.host import auth
    sb.roots(plugins_dir=sb.tmp / "plugins", agents_dir=sb.tmp / "agents")  # the checkout's, for this test (SEC-28)
    env = {}
    declare(sb.tmp / "plugins", "one", {"t": {"required": ["a"]}})
    declare(sb.tmp / "agents", "two", {"t": {"optional": ["a"]}}, "agent.json")
    with pytest.raises(driver.Die, match="'t' is declared differently by plugins/one and agents/two"):
        auth.types(env)
    (sb.tmp / "agents/two/agent.json").write_text("{")
    with pytest.raises(driver.Die, match="Malformed manifest: .*agents/two/agent.json"):
        auth.types(env)
    (sb.tmp / "agents/two/agent.json").write_text('{"authTypes": []}')
    with pytest.raises(driver.Die, match="agents/two: authTypes must be an object"):
        auth.types(env)


def test_an_entry_of_a_type_nobody_declares_is_refused(sb):
    from interfaces.driver.host import auth
    env = {"SANDBOX_SETTINGS_DIR": str(sb.tmp)}
    with pytest.raises(driver.Die, match="No plugin or agent declares the authentication type 'vault-token' \\(they declare: .*github-app"):
        auth.entry(env, "x", "vault-token", {"x": {"type": "vault-token"}})


# --- config.py: its helpers -----------------------------------------------------------------

@pytest.mark.parametrize("value, spelled", [
    ("s", "s"), (True, "true"), (False, "false"), (None, "null"), (3, "3"), (2.0, "2"), (1.5, "1.5"),
    (1e20, "1e+20"), ([1, "é"], '[1,"é"]'), ({"a": None}, '{"a":null}'),
])
def test_tostring_spells_a_value_as_jq_does(value, spelled):
    assert config.tostring(value) == spelled


@pytest.mark.parametrize("spec, value, held", [
    ({"type": "boolean"}, True, "1"), ({"type": "boolean"}, "Yes", "1"), ({"type": "boolean"}, "off", "0"),
    ({"type": "boolean"}, 0, "0"), ({"type": "string"}, 7, "7"), ({}, False, "false"),
])
def test_a_switch_is_held_as_1_or_0_and_anything_else_as_spelled(spec, value, held):
    assert config.env_value(spec, value) == held


def test_a_plugins_section_must_be_an_object(sb):
    sb.config({"plugins": {"demo": 1}})
    project = config.load_project(sb._env({}))
    with pytest.raises(driver.Die, match=r'\.plugins\["demo"\] must be an object'):
        project.plugin_setting("demo", "enabled")
    assert config.Project(".", "", None).plugin_setting("demo", "x") == ""


def test_the_projects_are_the_json_files_of_their_directory(sb):
    listing = sb.tmp / "projects"
    listing.mkdir()
    for name in ("b.json", "a.json", ".hidden.json", "notes.txt"):
        (listing / name).write_text("{}")
    (listing / "dir.json").mkdir()
    assert config.projects_dir({"SANDBOX_SETTINGS_DIR": str(listing.parent)}) == listing.parent / "projects"
    assert config.projects_dir({"HOME": str(sb.home), "SANDBOX_PROJECTS_DIR": "/not/this"}) == sb.home / ".config/claude-sandbox/projects"
    assert config.project_names(listing) == ["a", "b"]
    env = {"SANDBOX_SETTINGS_DIR": str(listing.parent)}
    assert config.project_file(env, "a") == listing / "a.json"
    (listing / "x").mkdir()
    (listing / "x/y.json").write_text("{}")
    for name in ("", ".hidden", "..", "x/y", "nope"):  # CFG-21: the message names projects/<name>.json
        with pytest.raises(driver.Die, match=re.escape(f"No project '{name}': there is no {listing}/{name}.json")):
            config.project_file(env, name)


@pytest.mark.parametrize("repo, refused", [
    (None, ""), ("", ""), (" ", ""), ("https://github.com/a/b.git", ""), ("ssh://git@host/a.git", ""),
    ("git@github.com:a/b.git", ""), ("~/code", "~/code"), ("/srv/code", "/srv/code"), ("code", "code"), (5, "5"),
])
def test_a_projects_repo_is_a_git_url_or_none(repo, refused):
    """Never a path on this machine: a project's repo is cloned in the container alone."""
    if not refused:
        assert config.check_repo("app", repo) is None
        return
    with pytest.raises(driver.Die, match=r"Project 'app': its repo must be a git URL"):
        config.check_repo("app", repo)


def test_an_unreadable_manifest_declares_nothing(sb):
    root = sb.tmp / "plugins"
    for name, text in (("good", '{"settings": [{"key": "k", "env": "GOOD_K"}, "junk"]}'), ("bad", "{"), ("list", "[]")):
        (root / name).mkdir(parents=True)
        (root / name / "plugin.json").write_text(text)
    sb.roots(plugins_dir=root)
    owners = {o.where: o for o in config.declared({})}
    assert [o.manifest for w, o in owners.items() if w[0:1] == ("plugins",)] == [{}, {"settings": [{"key": "k", "env": "GOOD_K"}, "junk"]}, {}]
    assert owners[("plugins", "good")].settings == [{"key": "k", "env": "GOOD_K"}]
    assert "GOOD_K" in config.owned_names(list(owners.values())) and "AGENT" in config.owned_names(list(owners.values()))


# --- a project group's run ------------------------------------------------------------------

def test_a_project_groups_run_takes_the_systems_the_groups_and_the_roles_part_for_it_and_no_projects(sb):
    """No project's file (even one named in the environment): an orchestrator's run, whose role
    assigns it its settings for the group (token-auth's tokens) as it does a project's run of it."""
    sb.config({"plugins": {"git-workspace": {"repo": "https://github.com/a/x", "branchPrefix": "work", "baseBranch": "trunk"},
                                         "token-auth": {"tokens": [{"kind": "github-app", "auth": "lead"}]}}})
    env = sb._env({})
    project = config.load_project(env, None, "test")
    assert (project.group, project.own, project.config_file, project.role) == ("test", False, "", "test")
    assert project.config == {"groups": ["test"], "plugins": {"git-workspace": {"branchPrefix": "work"},
                                          "token-auth": {"tokens": [{"kind": "github-app", "auth": "lead"}]}}}
    assert config.apply_settings(env, project) == ["plugins.token-auth.tokens"]
    assert env["GH_AUTH"] == "lead"
    # A project's run is of its file's group.
    assert config.load_project(sb._env({})).group == "test"


def test_a_project_group_there_is_not_is_refused(sb):
    sb.config({})
    with pytest.raises(driver.Die, match="No project group 'other' in .*settings.json \\(there: test\\)"):
        config.load_project(sb._env({}), None, "other")


def test_a_configuration_without_a_role_takes_none_of_any_roles(sb):
    """POLL-04: the polling service's configuration of a project (load_project's without_role) is
    the system's, the group's and the project's alone: the role's part for the group (token-auth's
    tokens) is not in it, whichever role $SANDBOX_ROLE names, and a roles' file that cannot be read
    is no matter (#273 integration review)."""
    sb.config({"plugins": {"git-workspace": {"repo": "https://github.com/a/x"},
                           "token-auth": {"tokens": [{"kind": "github-app", "auth": "lead"}]}}})
    env = sb._env({"SANDBOX_ROLE": "test"})
    assert config.load_project(env).role == "test"  # with a role, its part is there
    project = config.load_project(env, without_role=True)
    assert project.role == "" and "token-auth" not in project.config["plugins"]
    assert project.config["plugins"]["git-workspace"] == {"repo": "https://github.com/a/x"}
    (sb.tmp / "roles.json").write_text("not json")
    assert config.load_project(env, without_role=True).config == project.config
    with pytest.raises(driver.Die):
        config.load_project(env)  # a run's: its roles' file must be read
