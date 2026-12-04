"""src/interfaces/driver/host/catalog.py: what the sandbox ships, as a driver asks for it."""
import json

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


def test_an_agent_is_its_directory_and_its_manifest(shipped):
    found = catalog.agent("claude")
    assert (found.name, found.dir, found.manifest) == ("claude", shipped / "agents/claude", {"signIn": ["claude", "login"]})
    for name in ("odd", "missing", "../agents/claude", "", None):
        assert catalog.agent(name) is None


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
