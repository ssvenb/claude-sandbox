"""Acceptance tests of REQUIREMENTS.md's Plugins › Enabling plugins (PLG-01..05, PLG-08, PLG-09,
PLG-43): which plugins a run runs, from this machine's settings, as a session starts it: the plugins
it says it runs, the sandbox's ENABLED_PLUGINS, and the image's build arg of the same name (what is
installed into it)."""
import json

import pytest
from support.harness import REPO

PLUGINS_LINE = "🔌 Plugins: "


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
    """PLG-02: vs-code (a switch, of scope project) switched on in the project file by true, 1, yes or on."""
    configured.projects["p"]["plugins"] = {"vs-code": {"enabled": value}}
    assert "vs-code" in ran(configured.run("--project", "p"))


@pytest.mark.parametrize("value", [False, 0, "0", "false", "no", "off", None, ""])
def test_PLG_02_a_switch_turned_off_or_left_empty_runs_nothing(configured, value):
    """PLG-02: false, 0, no, off, null or "" is off."""
    configured.projects["p"]["plugins"] = {"vs-code": {"enabled": value}}
    assert "vs-code" not in ran(configured.run("--project", "p"))


def test_PLG_02_a_switch_is_taken_from_the_file_of_the_plugins_scope(configured):
    """PLG-02: github's scope is the project group's (GH-01): switched on in groups/g.json, it runs."""
    configured.groups["g"]["plugins"] = {"github": {"enabled": True}}
    assert "github" in ran(configured.run("--project", "p"))


@pytest.mark.parametrize("value", ["maybe", 2, "enabled", [True], {"on": True}])
def test_PLG_03_a_switch_of_another_value_aborts_the_run_naming_it(configured, value):
    """PLG-03: any other value of a switch: the run is aborted, naming the value."""
    configured.projects["p"]["plugins"] = {"vs-code": {"enabled": value}}
    done = configured.run("--project", "p")
    assert done.returncode != 0 and not done.env, done.said
    shown = {value} if isinstance(value, str) else {json.dumps(value), json.dumps(value, separators=(",", ":")), str(value)}
    assert any(s in done.stderr for s in shown), done.stderr


def test_PLG_03_a_bad_switch_aborts_the_run_whatever_agent_runs(configured, own_checkout):
    """PLG-03: the plugin's requiredAgent is another agent than the one that runs (PLG-08 would skip
    it): its switch's bad value still aborts the run."""
    own_checkout.plugin("for-copilot", {"scope": "project", "requiredAgent": "copilot"})
    configured.projects["p"]["plugins"] = {"for-copilot": {"enabled": "maybe"}}
    done = configured.run("--project", "p", command=own_checkout.command)
    assert done.returncode != 0 and not done.env, done.said
    assert "maybe" in done.stderr, done.stderr


# --- PLG-04, PLG-43, PLG-05 ------------------------------------------------------------------------

@pytest.mark.parametrize("plugin, settings", [
    ("permissions", {"sudo": True}),
    ("permissions", {"sudo": False}),
    ("permissions", {"tools": ["apt"]}),
    ("project-setup", {"apt": ["curl"]}),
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
    ("permissions", {"tools": []}),
    ("permissions", {"sudo": None}),
    ("project-setup", {"node": "   "}),
    ("project-setup", {"node": " \t", "apt": None}),
    ("upstream-proxy", {"routes": []}),
    ("project-setup", {"apt": [], "npm": []}),
    ("vpn", {"services": []}),
])
def test_PLG_04_settings_given_only_empty_values_run_nothing(configured, plugin, settings):
    """PLG-04: null, "" or only blanks, [] or {}: no value; the plugin does not run."""
    configured.projects["p"]["plugins"] = {plugin: settings}
    assert plugin not in ran(configured.run("--project", "p"))


@pytest.mark.parametrize("value", [True, False, "yes", "off", 1, 0])
def test_PLG_43_a_switch_given_to_a_settings_enabled_plugin_aborts_the_run(configured, value):
    """PLG-43: `enabled` on a settings-enabled plugin, other than null or "": the run is aborted,
    saying the plugin has no switch and runs once any of its settings is set."""
    configured.projects["p"]["plugins"] = {"permissions": {"enabled": value, "sudo": True}}
    done = configured.run("--project", "p")
    assert done.returncode != 0 and not done.env, done.said
    assert "permissions" in done.stderr and "no switch" in done.stderr and "settings" in done.stderr, done.stderr


