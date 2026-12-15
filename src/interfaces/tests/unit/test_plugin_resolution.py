"""src/interfaces/plugin/host/plugins.py: discovery, enablement and validation of plugins, and the host stage
that sources them."""

import pytest
from support.harness import driver

from interfaces.driver.host import config

from interfaces.plugin.host import plugins

# --- plugins: discovery, enablement, validation (src/interfaces/plugin/host/plugins.py) ---------------------

@pytest.fixture(autouse=True)
def settings_dir(sb):
    """The settings directory (SET-31) is the test's own directory: sb.config writes its files there."""
    sb.env["SANDBOX_SETTINGS_DIR"] = str(sb.tmp)


def resolve(sb, root, validate=False, without_role=False, **env):
    """The names of the plugins that would run (in a run, or `without_role`: in the project's view),
    or the refusal's message."""
    env = sb._env(env)
    try:
        project = config.load_project(env, without_role=without_role)
        config.apply_settings(env, project)
        found = plugins.discover(root)
        enabled = plugins.resolve(found, env, project, env.get("AGENT") or "claude")
        if validate:
            plugins.validate(enabled, env)
    except driver.Die as e:
        return f"❌ {e}"
    return " ".join(p.name for p in enabled)


def switch(sb, on=(), off=(), **sections):
    """A project's file switching the plugins `on` on (and `off` off), with `sections` more of theirs."""
    plugins_ = {n: {"enabled": True} for n in on} | {n: {"enabled": False} for n in off}
    for name, more in sections.items():
        plugins_[name] = {**plugins_.get(name, {}), **more}
    sb.config({"plugins": plugins_})


def test_plugins_run_in_priority_then_name_order(sb, fake_plugins):
    fake_plugins("zeta", priority=10)
    fake_plugins("beta", priority=20)
    fake_plugins("alpha", priority=10)
    fake_plugins("mid")  # no priority: 50
    switch(sb, on=("zeta", "beta", "alpha", "mid"))
    assert resolve(sb, fake_plugins.root) == "alpha zeta beta mid"


def test_no_plugin_at_all_runs_none_and_a_broken_manifest_is_refused(sb, fake_plugins):
    assert resolve(sb, fake_plugins.root) == ""  # no plugins directory: the core runs without
    fake_plugins.root.mkdir()
    assert resolve(sb, fake_plugins.root) == ""
    (fake_plugins.root / "broken").mkdir()
    (fake_plugins.root / "broken/plugin.json").write_text("{nope")
    assert "Malformed manifest" in resolve(sb, fake_plugins.root)


def test_a_plugin_is_off_until_the_projects_file_switches_it_on(sb, fake_plugins):
    fake_plugins("one")
    fake_plugins("two", defaultEnabled=True)  # no such key any more: a manifest switches nothing on
    fake_plugins("three")
    root = fake_plugins.root
    assert resolve(sb, root) == ""
    sb.config({"plugins": {"one": {"enabled": True}, "two": {"enabled": False}, "three": {"enabled": 1}}})
    assert resolve(sb, root) == "one three"
    sb.config({"plugins": {"one": {"x": 1}, "two": {"enabled": "yes"}}})  # a section alone switches nothing on
    assert resolve(sb, root) == "two"


def test_a_plugin_run_by_its_settings_runs_once_any_of_them_holds_something(sb, fake_plugins):
    toggles = [{"key": "sudo", "type": "boolean", "default": False}, {"key": "tools", "type": "list"}]
    fake_plugins("perms", enabledBy="settings", settings=toggles)
    fake_plugins("proxy", enabledBy="settings", settings=[{"key": "routes", "type": "list"}])
    root = fake_plugins.root
    assert resolve(sb, root) == ""  # nothing set: off
    sb.config({"plugins": {"perms": {"tools": [], "x": 1}, "proxy": {"routes": []}}})
    assert resolve(sb, root) == ""  # empty, or no setting of its: off
    sb.config({"plugins": {"perms": {"sudo": True}, "proxy": {"routes": [{"name": "a"}]}}})
    assert resolve(sb, root) == "perms proxy"
    sb.config({"plugins": {"perms": {"tools": ["apt"]}}})
    assert resolve(sb, root) == "perms"


