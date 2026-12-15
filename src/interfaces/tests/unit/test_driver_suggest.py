"""src/interfaces/driver/host/suggest.py: a plugin's `suggest`, run for a driver with the group's
repos and the entry's authentication filled in (TOK-41)."""
import json

import pytest

from interfaces.agent.host import agents as agent_interface
from interfaces.driver.host import suggest
from interfaces.plugin.host import plugins as plugin_interface


@pytest.fixture
def world(tmp_path, monkeypatch):
    plugins, config = tmp_path / "plugins", tmp_path / "config"
    projects = config / "claude-sandbox/projects"  # the settings directory's (SET-31)
    (plugins / "p").mkdir(parents=True)
    (plugins / "git").mkdir()
    projects.mkdir(parents=True)
    (plugins / "git/plugin.json").write_text(json.dumps({"enabledBy": "settings", "settings": [
        {"key": "repo", "env": "REPO_URL", "type": "string"}]}))
    (plugins / "p/plugin.json").write_text(json.dumps({
        "suggest": "s.sh", "authTypes": {"x": {"required": ["id"], "optional": [], "secrets": []}},
        "settings": [{"key": "tokens", "scope": "role", "type": "list",
                      "kinds": {"x": {"env": "X_AUTH", "fills": {"id": "X_ID"}}}}]}))
    script = plugins / "p/s.sh"
    script.write_text('#!/bin/sh\nprintf \'{"asked": %s, "id": "%s"}\' "$(cat)" "${X_ID:-}"\n')
    script.chmod(0o755)
    for name, group, repo in (("a", "work", "https://github.com/o/a"), ("b", "work", None), ("c", "home", "https://github.com/o/c")):
        (projects / f"{name}.json").write_text(json.dumps({"group": group, **({"plugins": {"git": {"repo": repo}}} if repo else {})}))
    (config / "claude-sandbox/settings.json").write_text(json.dumps({"groups": ["work", "home"]}))
    auth = config / "claude-sandbox/auth.json"
    auth.write_text(json.dumps({"bot": {"type": "x", "id": "42"}}))
    auth.chmod(0o600)
    monkeypatch.setattr(plugin_interface, "ROOT", plugins)  # the checkout's, for this test (SEC-28)
    monkeypatch.setattr(agent_interface, "ROOT", tmp_path / "agents")
    return {"SANDBOX_SETTINGS_DIR": str(config / "claude-sandbox"), "HOME": str(tmp_path), "PATH": "/usr/bin:/bin",
            "X_ID": "from your shell"}


def test_it_is_asked_with_the_groups_repos_and_the_entrys_authentication(world):
    got = suggest.suggest("p", "work", {"kind": "x", "auth": "bot"}, world)
    assert got == {"asked": {"group": "work", "repos": ["https://github.com/o/a"], "value": {"kind": "x", "auth": "bot"}},
                   "id": "42"}


def test_an_authentication_that_is_none_is_said_and_nothing_of_yours_is_handed_over(world):
    got = suggest.suggest("p", "work", {"kind": "x", "auth": "ghost"}, world)
    assert got["id"] == "" and "No authentication 'ghost'" in got["error"]


@pytest.mark.parametrize("name", ["git", "nope", "../p", None])
def test_a_plugin_without_suggest_says_so(world, name):
    with pytest.raises(suggest.SuggestFailed, match="suggests nothing"):
        suggest.suggest(name, "work", None, world)


@pytest.mark.parametrize("given", ["absolute", "relative", "unset"])
def test_it_is_handed_the_settings_directory_as_an_absolute_path(world, tmp_path, monkeypatch, given):
    """AUTH-24 (#390): where an entry without `fills` would be read from."""
    (tmp_path / "plugins/p/s.sh").write_text('#!/bin/sh\ncat >/dev/null; printf \'{"dir": "%s"}\' "${SANDBOX_SETTINGS_DIR:-}"\n')
    monkeypatch.chdir(tmp_path)
    expected = world["SANDBOX_SETTINGS_DIR"]
    if given == "relative":
        world["SANDBOX_SETTINGS_DIR"] = "config/claude-sandbox"
    elif given == "unset":
        del world["SANDBOX_SETTINGS_DIR"]
        expected = str(tmp_path / ".config/claude-sandbox")
    assert suggest.suggest("p", "work", None, world) == {"dir": expected}
