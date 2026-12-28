"""Where the shipped plugins and agents have their settings made, and the authentication types they declare between them: the manifests themselves, which the driver
interface's own tests (test_scopes.py, test_project_config.py) stand in for."""
from interfaces.driver.host import auth, config, scopes


def test_each_setting_has_the_scope_its_manifest_declares():
    owners = config.declared({})
    at = lambda *path: scopes.scope_at(path, owners)  # noqa: E731
    assert at("agents", "claude", "env") == "profile"
    assert at("agents", "claude", "auth") == at("agents", "copilot", "auth") == at("agents", "deepseek", "apiUrl") == "profile"
    assert at("agents", "claude", "homeDir") == at("agents", "claude", "homeMount") == "system"  # a setting's own scope
    assert at("agents", "claude", "profiles") == at("agents", "deepseek", "profiles") == "system"  # SET-45
    assert at("plugins", "agent-status", "webhook") == at("plugins", "agent-status", "enabled") == "project"
    assert at("plugins", "token-auth", "tokens") == "role"  # what a role assigns per group
    assert at("plugins", "token-auth", "hostTokens") == "group"  # the tokens without a role, the group's (TOK-54)
    assert at("plugins", "github", "enabled") == "group"  # switched on per project group (GH-01)
    assert at("plugins", "github", "resolveRole") == "system"  # this machine's (GH-19)
    assert at("plugins", "token-auth", "enabled") == "project"
    assert at("plugins", "git-workspace", "baseBranch") == at("plugins", "git-workspace", "enabled") == "project"
    for key in ("branchGuard", "userName", "userEmail"):  # who works on the repo: the group's
        assert at("plugins", "git-workspace", key) == "group", key
    assert at("plugins", "upstream-proxy", "routes") == at("plugins", "permissions", "sudo") == "project"
    assert at("plugins", "vs-code", "enabled") == "project"


def test_the_plugins_and_agents_declare_every_type_the_core_used_to_list():
    assert set(auth.types({})) == {"github-app", "gcp-service-account", "api-key", "oauth2-client", "netbird-pat", "netbird-setup-key", "anyconnect-password",
                                   "claude-token", "copilot-token"}