def test_a_plugin_run_by_its_settings_runs_where_one_it_retired_is_still_held(sb, fake_plugins):
    """UPX-02, UPX-32 (#373): a retired setting, set to anything, runs it, for its host stage to refuse."""
    fake_plugins("proxy", enabledBy="settings", settings=[{"key": "routes", "type": "list"}], retired=["grants"])
    root = fake_plugins.root
    for held in ([], [{"route": "a"}], None):
        sb.config({"plugins": {"proxy": {"grants": held}}})
        assert resolve(sb, root) == "proxy"
    sb.config({"plugins": {"proxy": {"routes": [], "other": 1}}})
    assert resolve(sb, root) == ""


def test_a_plugin_run_by_its_settings_runs_by_its_groups_or_its_roles(sb, fake_plugins):
    """Who works on the repo is a group's, the tokens a role's: either runs its plugin, whatever the project says."""
    fake_plugins("git", enabledBy="settings", settings=[{"key": "prefix", "scope": "group"}, {"key": "base"}])
    fake_plugins("tokens", enabledBy="settings", settings=[{"key": "tokens", "type": "list", "scope": "role"}])
    sb.roots(plugins_dir=fake_plugins.root)  # their settings declared to the configuration (SEC-28: the checkout's)
    root = fake_plugins.root
    sb.config({"plugins": {"git": {"prefix": "bot"}, "tokens": {"tokens": [{"kind": "k"}]}}})  # the group's file, the role's
    assert (sb.tmp / "groups/test.json").read_text() == '{"plugins": {"git": {"prefix": "bot"}}}'
    assert resolve(sb, root) == "git tokens"
    sb.config({"plugins": {"git": {"base": "main"}}})  # the project's own settings count too
    assert resolve(sb, root) == "git"


def test_a_plugin_run_by_its_settings_is_not_run_by_this_machines_settings(sb, fake_plugins):
    """PLG-04: the project's file, its group's and its role's run it; a machine-wide setting
    (github's resolveRole, GH-19) is every project's and runs it for none."""
    fake_plugins("tokens", enabledBy="settings", settings=[{"key": "tokens", "type": "list", "scope": "role"},
                                                            {"key": "resolveRole", "type": "role", "scope": "system"}])
    sb.roots(plugins_dir=fake_plugins.root)  # their settings declared to the configuration (SEC-28: the checkout's)
    sb.config({"plugins": {"tokens": {"resolveRole": "coder"}}})
    assert '"resolveRole"' in (sb.tmp / "settings.json").read_text()
    assert resolve(sb, fake_plugins.root) == ""
    sb.config({"plugins": {"tokens": {"resolveRole": "coder", "tokens": [{"kind": "k"}]}}})
    assert resolve(sb, fake_plugins.root) == "tokens"


KINDS = {"k": {"env": "K_AUTH", "fills": {}}}
TOKENS = [{"key": "tokens", "type": "list", "scope": "role", "kinds": KINDS},
          {"key": "pollTokens", "type": "list", "scope": "group", "kinds": KINDS, "withoutRole": True}]


def test_a_role_list_runs_it_in_a_run_and_a_without_role_list_in_the_view_alone(sb, fake_plugins):
    """PLG-05, PLG-34, TOK-55: token-auth runs in a run by its role's tokens, in the project's view
    (without a role) by its group's pollTokens, never by the one for the other."""
    fake_plugins("tokens", enabledBy="settings", settings=TOKENS)
    sb.roots(plugins_dir=fake_plugins.root)  # their settings declared to the configuration (SEC-28: the checkout's)
    sb.config({"plugins": {"tokens": {"pollTokens": [{"kind": "k", "auth": "a"}]}}})
    assert '"pollTokens"' in (sb.tmp / "groups/test.json").read_text()
    assert resolve(sb, fake_plugins.root) == ""
    assert resolve(sb, fake_plugins.root, without_role=True) == "tokens"
    sb.config({"plugins": {"tokens": {"tokens": [{"kind": "k", "auth": "a"}]}}})
    assert resolve(sb, fake_plugins.root) == "tokens"
    assert resolve(sb, fake_plugins.root, without_role=True) == ""