@pytest.mark.parametrize("value", [None, ""])
def test_PLG_43_an_empty_switch_on_a_settings_enabled_plugin_is_no_matter(configured, value):
    """PLG-43 (its other side): `enabled` null or "" (what a form leaves): the run goes on, the plugin
    run by its settings."""
    configured.projects["p"]["plugins"] = {"permissions": {"enabled": value, "sudo": True}}
    assert "permissions" in ran(configured.run("--project", "p"))


SETTINGS_ENABLED = {"token-auth", "permissions", "virtualization", "project-setup", "upstream-proxy", "vpn"}


def test_PLG_05_these_six_are_enabled_by_their_settings_every_other_plugin_by_its_switch(configured):
    """PLG-05: a run with a setting of every other shipped plugin set (its first) but no switch runs
    none of them (git-workspace and orchestrator among them); each of the six (vpn by a service,
    VPN-01), given only `enabled: true`, is refused for having no switch."""
    shipped = sorted(p.parent.name for p in (REPO / "plugins").glob("*/plugin.json"))
    others = [name for name in shipped if name not in SETTINGS_ENABLED]
    assert others, shipped
    sections = {}
    for name in others:
        settings = json.loads((REPO / f"plugins/{name}/plugin.json").read_text()).get("settings") or []
        project_scoped = [s for s in settings if s.get("scope") in (None, "project") and s.get("type") == "string"]
        if project_scoped:
            sections[name] = {project_scoped[0]["key"]: "set"}
    configured.projects["p"]["plugins"] = sections
    done = configured.run("--project", "p")
    assert "git-workspace" in others and "orchestrator" in others, others
    assert not set(ran(done)) & set(others), done.plugins
    for name in sorted(SETTINGS_ENABLED):
        configured.projects["p"]["plugins"] = {name: {"enabled": True}}
        done = configured.run("--project", "p")
        assert done.returncode != 0 and "no switch" in done.stderr, f"{name}: {done.said}"


@pytest.mark.parametrize("settings", [{"baseBranch": "dev"}, {"branchGuard": False, "userName": "Bot"}])
def test_PLG_05_GW_01_git_workspace_runs_by_its_switch_alone_not_by_its_settings(configured, settings):
    """PLG-05, GW-01: git-workspace's settings set (the project's baseBranch, the group's branchGuard
    and userName) and a repo (CFG-04) but no switch: it does not run; switched on in the project file
    (`enabled: true`), it does, its settings refusing nothing."""
    configured.projects["p"]["repo"] = "https://example.com/r.git"
    for k, v in settings.items():
        where = configured.groups["g"] if k in ("branchGuard", "userName") else configured.projects["p"]
        where.setdefault("plugins", {}).setdefault("git-workspace", {})[k] = v
    assert "git-workspace" not in ran(configured.run("--project", "p"))
    configured.projects["p"].setdefault("plugins", {}).setdefault("git-workspace", {})["enabled"] = True
    assert "git-workspace" in ran(configured.run("--project", "p"))


# --- PLG-08, PLG-09 --------------------------------------------------------------------------------

def test_PLG_08_PLG_09_a_plugin_for_another_agent_is_skipped_without_an_error_and_not_installed(configured, own_checkout):
    """PLG-08: a plugin switched on whose requiredAgent is not the running agent (claude) is skipped,
    the run going on; PLG-09: the image is built with the plugins that run, and no other."""
    own_checkout.plugin("for-copilot", {"scope": "project", "requiredAgent": "copilot"})
    own_checkout.plugin("for-claude", {"scope": "project", "requiredAgent": "claude"})
    configured.projects["p"]["plugins"] = {"for-copilot": {"enabled": True}, "for-claude": {"enabled": True},
                                           "vs-code": {"enabled": True}, "permissions": {"tools": ["apt"]}}
    done = configured.run("--project", "p", command=own_checkout.command)
    running = ran(done)
    assert "for-copilot" not in running and {"for-claude", "vs-code", "permissions"} <= set(running), running
    assert "❌" not in done.said and "for-copilot" not in done.stderr, done.stderr
    assert sorted(done.build_args.get("ENABLED_PLUGINS", "").split()) == sorted(running), done.build_args
