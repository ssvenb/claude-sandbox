"""The stand-ins of tests/stubs (CMP-12) are what their interfaces take: a run with them goes through both host stages, the container's stages run, the project's view
has the plugin's part, and their manifests are held to what the real ones are."""
import json
import subprocess
import sys

import pytest

from interfaces.driver.host import auth, catalog, config
from interfaces.plugin.host import api, plugins
from support.standins import A_DRIVER, A_PLUGIN, A_PROVIDER, AGENTS, AN_AGENT, ANOTHER_AGENT, ANOTHER_PLUGIN, DRIVERS, PLUGINS, REPO, component_of


@pytest.fixture
def standins(sb):
    sb.roots(PLUGINS, AGENTS)
    sb.env["AGENT"] = AN_AGENT
    return sb


def loaded(name):
    return api.load(next(p for p in plugins.discover(PLUGINS) if p.name == name), PLUGINS)


@pytest.mark.parametrize("test, component", [
    ("src/common/tests/unit/test_x.py", "src/common"), ("src/common/tests/integration/test_x.py", "src/common"), ("src/common/tests/acceptance/test_x.py", None),
    ("tests/unit/test_x.py", None), ("examples/tests/unit/test_x.py", None), ("examples/tests/integration/test_x.py", None), (".github/tests/unit/test_x.py", ".github"),
])
def test_a_component_s_own_tests_have_them_but_the_examples_have_the_real_ones(test, component):
    """CMP-12, CMP-22."""
    assert component_of(REPO / test) == component


def test_a_run_with_them_goes_through_its_host_stage(standins):
    standins.config({"plugins": {A_PLUGIN: {"enabled": True, "command": "make look"}, ANOTHER_PLUGIN: {"enabled": True}}})
    r = standins.staged(plugins=f"{A_PLUGIN} {ANOTHER_PLUGIN}", home=True, host=True, AGENT_MODEL="small", AN_AGENT_KEEPS_HOME="1").ok()
    assert (r.env["A_PLUGIN_COMMAND"], r.env["ANOTHER_PLUGIN"], r.env["AN_AGENT_MODEL"]) == ("make look", "1", "small")
    assert [v.split(":")[1] for v in r.volumes] == ["/home/node/.an-agent"]


def test_a_refusal_of_theirs_names_the_plugin(standins):
    standins.config({"plugins": {A_PLUGIN: {"enabled": True, "careful": "yes"}}})
    standins.plugin(A_PLUGIN).dies("a-plugin")


def test_the_second_agent_runs_too(standins):
    assert standins.agent(AGENT=ANOTHER_AGENT).ok().env["ANOTHER_AGENT"] == "1"


def test_the_plugin_s_part_of_the_view_and_its_events(standins):
    plugin = loaded(A_PLUGIN)
    assert list(plugin.sources) == ["things"] and plugin.provides == ["things.close"] and plugin.server_argv and plugin.commands
    fn = plugin.event_fns["things"]
    assert fn({"names": ["a"]}, {"names": ["a", "b"]}) == [{"name": "a-plugin.thing.new", "branch": None, "fields": {"thing": "b"}}]


def test_the_provider_mints_for_whom_it_is_asked(standins):
    provider = loaded(A_PROVIDER)
    (kind, mint, gives, answers), = provider.providers

    class Request:
        env, which, without_role = {"A_TOKEN_AUTH": "mine"}, "repo", False
    assert (kind, gives(Request), mint(Request), "host" in answers) == ("a-token", True, "token-of-mine-repo-run", True)


def test_the_agent_lists_its_models_with_a_token_alone():
    def models(**env):
        return json.loads(subprocess.run([sys.executable, AGENTS / AN_AGENT / "host/models.py"], env=env, capture_output=True, text=True, check=True).stdout)
    assert [m["id"] for m in models(AN_AGENT_AUTH="mine")["models"]] == ["large", "small"] and "error" in models()


def test_the_container_s_stages_take_them(standins):
    standins.stub("install", "exit 0")
    r = standins.sh(f'PLUGIN_DIR="{PLUGINS / A_PLUGIN}"; . "$PLUGIN_DIR/root-init.sh"; . "$PLUGIN_DIR/agent-init.sh"; AGENT_DIR="{AGENTS / AN_AGENT}"; . "$AGENT_DIR/agent-init.sh"; "$PLUGIN_DIR/bin/a-tool" hello',
                    A_PLUGIN_COMMAND="make look", PLUGIN_ROOT=PLUGINS, AGENT_ROOT=AGENTS).ok()
    assert "hello" in r.out


def test_their_authentication_types_and_settings_are_known_where_they_are_the_plugins_and_agents(standins):
    assert {"a-token", "an-agent-token", "another-agent-token"} <= set(auth.types({}))
    assert {AN_AGENT, ANOTHER_AGENT} == set(next(s for s in config.kernel({})["settings"] if s["key"] == "agent")["choices"])
    assert catalog.owners()


def test_the_driver_declares_a_flag_a_launcher_and_a_container():
    manifest = json.loads((DRIVERS / A_DRIVER / "driver.json").read_text())
    assert manifest["flags"] and manifest["launchers"] and list(manifest["containers"]) == [A_DRIVER]
