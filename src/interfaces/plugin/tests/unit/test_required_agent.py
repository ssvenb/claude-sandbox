"""A plugin tied to an agent (`requiredAgent`), by the agent's name or by one of the features that its manifest has (src/interfaces/plugin/host/plugins.py)."""
import pytest

from interfaces.plugin.host import plugins


class Project:
    config_file, config = "p.json", {"plugins": {}}

    def plugin_setting(self, name, key):
        return "true"


@pytest.mark.parametrize("agent, features, runs", [("one", (), True), ("other", ("one",), True), ("other", ("two",), False), ("other", (), False)])
def test_PLG_08_a_plugin_runs_with_the_agent_it_requires_alone(fake_plugins, agent, features, runs):
    fake_plugins("tied", requiredAgent="one")
    fake_plugins("any")
    assert [p.name for p in plugins.resolve(plugins.discover(fake_plugins.root), {}, Project(), agent, features)] == ["any"] + ["tied"] * runs
