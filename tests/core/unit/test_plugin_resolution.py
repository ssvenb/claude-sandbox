"""src/orchestrator/plugins.py: discovery, enablement and validation of plugins, and the host stage
that sources them."""
import json

import pytest
from support.harness import orchestrator

from orchestrator import config, plugins

# --- plugins: discovery, enablement, validation (src/orchestrator/plugins.py) ---------------------

@pytest.fixture
def fake_plugins(sb):
    root = sb.tmp / "plugins"

    def make(name, host_sh=None, **manifest):
        (root / name).mkdir(parents=True)
        (root / name / "plugin.json").write_text(json.dumps({"name": name, **manifest}))
        if host_sh:
            (root / name / "host.sh").write_text(host_sh)
    make.root = root
    return make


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
    except orchestrator.Die as e:
        return f"❌ {e}"
    return " ".join(p.name for p in enabled)


def test_plugins_run_in_priority_then_name_order(sb, fake_plugins):
    fake_plugins("zeta", priority=10, defaultEnabled=True)
    fake_plugins("beta", priority=20, defaultEnabled=True)
    fake_plugins("alpha", priority=10, defaultEnabled=True)
    fake_plugins("mid", defaultEnabled=True)  # no priority: 50
    assert resolve(sb, fake_plugins.root) == "alpha zeta beta mid"


def test_discovery_failures(sb, fake_plugins):
    assert resolve(sb, fake_plugins.root) == f"❌ Plugin directory not found: {fake_plugins.root}"
    fake_plugins.root.mkdir()
    assert "No plugins found" in resolve(sb, fake_plugins.root)
    (fake_plugins.root / "broken").mkdir()
    (fake_plugins.root / "broken/plugin.json").write_text("{nope")
    assert "Malformed manifest" in resolve(sb, fake_plugins.root)


def test_enablement_precedence(sb, fake_plugins):
    fake_plugins("on-by-default", defaultEnabled=True)
    fake_plugins("off-by-default", defaultEnabled=False)
    fake_plugins("unspecified")
    root = fake_plugins.root
    assert resolve(sb, root) == "on-by-default"
    sb.config({"plugins": {"on-by-default": {"enabled": False}, "off-by-default": {"enabled": True}, "unspecified": {"enabled": 1}}})
    assert resolve(sb, root) == "off-by-default unspecified"


def test_invalid_enablement_names_its_source(sb, fake_plugins):
    fake_plugins("p")
    sb.config({"plugins": {"p": {"enabled": "sometimes"}}})
    assert '.plugins["p"].enabled) must be 0 or 1' in resolve(sb, fake_plugins.root)


def test_agent_specific_plugins_drop_out_for_other_agents(sb, fake_plugins):
    fake_plugins("claude-only", defaultEnabled=True, requiredAgent="claude")
    fake_plugins("any", defaultEnabled=True)
    assert resolve(sb, fake_plugins.root, AGENT="claude") == "any claude-only"
    assert resolve(sb, fake_plugins.root, AGENT="copilot") == "any"


def test_conflicting_plugins_cannot_run_together(sb, fake_plugins):
    fake_plugins("a", defaultEnabled=True, conflicts=["b"])
    fake_plugins("b", defaultEnabled=True)
    assert "Plugins 'a' and 'b' cannot be enabled together" in resolve(sb, fake_plugins.root, True)
    sb.config({"plugins": {"b": {"enabled": False}}})
    assert resolve(sb, fake_plugins.root, True) == "a"


def test_required_settings_must_be_set(sb, fake_plugins):
    fake_plugins("needy", defaultEnabled=True, requiredEnv=["NEEDY_KEY"],
                 settings=[{"key": "key", "env": "NEEDY_KEY", "label": "Key"}])
    assert "Plugin 'needy' requires its Key to be set in the project's file (.plugins[\"needy\"].key)" in resolve(
        sb, fake_plugins.root, True, PLUGIN_ROOT=fake_plugins.root)
    sb.config({"plugins": {"needy": {"key": "x"}}})
    assert resolve(sb, fake_plugins.root, True, PLUGIN_ROOT=fake_plugins.root) == "needy"


def test_required_capabilities_name_their_providers(sb, fake_plugins):
    fake_plugins("consumer", defaultEnabled=True, requires=["workspace"])
    fake_plugins("prov-a", provides=["workspace"])
    fake_plugins("prov-b", provides=["workspace", "other"])
    fake_plugins("lonely", defaultEnabled=True, requires=["nothing-provides-this"])
    sb.config({"plugins": {"lonely": {"enabled": False}}})
    assert "requires the 'workspace' capability. Enable one of: prov-a,prov-b" in resolve(sb, fake_plugins.root, True)
    sb.config({"plugins": {"lonely": {"enabled": False}, "prov-b": {"enabled": True}}})
    assert resolve(sb, fake_plugins.root, True) == "consumer prov-b"
    sb.config({"plugins": {"consumer": {"enabled": False}}})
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
