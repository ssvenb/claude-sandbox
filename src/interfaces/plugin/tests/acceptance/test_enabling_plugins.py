"""Acceptance tests of REQUIREMENTS.md's Plugins › Enabling plugins (PLG-01..05, PLG-08, PLG-09,
PLG-43): which plugins a run runs, from this machine's settings, as a session starts it: the plugins
it says it runs, the sandbox's ENABLED_PLUGINS, and the image's build arg of the same name (what is
installed into it)."""
import json

import pytest
from support.standins import AN_AGENT, ANOTHER_AGENT, ANOTHER_PLUGIN

from acceptance.interfaces_fixtures import BY_SETTINGS


def ran(done) -> list[str]:
    done.ok()
    return done.plugins


# --- PLG-01 ----------------------------------------------------------------------------------------

def test_PLG_01_a_configuration_that_switches_nothing_on_and_sets_nothing_runs_no_plugin(configured):
    """PLG-01: every plugin is shipped, none runs for a configuration that neither switches one on nor
    sets a setting of a settings-enabled one; none is installed into the image."""
    done = configured.run("--project", "p")
    assert ran(done) == []
    assert done.build_args.get("ENABLED_PLUGINS", "") == ""


# --- PLG-02, PLG-03 --------------------------------------------------------------------------------

@pytest.mark.parametrize("value", [True, 1, "1", "true", "yes", "on"])
def test_PLG_02_a_switch_turned_on_runs_the_plugin(configured, value):
    """PLG-02: a plugin of a switch, of scope project, switched on in the project file by true, 1, yes or on."""
    configured.projects["p"]["plugins"] = {ANOTHER_PLUGIN: {"enabled": value}}
    assert ANOTHER_PLUGIN in ran(configured.run("--project", "p"))


@pytest.mark.parametrize("value", [False, 0, "0", "false", "no", "off", None, ""])
def test_PLG_02_a_switch_turned_off_or_left_empty_runs_nothing(configured, value):
    """PLG-02: false, 0, no, off, null or "" is off."""
    configured.projects["p"]["plugins"] = {ANOTHER_PLUGIN: {"enabled": value}}
    assert ANOTHER_PLUGIN not in ran(configured.run("--project", "p"))


def test_PLG_02_a_switch_is_taken_from_the_file_of_the_plugins_scope(configured, own_checkout):
    """PLG-02: one whose scope is the project group's: switched on in groups/g.json, it runs."""
    own_checkout.plugin("of-a-group", {"scope": "group"})
    configured.groups["g"]["plugins"] = {"of-a-group": {"enabled": True}}
    assert "of-a-group" in ran(configured.run("--project", "p"))


@pytest.mark.parametrize("value", ["maybe", 2, [True], {"on": True}])
def test_PLG_03_a_switch_of_another_value_aborts_the_run_naming_it(configured, value):
    """PLG-03: any other value of a switch: the run is aborted, naming the value."""
    configured.projects["p"]["plugins"] = {ANOTHER_PLUGIN: {"enabled": value}}
    done = configured.run("--project", "p")
    assert done.returncode != 0 and not done.env, done.said
    shown = {value} if isinstance(value, str) else {json.dumps(value), json.dumps(value, separators=(",", ":")), str(value)}
    assert any(s in done.stderr for s in shown), done.stderr


def test_PLG_03_a_bad_switch_aborts_the_run_whatever_agent_runs(configured, own_checkout):
    """PLG-03: the plugin's requiredAgent is another agent than the one that runs (PLG-08 would skip
    it): its switch's bad value still aborts the run."""
    own_checkout.plugin("for-another", {"scope": "project", "requiredAgent": ANOTHER_AGENT})
    configured.projects["p"]["plugins"] = {"for-another": {"enabled": "maybe"}}
    done = configured.run("--project", "p", command=own_checkout.command)
    assert done.returncode != 0 and not done.env, done.said
    assert "maybe" in done.stderr, done.stderr


# --- PLG-04, PLG-43, PLG-05 ------------------------------------------------------------------------

