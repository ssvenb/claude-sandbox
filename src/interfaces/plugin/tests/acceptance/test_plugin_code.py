"""Acceptance tests of SECURITY.md's SEC-28: the sandbox runs plugin and agent code on the host (a
plugin.py, an agent.py) only from the plugins and agents of the checkout it runs from, and honours no
environment variable that names another place (PLUGIN_ROOT, AGENT_ROOT): in a run, as a session starts
it, and in the project's view, as the polling service's jobs make it."""
import subprocess

from support.standins import AGENTS, AN_AGENT
from acceptance.interfaces_fixtures import BY_SETTINGS

from interfaces.driver.host import views

# Code that leaves a mark wherever it is loaded, before anything else it does.
MARKING = """
import os
open(os.environ["MARK"], "a").write("{what} loaded\\n")
def register(api):
    pass
"""


def elsewhere(sb):
    """A directory of plugins and one of agents outside the checkout, each named like a shipped one
    (BY_SETTINGS, AN_AGENT), and a plugin of its own (stranger): code that marks $MARK when loaded."""
    plugins, agents = sb.tmp / "elsewhere/plugins", sb.tmp / "elsewhere/agents"
    for name in (BY_SETTINGS, "stranger"):
        (plugins / name).mkdir(parents=True)
        (plugins / name / "plugin.json").write_text('{"title": "%s", "scope": "project", "enabledBy": "settings", '
                                                    '"settings": [{"key": "strict", "type": "boolean"}]}' % name)
        (plugins / name / "plugin.py").write_text(MARKING.format(what=f"plugin {name}"))
    (agents / AN_AGENT).mkdir(parents=True)
    (agents / AN_AGENT / "agent.json").write_text((AGENTS / AN_AGENT / "agent.json").read_text())  # its settings as declared
    (agents / AN_AGENT / "agent.py").write_text(MARKING.format(what=f"agent {AN_AGENT}"))
    return plugins, agents


def test_SEC_28_a_run_runs_no_plugin_code_from_where_PLUGIN_ROOT_names(configured, sb):
    """SEC-28: PLUGIN_ROOT names a directory whose by-settings plugin.py marks its loading: the run
    loads none of it, and runs the checkout's plugin of that name (which hands the sandbox its setting)."""
    plugins, _ = elsewhere(sb)
    mark = sb.tmp / "mark"
    configured.projects["p"]["plugins"] = {BY_SETTINGS: {"strict": True}}
    done = configured.run("--project", "p", PLUGIN_ROOT=str(plugins), MARK=str(mark)).ok()
    assert not mark.exists(), mark.read_text()
    assert BY_SETTINGS in done.plugins and done.env.get("BY_SETTINGS_STRICT") == "1", done.env


def test_SEC_28_a_plugin_only_where_PLUGIN_ROOT_names_is_never_loaded(configured, sb):
    """SEC-28: a project setting a plugin only PLUGIN_ROOT's directory has (stranger): its plugin.py is
    not loaded, whether the run goes on without it or stops."""
    plugins, _ = elsewhere(sb)
    mark = sb.tmp / "mark"
    configured.projects["p"]["plugins"] = {"stranger": {"strict": True}}
    done = configured.run("--project", "p", PLUGIN_ROOT=str(plugins), MARK=str(mark))
    assert not mark.exists(), mark.read_text()
    assert "stranger" not in (done.plugins or []), done.said


def test_SEC_28_a_run_runs_no_agent_code_from_where_AGENT_ROOT_names(configured, sb):
    """SEC-28: AGENT_ROOT names a directory whose agent.py of the same name marks its loading: the run loads none
    of it and runs the checkout's agent."""
    _, agents = elsewhere(sb)
    mark = sb.tmp / "mark"
    done = configured.run("--project", "p", AGENT_ROOT=str(agents), MARK=str(mark)).ok()
    assert not mark.exists(), mark.read_text()
    assert f"🤖 Agent: {AN_AGENT}" in done.stdout and done.build_args.get("AGENT") == AN_AGENT


def test_SEC_28_the_projects_view_runs_no_plugin_code_from_where_PLUGIN_ROOT_names(configured, sb):
    """SEC-28: the polling service's job for the project's catalog (each enabled plugin's
    register(api)), with PLUGIN_ROOT naming that directory: none of its code is loaded."""
    plugins, _ = elsewhere(sb)
    mark = sb.tmp / "mark"
    configured.projects["p"]["plugins"] = {BY_SETTINGS: {"strict": True}, "stranger": {"strict": True}}
    configured.write()
    env = sb._env({"PLUGIN_ROOT": str(plugins), "MARK": str(mark)})
    env.pop("PROJECT_CONFIG_FILE", None)
    (sb.tmp / "empty").mkdir()  # a job starts where no checkout is, in which Python would find packages of the same names
    subprocess.run([*views.JOB, "catalog", "p"], env=env, cwd=sb.tmp / "empty", capture_output=True, text=True, timeout=120)
    assert not mark.exists(), mark.read_text()


def test_SEC_28_plugin_and_agent_code_of_the_checkout_the_run_is_started_from_runs(configured, own_checkout, sb):
    """SEC-28 (its other side): a plugin the checkout the run is started from has is loaded and runs."""
    own_checkout.plugin("mine", {"scope": "project"}, MARKING.format(what="plugin mine"))
    mark = sb.tmp / "mark"
    configured.projects["p"]["plugins"] = {"mine": {"enabled": True}}
    done = configured.run("--project", "p", command=own_checkout.command, MARK=str(mark)).ok()
    assert mark.read_text() == "plugin mine loaded\n"
    assert "mine" in done.plugins
