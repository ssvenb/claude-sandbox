"""src/interfaces/driver/host/catalog.py: what the sandbox ships, as a driver asks for it."""
import json
from pathlib import Path

import pytest

from interfaces.driver.host import catalog, config


@pytest.fixture
def shipped(tmp_path, monkeypatch):
    """Plugins and agents under roots of the test's, as PLUGIN_ROOT and AGENT_ROOT name them, and a kernel."""
    def put(rel, data):
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data if isinstance(data, str) else json.dumps(data))
    put("plugins/b/plugin.json", {"description": "B"})
    put("plugins/a/plugin.json", {"settings": [{"key": "x", "env": "A_X"}]})
    put("plugins/broken/plugin.json", "{")
    put("plugins/list/plugin.json", [])
    put("plugins/none/host.sh", "")
    put("agents/claude/agent.json", {"signIn": ["claude", "login"]})
    put("agents/odd/agent.json", "nope")
    put("kernel.json", {"settings": [{"key": "agent", "env": "AGENT"}]})
    monkeypatch.setenv("PLUGIN_ROOT", str(tmp_path / "plugins"))
    monkeypatch.setenv("AGENT_ROOT", str(tmp_path / "agents"))
    monkeypatch.setattr(config, "KERNEL", tmp_path / "kernel.json")
    return tmp_path


def test_the_plugins_and_agents_are_listed_by_name_with_their_manifests_and_a_broken_one_left_out(shipped):
    assert catalog.plugins() == [("a", {"settings": [{"key": "x", "env": "A_X"}]}), ("b", {"description": "B"})]
    assert catalog.agents() == [("claude", {"signIn": ["claude", "login"]})]
    assert catalog.kernel() == {"settings": [{"key": "agent", "env": "AGENT"}]}


def test_nothing_it_hands_a_driver_says_where_the_agents_and_plugins_are(shipped):
    """Their directories stay in the interfaces: a driver gets names and manifests, and has the
    agents' hooks run for it (agents.py)."""
    def walk(value):
        if isinstance(value, dict):
            return [x for v in [*value.keys(), *value.values()] for x in walk(v)]
        if isinstance(value, (list, tuple)):
            return [x for v in value for x in walk(v)]
        if hasattr(value, "__dict__"):
            return walk(vars(value))
        return [value]
    handed = walk([catalog.plugins(), catalog.agents(), catalog.kernel(), catalog.owners()])
    assert not [v for v in handed if isinstance(v, Path) or (isinstance(v, str) and str(shipped) in v)]
    assert not hasattr(catalog, "agent")


def test_the_roots_may_be_given_instead_of_the_environment(shipped, tmp_path_factory):
    other = tmp_path_factory.mktemp("other")
    (other / "p").mkdir()
    (other / "p/plugin.json").write_text("{}")
    assert catalog.plugins({"PLUGIN_ROOT": str(other)}) == [("p", {})]


def test_the_owners_are_the_sandbox_its_agents_and_its_plugins(shipped):
    assert [o.where for o in catalog.owners()] == [(), ("agents", "claude"), ("agents", "odd"), ("plugins", "a"),
                                                   ("plugins", "b"), ("plugins", "broken"), ("plugins", "list")]


def test_without_a_kernel_the_sandbox_declares_nothing(shipped):
    (shipped / "kernel.json").unlink()
    assert catalog.kernel() == {}


def test_what_serves_a_contract_is_the_driver_that_declares_it_run_by_this_python(tmp_path):
    def driver(name, manifest, command="main.py"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "driver.json").write_text(json.dumps(manifest))
        if command:
            (tmp_path / name / command).write_text("")
    driver("a-web", {"serves": []})
    driver("b-broken", {"serves": ["delegation"], "command": "../escape.py"})
    driver("c-missing", {"serves": ["delegation"], "command": "gone.py"}, command=None)
    driver("d-orchestrator", {"serves": ["delegation"], "command": "main.py"})
    env = {"DRIVER_ROOT": str(tmp_path)}
    assert catalog.server("delegation", env) == [catalog.sys.executable, str(tmp_path / "d-orchestrator/main.py")]
    assert catalog.server("other", env) == []
    assert catalog.server("delegation", {"DRIVER_ROOT": str(tmp_path / "none")}) == []


def test_the_checkouts_orchestrator_serves_delegation():
    assert catalog.server("delegation", {})[1].endswith("drivers/orchestrator/main.py")