@pytest.mark.parametrize("plugin, settings", [
    (BY_SETTINGS, {"strict": False}),
    (BY_SETTINGS, {"tools": ["apt"]}),
])
def test_PLG_04_PLG_05_a_settings_enabled_plugin_runs_once_one_of_its_settings_is_given_a_value(configured, plugin, settings):
    """PLG-04, PLG-05: a value that is not an empty one (false is one) runs the plugin, with no switch."""
    configured.projects["p"]["plugins"] = {plugin: settings}
    assert plugin in ran(configured.run("--project", "p"))


def test_PLG_04_a_setting_of_the_groups_file_runs_it_too(configured, own_checkout):
    """PLG-04: the run's configuration is the project's file, its group's and its role's: a
    settings-enabled plugin's group setting in groups/g.json runs it."""
    own_checkout.plugin("by-group", {"scope": "project", "enabledBy": "settings",
                                     "settings": [{"key": "level", "scope": "group", "type": "string"}]})
    configured.groups["g"]["plugins"] = {"by-group": {"level": "high"}}
    assert "by-group" in ran(configured.run("--project", "p", command=own_checkout.command))


@pytest.mark.parametrize("plugin, settings", [
    (BY_SETTINGS, {"tools": []}),
    (BY_SETTINGS, {"strict": None}),
    ("by-a-text", {"text": "   "}),
    ("by-a-text", {"map": {}}),
])
def test_PLG_04_settings_given_only_empty_values_run_nothing(configured, own_checkout, plugin, settings):
    """PLG-04: null, "" or only blanks, [] or {}: no value; the plugin does not run."""
    own_checkout.plugin("by-a-text", {"scope": "project", "enabledBy": "settings", "settings": [{"key": "text", "type": "string", "label": "Text"}, {"key": "map", "type": "map", "label": "Map"}]})
    configured.projects["p"]["plugins"] = {plugin: settings}
    assert plugin not in ran(configured.run("--project", "p"))


@pytest.mark.parametrize("value", [True, False, "off"])
def test_PLG_43_a_switch_given_to_a_settings_enabled_plugin_aborts_the_run(configured, value):
    """PLG-43: `enabled` on a settings-enabled plugin, other than null or "": the run is aborted,
    saying the plugin has no switch and runs once any of its settings is set."""
    configured.projects["p"]["plugins"] = {BY_SETTINGS: {"enabled": value, "strict": True}}
    done = configured.run("--project", "p")
    assert done.returncode != 0 and not done.env, done.said
    assert BY_SETTINGS in done.stderr and "no switch" in done.stderr and "settings" in done.stderr, done.stderr


@pytest.mark.parametrize("value", [None, ""])
def test_PLG_43_an_empty_switch_on_a_settings_enabled_plugin_is_no_matter(configured, value):
    """PLG-43 (its other side): `enabled` null or "" (what a form leaves): the run goes on, the plugin
    run by its settings."""
    configured.projects["p"]["plugins"] = {BY_SETTINGS: {"enabled": value, "strict": True}}
    assert BY_SETTINGS in ran(configured.run("--project", "p"))


# --- PLG-08, PLG-09 --------------------------------------------------------------------------------

def test_PLG_08_PLG_09_a_plugin_for_another_agent_is_skipped_without_an_error_and_not_installed(configured, own_checkout):
    """PLG-08: a plugin switched on whose requiredAgent is not the running agent is skipped,
    the run going on; PLG-09: the image is built with the plugins that run, and no other."""
    own_checkout.plugin("for-another", {"scope": "project", "requiredAgent": ANOTHER_AGENT})
    own_checkout.plugin("for-this-one", {"scope": "project", "requiredAgent": AN_AGENT})
    configured.projects["p"]["plugins"] = {"for-another": {"enabled": True}, "for-this-one": {"enabled": True},
                                           ANOTHER_PLUGIN: {"enabled": True}, BY_SETTINGS: {"tools": ["apt"]}}
    done = configured.run("--project", "p", command=own_checkout.command)
    running = ran(done)
    assert "for-another" not in running and {"for-this-one", ANOTHER_PLUGIN, BY_SETTINGS} <= set(running), running
    assert "❌" not in done.said and "for-another" not in done.stderr, done.stderr
    assert sorted(done.build_args.get("ENABLED_PLUGINS", "").split()) == sorted(running), done.build_args