def test_a_list_of_kinds_fills_their_variables_only_in_the_configuration_it_is_for(sb, fake_plugins):
    """AUTH-18, TOK-55: the role's entry in a run, the group's without a role in the view."""
    fake_plugins("tokens", enabledBy="settings", settings=TOKENS)
    sb.roots(plugins_dir=fake_plugins.root)  # their settings declared to the configuration (SEC-28: the checkout's)
    sb.config({"plugins": {"tokens": {"tokens": [{"kind": "k", "auth": "role-auth"}],
                                      "pollTokens": [{"kind": "k", "auth": "view-auth"}]}}})
    for without_role, expected in ((False, "role-auth"), (True, "view-auth")):
        env = sb._env({})
        project = config.load_project(env, without_role=without_role)
        config.apply_settings(env, project)
        assert env["K_AUTH"] == expected
        assert project.role == ("" if without_role else "test")


def test_a_plugin_run_by_its_settings_has_no_switch(sb, fake_plugins):
    fake_plugins("proxy", enabledBy="settings", settings=[{"key": "routes", "type": "list"}])
    sb.config({"plugins": {"proxy": {"enabled": True}}})
    assert "proxy has no switch: it runs once any of its settings is set" in resolve(sb, fake_plugins.root)
    fake_plugins("odd", enabledBy="sometimes")
    assert "Malformed manifest" in resolve(sb, fake_plugins.root)


def test_invalid_enablement_names_its_source(sb, fake_plugins):
    fake_plugins("p")
    sb.config({"plugins": {"p": {"enabled": "sometimes"}}})
    assert '.plugins["p"].enabled) must be 0 or 1' in resolve(sb, fake_plugins.root)


def test_agent_specific_plugins_drop_out_for_other_agents(sb, fake_plugins):
    fake_plugins("claude-only", requiredAgent="claude")
    fake_plugins("any")
    switch(sb, on=("claude-only", "any"))
    assert resolve(sb, fake_plugins.root, AGENT="claude") == "any claude-only"
    assert resolve(sb, fake_plugins.root, AGENT="copilot") == "any"


def test_required_settings_must_be_set(sb, fake_plugins):
    fake_plugins("needy", requiredEnv=["NEEDY_KEY"],
                 settings=[{"key": "key", "env": "NEEDY_KEY", "label": "Key"}])
    switch(sb, on=("needy",))
    sb.roots(plugins_dir=fake_plugins.root)
    assert "Plugin 'needy' requires its Key to be set in the project's file (.plugins[\"needy\"].key)" in resolve(
        sb, fake_plugins.root, True)
    switch(sb, on=("needy",), needy={"key": "x"})
    assert resolve(sb, fake_plugins.root, True) == "needy"


@pytest.mark.parametrize("manifest", ["[]", '{"priority": "high"}', '{"requiredEnv": 5}', '{"demo": "port"}', '{"demo": [3]}'])
def test_a_manifest_must_be_an_object_of_the_right_types(sb, fake_plugins, manifest):
    fake_plugins.root.mkdir(parents=True)
    (fake_plugins.root / "odd").mkdir()
    (fake_plugins.root / "odd/plugin.json").write_text(manifest)
    assert resolve(sb, fake_plugins.root) == f"❌ Malformed manifest: {fake_plugins.root}/odd/plugin.json"


@pytest.mark.parametrize("section, gives", [
    ({"command": "serve", "port": 3000}, True),
    ({"command": "serve", "port": 3000, "run": True}, True),
    ({"command": "serve", "port": 3000, "run": False}, False),  # its default on, switched off
    ({"command": "serve"}, False),
    ({"command": "  ", "port": 3000}, False),
    ({"port": 3000}, False),
])
def test_a_plugin_gives_a_run_a_demo_once_every_setting_its_manifest_names_for_one_is_on(sb, fake_plugins, section, gives):
    """DEV-74, DEV-93: dev-server's `run`, `command` and `port`, each set (its default where unset) and not false."""
    fake_plugins("served", demo=["run", "command", "port"], settings=[
        {"key": "run", "type": "boolean", "default": True}, {"key": "command", "type": "string"}, {"key": "port", "type": "integer"}])
    fake_plugins("plain", settings=[{"key": "port", "type": "integer"}])
    switch(sb, on=("served", "plain"), served=section, plain={"port": 1})
    env = sb._env({})
    project = config.load_project(env)
    enabled = plugins.resolve(plugins.discover(fake_plugins.root), env, project, "claude")
    assert plugins.gives_demo(enabled, project) is gives
    assert plugins.gives_demo([p for p in enabled if p.name == "plain"], project) is False  # names none: gives none
