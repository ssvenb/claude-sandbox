"""src/orchestrator/config.py and auth.py: the project's file, its settings and their precedence,
named authentications, and plugin_config (src/contract/host/project-config.sh)."""
import json

import pytest
from support.harness import REPO, orchestrator

from orchestrator import agents, config, plugins

# --- the project's file -------------------------------------------------------------------

@pytest.mark.parametrize("content, message", [
    ("[]", "must be a JSON object"),
    ("not json", "must be a JSON object"),
    ('{"plugins": []}', ".plugins must be an object"),
    ('{"agents": {"claude": 1}}', ".agents must be an object of objects"),
])
def test_malformed_project_config_fails(sb, content, message):
    sb.config({}).write_text(content)
    sb.staged("").dies(message)


def test_plugin_settings_are_read_from_the_plugins_own_section(sb):
    sb.config({"plugins": {"demo": {"name": "x", "off": False, "list": [1, 2], "obj": {"a": 1}}}})
    run = sb.staged("PLUGIN_NAME=demo\n"
                    "for f in .name .off .missing; do echo \"[$(plugin_config $f dflt)]\"; done\n"
                    "plugin_config_json .list; echo; plugin_config_json .obj; echo; plugin_config_json .missing '[]'").ok()
    assert run.out.splitlines() == ["[x]", "[false]", "[dflt]", "[1,2]", '{"a":1}', "[]"]


def test_plugin_settings_without_a_config_file_are_the_defaults(sb):
    run = sb.staged('PLUGIN_NAME=demo\necho "[$(plugin_config .x d)] $(plugin_config_json .y)"')
    assert run.ok().out == "[d] null\n"


def test_plugin_config_outside_a_plugin_stage_is_an_error(sb):
    sb.config({})
    sb.staged("plugin_config .x").dies("outside a plugin stage")


def test_project_config_file_location_can_be_overridden(sb):
    other = sb.tmp / "elsewhere.json"
    other.write_text(json.dumps({"plugins": {"demo": {"v": "here"}}}))
    run = sb.staged("project_plugin_setting demo .v", PROJECT_CONFIG_FILE=other)
    assert run.ok().out.endswith("here")


# --- settings: precedence -----------------------------------------------------------------

def test_the_file_sets_each_setting_under_its_owners_key(sb):
    """The sandbox's own at the top, an agent's under .agents, a plugin's in its section; the
    stages read them as the variables they declare, a switch as 1 or 0."""
    sb.config({"agent": "copilot", "agentVersion": 1.5, "agents": {"claude": {"effort": "max", "homeMount": False}},
               "plugins": {"git-workspace": {"baseBranch": "trunk"}, "agent-workspace": {"cleanup": True}}})
    run = sb.staged('echo "$AGENT $AGENT_VERSION $CLAUDE_EFFORT $CLAUDE_HOME_MOUNT $BASE_BRANCH $AGENT_WORKSPACE_CLEANUP"').ok()
    assert run.out.endswith("copilot 1.5 max 0 trunk 1\n")
    env = sb._env({})
    assert config.apply_settings(env, config.load_project(env), {"CLAUDE_EFFORT": "high"}) == [
        "CLAUDE_EFFORT", "agent", "agentVersion", "agents.claude.effort", "agents.claude.homeMount",
        "plugins.agent-workspace.cleanup", "plugins.git-workspace.baseBranch"]
    assert env["CLAUDE_EFFORT"] == "high"  # --set: this run alone


def test_set_takes_only_the_names_settings_are_read_from(sb):
    env = sb._env({})
    with pytest.raises(orchestrator.Die, match="--set NOT_A_SETTING: not a sandbox setting"):
        config.apply_settings(env, config.load_project(env), {"NOT_A_SETTING": "1"})


def test_your_environment_sets_nothing(sb):
    """Neither an export nor a .env: a setting's variable, or one an authentication fills, is
    dropped from what run.sh starts with; the rest of your environment stays."""
    owners = config.declared({})
    environ = {"CLAUDE_EFFORT": "high", "GH_APP_ID": "99", "GH_AUTH": "coder", "HOME": "/h", "PATH": "/bin"}
    assert config.without_settings(environ, owners) == {"HOME": "/h", "PATH": "/bin"}
    sb.dotenv("SECRET_API_KEY=hunter2\nCLAUDE_EFFORT=high\n")
    run = sb.staged('echo "effort=${CLAUDE_EFFORT-unset}"; env | grep -c hunter2 || true').ok()
    assert "effort=unset" in run.out and run.out.endswith("0\n")


# --- src/orchestrator/auth.py: authentications ------------------------------------------------

def test_an_auth_setting_names_an_entry_whose_fields_fill_its_owners_variables(sb):
    """auth.json, outside every project: the entry a setting names (GH_AUTH) fills the variables its
    `fills` maps, of the enabled plugins and of the agent, over whatever was there."""
    from orchestrator import auth
    found = {p.name: p for p in plugins.discover(REPO / "plugins")}
    owners = [(n, found[n].settings) for n in ("github-auth", "gcp-auth", "git-workspace")] + [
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
    assert (env["GH_APP_ID"], env["GH_PRIVATE_KEY_FILE"], env["GH_USERNAME"]) == ("456", str(files / "reviewer/privateKey"), "rev")
    assert env["GH_HOST"] == "ghe.example"  # what the entry leaves out stays as it was
    assert env["GCP_SERVICE_ACCOUNT"] == "sa@p.iam.gserviceaccount.com" and env["CLAUDE_CODE_OAUTH_TOKEN"] == "oat-1"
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
        with pytest.raises(orchestrator.Die, match=f"github-auth: GH_AUTH={name}: {message}"):
            auth.apply_auth({**env, "GH_AUTH": name}, owners)
    file.chmod(0o644)  # it holds keys and tokens
    with pytest.raises(orchestrator.Die, match="readable by you alone"):
        auth.apply_auth(env, owners)
    file.chmod(0o600)
    file.write_text("[]")
    with pytest.raises(orchestrator.Die, match="must be a JSON object"):
        auth.apply_auth(env, owners)
    assert auth.load({**env, "SANDBOX_AUTH_FILE": str(sb.tmp / "none.json")}) == {}  # no file: none configured
