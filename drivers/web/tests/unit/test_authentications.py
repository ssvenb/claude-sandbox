"""drivers/web/domain/authentications.py: your authentications read masked, saved, and their files put in place."""
import json
import os

import pytest
from domain import authentications as a

from interfaces.agent.host import agents as agent_interface
from interfaces.driver.host import auth
from interfaces.plugin.host import plugins as plugin_interface


@pytest.fixture
def file(tmp_path, monkeypatch):
    path = tmp_path / "config/auth.json"
    monkeypatch.setenv("SANDBOX_SETTINGS_DIR", str(path.parent))  # auth.json of the settings directory (SET-31)
    return path


ENTRIES = {"coder": {"type": "github-app", "appId": "1"}, "openai": {"type": "api-key", "key": "sk"}}
MASKED = {"coder": ENTRIES["coder"], "openai": {"type": "api-key", "key": a.MASKED}}


def sent(entries):
    """Entries as a request brings them: its own (write_auth takes the file fields out of them)."""
    return json.loads(json.dumps(entries))


def test_without_a_file_there_are_no_authentications(file):
    got = a.read_auth()
    assert (got["file"], got["exists"], got["config"], got["files"]) == (str(file), False, {}, {})
    assert got["types"]["github-app"] == {"required": ["appId", "privateKeyFile"], "optional": ["host"], "secrets": []}


@pytest.mark.parametrize("text, error", [("{not json", "not valid JSON"), ("[]", "must hold a JSON object")])
def test_a_file_that_is_not_a_json_object_is_left_to_be_fixed_by_hand(file, text, error):
    file.parent.mkdir()
    file.write_text(text)
    file.chmod(0o600)
    with pytest.raises(ValueError, match=error):
        a.read_auth()


def test_a_saved_secret_is_never_read_back_and_the_file_is_yours_alone(file):
    a.write_auth(sent({**ENTRIES, "coder": {**ENTRIES["coder"], "privateKeyFile": "~/k.pem"}}))  # a file has its own place
    assert json.loads(file.read_text()) == ENTRIES and file.stat().st_mode & 0o777 == 0o600
    assert a.read_auth()["config"] == MASKED


@pytest.mark.parametrize("mode", [0o640, 0o604, 0o620, 0o602, 0o610, 0o601], ids=oct)
def test_AUTH_05_a_file_its_group_or_others_have_a_permission_on_is_refused_naming_it(file, mode):
    """AUTH-05: the menu General shows no entry of it, and says how to fix it; a save that would
    read it back (a masked secret) is refused too."""
    file.parent.mkdir()
    file.write_text(json.dumps(ENTRIES))
    file.chmod(mode)
    with pytest.raises(ValueError, match=f"{file}.*chmod 600"):
        a.read_auth()
    with pytest.raises(ValueError, match="chmod 600"):
        a.write_auth(sent(MASKED))


def test_a_secret_sent_back_masked_keeps_the_value_saved_under_its_name(file):
    a.write_auth(sent(ENTRIES))
    a.write_auth(sent(MASKED))
    assert json.loads(file.read_text()) == ENTRIES
    with pytest.raises(ValueError, match="no key saved under this name"):
        a.write_auth(sent({"renamed": MASKED["openai"]}))


@pytest.mark.parametrize("entries, error", [
    ([], "a JSON object of entries"),
    ({"x": "y"}, ".type must be one of"),
    ({"x": {"type": "nope"}}, ".type must be one of"),
    ({"x": {"type": "api-key"}}, "lacks key"),
    ({"a b": {"type": "github-app", "appId": "1"}}, "letters, digits"),  # a type with a file: a name for its directory
])
def test_an_entry_that_is_not_a_complete_one_of_its_type_is_refused_and_nothing_saved(file, entries, error):
    with pytest.raises(ValueError, match=error):
        a.write_auth(entries)
    assert not file.exists()


def test_a_file_is_put_at_its_place_under_the_entrys_name_readable_by_you_alone(file):
    got = a.put_auth_file("coder", "privateKeyFile", b"-----BEGIN KEY-----\n")
    key = file.parent / "auth-files/coder/privateKey"
    told = {"kind": "Key", "size": 20, "modified": int(key.stat().st_mtime)}
    assert got == {"exists": True, "file": told} and key.read_bytes() == b"-----BEGIN KEY-----\n"
    assert key.stat().st_mode & 0o777 == 0o600
    assert key.parent.stat().st_mode & 0o777 == key.parent.parent.stat().st_mode & 0o777 == 0o700
    assert a.read_auth()["files"] == {"coder": {"privateKeyFile": told}}
    assert "auth-files" not in json.dumps(a.read_auth())
    assert a.put_auth_file("coder", "privateKeyFile", None) == {"exists": False, "file": None}
    assert not key.exists() and a.read_auth()["files"] == {}


def test_only_files_in_place_under_a_proper_name_are_listed(file):
    files = file.parent / "auth-files"
    (files / "bad name").mkdir(parents=True)
    (files / "bad name/privateKey").write_text("x")
    (files / "empty").mkdir()
    assert a.auth_files(auth.types(os.environ)) == {}


@pytest.mark.parametrize("name, field, data, error", [
    ("coder", "appId", b"x", "not a file of an authentication"),
    ("..", "privateKeyFile", b"x", "letters, digits"),
    ("coder", "privateKeyFile", b"", "empty"),
    ("coder", "privateKeyFile", b"x" * (a.MAX_AUTH_FILE + 1), "not a key"),
])
def test_a_file_that_is_not_one_of_an_authentication_is_refused(file, name, field, data, error):
    with pytest.raises(ValueError, match=error):
        a.put_auth_file(name, field, data)
    assert not (file.parent / "auth-files/coder").exists()


@pytest.mark.parametrize("field, data, kind", [
    ("privateKeyFile", b"-----BEGIN OPENSSH PRIVATE KEY-----", "OpenSSH private key"),
    ("privateKeyFile", b"-----BEGIN RSA PRIVATE KEY-----", "RSA private key"),
    ("privateKeyFile", b"-----BEGIN EC PRIVATE KEY-----", "EC private key"),
    ("privateKeyFile", b"ssh-rsa AAAA", "Not a PEM key"),
    ("credentialFile", b'{"type": "service_account"}', "Service-account key"),
    ("credentialFile", b'{"type": "authorized_user"}', "User credentials"),
    ("credentialFile", b'{"type": "external_account"}', "Workload identity config"),
    ("credentialFile", b'{"type": "other"}', "JSON credentials"),
    ("credentialFile", b"[]", "Not JSON"),
    ("credentialFile", b"{", "Not JSON"),
])
def test_a_file_is_described_by_its_kind_without_a_byte_of_it(tmp_path, field, data, kind):
    path = tmp_path / "f"
    path.write_bytes(data)
    os.utime(path, (0, 7))
    assert a.describe_file(path, field) == {"kind": kind, "size": len(data), "modified": 7}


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
    assert got["config"] == {"v": {"type": "vault-token", "token": a.MASKED, "addr": "https://vault"}}
    a.write_auth(got["config"])  # sent back masked: the saved token kept
    assert json.loads(file.read_text())["v"]["token"] == "s3cret"
    assert a.put_auth_file("v", "roleFile", b"-----BEGIN RSA PRIVATE KEY-----")["exists"]
    with pytest.raises(ValueError, match="must be one of vault-token"):
        a.write_auth({"g": {"type": "github-app", "appId": "1"}})  # no plugin here declares it
