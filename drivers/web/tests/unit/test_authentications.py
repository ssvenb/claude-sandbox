"""drivers/web/domain/authentications.py: your authentications read masked, saved, their files, and the sandbox's own identity at Google."""
import json

import pytest
from domain import authentications as a

from interfaces.agent.host import agents as agent_interface
from interfaces.driver.host import settings
from interfaces.driver.host.settings_job import MASKED
from interfaces.plugin.host import plugins as plugin_interface


@pytest.fixture
def file(tmp_path, monkeypatch):
    path = tmp_path / "config/auth.json"
    monkeypatch.setenv("SANDBOX_SETTINGS_DIR", str(path.parent))  # which stands in for the service that keeps them (support/entered.py)
    # What the sandbox ships declares the types: a plugin with one that has a file and one that has a secret.
    keeper = tmp_path / "shipped/keeper"
    keeper.mkdir(parents=True)
    (keeper / "plugin.json").write_text(json.dumps({"authTypes": {
        "github-app": {"required": ["appId", "privateKeyFile"], "optional": ["host"], "secrets": []}, "api-key": {"required": ["key"], "optional": [], "secrets": ["key"]}}}))
    monkeypatch.setattr(plugin_interface, "ROOT", keeper.parent)
    return path


ENTRIES = {"coder": {"type": "github-app", "appId": "1"}, "openai": {"type": "api-key", "key": "sk"}}
SHOWN = {"coder": ENTRIES["coder"], "openai": {"type": "api-key", "key": MASKED}}


def sent(entries):
    """Entries as a request brings them: its own (write_auth takes the file fields out of them)."""
    return json.loads(json.dumps(entries))


def test_while_none_were_entered_there_are_no_authentications(file):
    got = a.read_auth()
    assert (got["config"], got["files"]) == ({}, {}) and set(got) == {"config", "files", "types"}
    assert got["types"]["github-app"] == {"required": ["appId", "privateKeyFile"], "optional": ["host"], "secrets": []}


def test_a_saved_secret_is_never_read_back(file):
    a.write_auth(sent({**ENTRIES, "coder": {**ENTRIES["coder"], "privateKeyFile": "~/k.pem"}}))  # a file has its own place
    assert json.loads(file.read_text()) == ENTRIES
    assert a.read_auth()["config"] == SHOWN


def test_a_secret_sent_back_masked_keeps_the_value_saved_under_its_name(file):
    a.write_auth(sent(ENTRIES))
    a.write_auth(sent(SHOWN))
    assert json.loads(file.read_text()) == ENTRIES
    with pytest.raises(ValueError, match="no key saved under this name"):
        a.write_auth(sent({"renamed": SHOWN["openai"]}))


@pytest.mark.parametrize("entries, error", [
    ([], "is a JSON object"),
    ({"x": "y"}, ".type must be one of"),
    ({"x": {"type": "nope"}}, ".type must be one of"),
    ({"x": {"type": "api-key"}}, "lacks key"),
    ({"a b": {"type": "github-app", "appId": "1"}}, "letters, digits"),  # a type with a file: a name for its directory
])
def test_an_entry_that_is_not_a_complete_one_of_its_type_is_refused_and_nothing_saved(file, entries, error):
    with pytest.raises(ValueError, match=error):
        a.write_auth(entries)
    assert not file.exists()


def test_a_file_is_kept_for_the_entry_and_told_without_a_byte_of_it(file):
    got = a.put_auth_file("coder", "privateKeyFile", b"-----BEGIN KEY-----\n")
    key = file.parent / "auth-files/coder/privateKey"
    told = {"kind": "Key", "size": 20, "modified": int(key.stat().st_mtime)}
    assert got == {"exists": True, "file": told} and key.read_bytes() == b"-----BEGIN KEY-----\n"
    assert a.read_auth()["files"] == {"coder": {"privateKeyFile": told}}
    assert "auth-files" not in json.dumps(a.read_auth())
    assert a.put_auth_file("coder", "privateKeyFile", None) == {"exists": False, "file": None}
    assert not key.exists() and a.read_auth()["files"] == {}


@pytest.mark.parametrize("name, field, data, error", [
    ("coder", "appId", b"x", "not a file of an authentication"),
    ("..", "privateKeyFile", b"x", "letters, digits"),
    ("coder", "privateKeyFile", b"", "empty"),
    ("coder", "privateKeyFile", b"x" * (settings.MOST + 1), "more than a file of the settings may hold"),
])
def test_a_file_that_is_not_one_of_an_authentication_is_refused(file, name, field, data, error):
    with pytest.raises(ValueError, match=error):
        a.put_auth_file(name, field, data)
    assert not (file.parent / "auth-files/coder").exists()


def test_a_type_a_plugin_declares_is_offered_masked_and_saved(file, tmp_path, monkeypatch):
    """The types come from the plugins and agents: one of a plugin's own, its secret never sent back."""
    root = tmp_path / "plugins"
    (root / "vault").mkdir(parents=True)
    (root / "vault/plugin.json").write_text(json.dumps({"authTypes": {
        "vault-token": {"required": ["token", "roleFile"], "optional": ["addr"], "secrets": ["token"]}}}))
    monkeypatch.setattr(plugin_interface, "ROOT", root)
    monkeypatch.setattr(agent_interface, "ROOT", tmp_path / "agents")
    a.write_auth({"v": {"type": "vault-token", "token": "s3cret", "addr": "https://vault"}})
    got = a.read_auth()
    assert got["types"] == {"vault-token": {"required": ["token", "roleFile"], "optional": ["addr"], "secrets": ["token"]}}
    assert got["config"] == {"v": {"type": "vault-token", "token": MASKED, "addr": "https://vault"}}
    a.write_auth(got["config"])  # sent back masked: the saved token kept
    assert json.loads(file.read_text())["v"]["token"] == "s3cret"
    assert a.put_auth_file("v", "roleFile", b"-----BEGIN RSA PRIVATE KEY-----")["exists"]
    with pytest.raises(ValueError, match="must be one of vault-token"):
        a.write_auth({"g": {"type": "github-app", "appId": "1"}})  # no plugin here declares it


def test_what_google_is_asked_is_the_credentials_services_to_answer(monkeypatch):
    """AUTH-37 to AUTH-46: what is wrong with it a bad request."""
    asked = []

    class Credentials:
        def __init__(self, env=None):
            pass

        def google(self, **what):
            asked.append(what)
            if "provider" in what:
                raise settings.Error("bad_request", "it ends before 'locations'")
            return {"issuer": "x"}
    monkeypatch.setattr(settings, "Credentials", Credentials)
    assert a.google() == a.google(check="cloud") == {"issuer": "x"} and asked == [{}, {"check": "cloud"}]
    with pytest.raises(ValueError, match="it ends before"):
        a.google(provider="projects/1")
