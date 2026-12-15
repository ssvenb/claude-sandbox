"""src/interfaces/driver/host/catalog.py: what the sandbox ships, as a driver asks for it."""
import json
from pathlib import Path

import pytest

from interfaces.agent.host import agents as agent_interface
from interfaces.driver.host import catalog, config
from interfaces.plugin.host import plugins as plugin_interface


@pytest.fixture
def shipped(tmp_path, monkeypatch):
    """Plugins and agents under roots of the test's (the checkout's, for this test: SEC-28), and a kernel."""
    def put(rel, data):
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data if isinstance(data, str) else json.dumps(data))
    put("plugins/b/plugin.json", {"description": "B"})
    put("plugins/a/plugin.json", {"settings": [{"key": "x", "env": "A_X"}]})
    put("plugins/broken/plugin.json", "{")
    put("plugins/list/plugin.json", [])
    put("plugins/none/root-init.sh", "")
    put("agents/claude/agent.json", {"signIn": ["claude", "login"]})
    put("agents/odd/agent.json", "nope")
    put("kernel.json", {"settings": [{"key": "agent", "env": "AGENT", "type": "enum"}]})
    monkeypatch.setattr(plugin_interface, "ROOT", tmp_path / "plugins")
    monkeypatch.setattr(agent_interface, "ROOT", tmp_path / "agents")
    monkeypatch.setattr(config, "KERNEL", tmp_path / "kernel.json")
    return tmp_path


def test_the_plugins_and_agents_are_listed_by_name_with_their_manifests_and_a_broken_one_left_out(shipped):
    assert catalog.plugins() == [("a", {"settings": [{"key": "x", "env": "A_X"}]}), ("b", {"description": "B"})]
    [(name, manifest)] = catalog.agents()
    assert (name, manifest["signIn"]) == ("claude", ["claude", "login"])
    assert catalog.kernel() == {"settings": [{"key": "agent", "env": "AGENT", "type": "enum", "choices": ["claude"]}]}


def test_the_agents_with_a_chat_bridge_are_those_with_a_chat_mjs(shipped):
    """WEB-134: an agent without one runs in a terminal only."""
    assert catalog.chats() == set()
    (shipped / "agents/claude/chat.mjs").write_text("")
    (shipped / "agents/odd/chat.mjs").write_text("")  # its manifest unreadable: no agent at all
    assert catalog.chats() == {"claude"}


def test_each_agent_has_its_profiles_of_what_the_sandbox_and_it_declare_of_scope_profile(shipped):
    """SET-45, SET-46: a list of this machine's settings, each profile a name and the settings of a profile."""
    (shipped / "kernel.json").write_text(json.dumps({"settings": [{"key": "agentVersion", "scope": "profile"}, {"key": "agent"}]}))
    (shipped / "agents/claude/agent.json").write_text(json.dumps(
        {"settings": [{"key": "auth", "scope": "profile"}, {"key": "homeMount", "scope": "system"}]}))
    [(_, manifest)] = catalog.agents()
    profiles = manifest["settings"][-1]
    assert (profiles["key"], profiles["scope"], profiles["type"], profiles["items"]["title"]) == ("profiles", "system", "list", "name")
    assert [f["key"] for f in profiles["items"]["fields"]] == ["name", "agentVersion", "auth"]
    assert profiles["items"]["fields"][0]["required"] and profiles["items"]["fields"][0]["pattern"] == "[A-Za-z0-9_-]{1,64}"
    assert catalog.owners()[1].manifest == manifest  # what the scopes take: the same


def test_the_agent_to_pick_is_one_of_the_agents_shipped(shipped):
    """The agent setting's choices are the agents there are, not a list kept by hand: one added
    under agents/ is offered at once, the form and the scopes alike; a broken one is not."""
    (shipped / "agents/deepseek").mkdir()
    (shipped / "agents/deepseek/agent.json").write_text("{}")
    for kernel in (catalog.kernel(), catalog.owners()[0].manifest):
        assert kernel["settings"][0]["choices"] == ["claude", "deepseek"]


def test_a_maps_keys_from_its_plugins_file_are_read_into_keys(shipped):
    """TOK-65: keysFrom, in a list's object, read into keys."""
    (shipped / "plugins/k").mkdir()
    (shipped / "plugins/k/names.json").write_text('{"names": {"contents": "Contents"}}')
    (shipped / "plugins/k/plugin.json").write_text(json.dumps({"settings": [
        {"key": "t", "type": "list", "items": {"type": "object", "fields": [
            {"key": "p", "type": "map", "keysFrom": ["names.json", "names"]}]}}]}))
    [t] = dict(catalog.plugins())["k"]["settings"]
    assert t["items"]["fields"][0] == {"key": "p", "type": "map", "keys": ["contents"]}


@pytest.mark.parametrize("keys_from", [["gone.json", "names"], ["names.json", "gone"], ["../a/plugin.json", "settings"]])
def test_a_keys_from_it_cannot_read_or_outside_its_plugin_leaves_the_plugin_out_naming_it(shipped, caplog, keys_from):
    """#376, #377: a missing file or key, or a file outside the plugin's folder, is a broken manifest, said aloud."""
    (shipped / "plugins/k").mkdir()
    (shipped / "plugins/k/names.json").write_text('{"names": {"contents": "Contents"}}')
    (shipped / "plugins/k/plugin.json").write_text(json.dumps({"settings": [
        {"key": "q", "type": "map", "keysFrom": keys_from}]}))
    assert "k" not in dict(catalog.plugins())
    assert "plugin k" in caplog.text and keys_from[0] in caplog.text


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


def test_no_variable_names_another_place_for_the_plugins_or_agents(shipped, tmp_path_factory):
    """SEC-28: PLUGIN_ROOT and AGENT_ROOT, set, name no other place: the checkout's are listed."""
    other = tmp_path_factory.mktemp("other")
    (other / "p").mkdir()
    (other / "p/plugin.json").write_text("{}")
    (other / "q/agent.json").parent.mkdir()
    (other / "q/agent.json").write_text("{}")
    env = {"PLUGIN_ROOT": str(other), "AGENT_ROOT": str(other)}
    assert [n for n, _ in catalog.plugins(env)] == ["a", "b"]
    assert [n for n, _ in catalog.agents(env)] == ["claude"]


def test_the_owners_are_the_sandbox_its_agents_and_its_plugins(shipped):
    assert [o.where for o in catalog.owners()] == [(), ("agents", "claude"), ("agents", "odd"), ("plugins", "a"),
                                                   ("plugins", "b"), ("plugins", "broken"), ("plugins", "list")]


def test_without_a_kernel_the_sandbox_declares_nothing(shipped):
    (shipped / "kernel.json").unlink()
    assert catalog.kernel() == {}

