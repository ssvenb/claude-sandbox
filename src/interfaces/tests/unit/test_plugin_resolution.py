"""src/interfaces/plugin/host/plugins.py: discovery, enablement and validation of plugins, and the host stage
that sources them."""

import pytest
from support.harness import driver

from interfaces.driver.host import config

from interfaces.plugin.host import plugins

# --- plugins: discovery, enablement, validation (src/interfaces/plugin/host/plugins.py) ---------------------

def resolve(sb, root, validate=False, **env):
    """The names of the plugins that would run, or the refusal's message."""
    env = sb._env(env)
    try:
        project = config.load_project(env)
        config.apply_settings(env, project)
        found = plugins.discover(root)
        enabled = plugins.resolve(found, env, project, env.get("AGENT") or "claude")
        if validate:
            plugins.validate(enabled, found, env)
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


def test_discovery_failures(sb, fake_plugins):
    assert resolve(sb, fake_plugins.root) == f"❌ Plugin directory not found: {fake_plugins.root}"
    fake_plugins.root.mkdir()
    assert "No plugins found" in resolve(sb, fake_plugins.root)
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


def test_a_plugin_run_by_its_settings_runs_by_its_groups_or_its_roles(sb, fake_plugins):
    """Who works on the repo is a group's, the tokens a role's: either runs its plugin, whatever the project says."""
    fake_plugins("git", enabledBy="settings", settings=[{"key": "prefix", "scope": "group"}, {"key": "base"}])
    fake_plugins("tokens", enabledBy="settings", settings=[{"key": "tokens", "type": "list", "scope": "role"}])
    sb.env["PLUGIN_ROOT"] = str(fake_plugins.root)
    root = fake_plugins.root
    sb.config({"plugins": {"git": {"prefix": "bot"}, "tokens": {"tokens": [{"kind": "k"}]}}})  # the group's file, the role's
    assert (sb.tmp / "groups/test.json").read_text() == '{"plugins": {"git": {"prefix": "bot"}}}'
    assert resolve(sb, root) == "git tokens"
    sb.config({"plugins": {"git": {"base": "main"}}})  # the project's own settings count too
    assert resolve(sb, root) == "git"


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


def test_conflicting_plugins_cannot_run_together(sb, fake_plugins):
    fake_plugins("a", conflicts=["b"])
    fake_plugins("b")
    switch(sb, on=("a", "b"))
    assert "Plugins 'a' and 'b' cannot be enabled together" in resolve(sb, fake_plugins.root, True)
    switch(sb, on=("a",), off=("b",))
    assert resolve(sb, fake_plugins.root, True) == "a"


def test_required_settings_must_be_set(sb, fake_plugins):
    fake_plugins("needy", requiredEnv=["NEEDY_KEY"],
                 settings=[{"key": "key", "env": "NEEDY_KEY", "label": "Key"}])
    switch(sb, on=("needy",))
    assert "Plugin 'needy' requires its Key to be set in the project's file (.plugins[\"needy\"].key)" in resolve(
        sb, fake_plugins.root, True, PLUGIN_ROOT=fake_plugins.root)
    switch(sb, on=("needy",), needy={"key": "x"})
    assert resolve(sb, fake_plugins.root, True, PLUGIN_ROOT=fake_plugins.root) == "needy"


def test_required_capabilities_name_their_providers(sb, fake_plugins):
    fake_plugins("consumer", requires=["workspace"])
    fake_plugins("prov-a", provides=["workspace"])
    fake_plugins("prov-b", provides=["workspace", "other"])
    fake_plugins("lonely", requires=["nothing-provides-this"])
    switch(sb, on=("consumer",))
    assert "requires the 'workspace' capability. Enable one of: prov-a,prov-b" in resolve(sb, fake_plugins.root, True)
    switch(sb, on=("consumer", "prov-b"))
    assert resolve(sb, fake_plugins.root, True) == "consumer prov-b"
    switch(sb, on=("lonely",))
    assert "<none available>" in resolve(sb, fake_plugins.root, True)


def test_host_stage_sources_each_enabled_plugin_with_its_name_and_dir(sb, fake_plugins):
    fake_plugins("one", 'pass_value SEEN_ONE "$PLUGIN_NAME:$PLUGIN_DIR"\n')
    fake_plugins("two")  # no host.sh at all
    fake_plugins("three", 'pass_value SEEN_THREE "$PLUGIN_NAME"\n')  # not enabled
    run = sb.bash('plugins_host_stage\necho "after=[${PLUGIN_NAME-unset}]"', PLUGIN_ROOT=fake_plugins.root,
                  ENABLED_PLUGINS="one two").ok()
    assert run.env == {"SEEN_ONE": f"one:{fake_plugins.root}/one"}
    assert "after=[unset]" in run.out


@pytest.mark.parametrize("manifest", ["[]", '{"priority": "high"}', '{"conflicts": 5}'])
def test_a_manifest_must_be_an_object_of_the_right_types(sb, fake_plugins, manifest):
    fake_plugins.root.mkdir(parents=True)
    (fake_plugins.root / "odd").mkdir()
    (fake_plugins.root / "odd/plugin.json").write_text(manifest)
    assert resolve(sb, fake_plugins.root) == f"❌ Malformed manifest: {fake_plugins.root}/odd/plugin.json"
