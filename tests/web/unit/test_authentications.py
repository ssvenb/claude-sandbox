"""src/server/domain/authentications.py: your authentications read masked, saved, and their files put in place."""
import json
import os

import pytest

from domain import authentications as a


@pytest.fixture
def file(tmp_path, monkeypatch):
    path = tmp_path / "config/auth.json"
    monkeypatch.setenv("SANDBOX_AUTH_FILE", str(path))
    return path


ENTRIES = {"coder": {"type": "github-app", "appId": "1"}, "openai": {"type": "api-key", "key": "sk"}}
MASKED = {"coder": ENTRIES["coder"], "openai": {"type": "api-key", "key": a.MASKED}}


def sent(entries):
    """Entries as a request brings them: its own (write_auth takes the file fields out of them)."""
    return json.loads(json.dumps(entries))


def test_without_a_file_there_are_no_authentications(file):
    got = a.read_auth()
    assert (got["file"], got["exists"], got["config"], got["files"]) == (str(file), False, {}, {})
    assert got["types"]["github-app"] == {"required": ["appId", "privateKeyFile"], "optional": ["host", "username"]}


@pytest.mark.parametrize("text, error", [("{not json", "not valid JSON"), ("[]", "must hold a JSON object")])
def test_a_file_that_is_not_a_json_object_is_left_to_be_fixed_by_hand(file, text, error):
    file.parent.mkdir()
    file.write_text(text)
    with pytest.raises(ValueError, match=error):
        a.read_auth()


def test_a_saved_secret_is_never_read_back_and_the_file_is_yours_alone(file):
    a.write_auth(sent({**ENTRIES, "coder": {**ENTRIES["coder"], "privateKeyFile": "~/k.pem"}}))  # a file has its own place
    assert json.loads(file.read_text()) == ENTRIES and file.stat().st_mode & 0o777 == 0o600
    assert a.read_auth()["config"] == MASKED


def test_a_file_others_may_read_is_still_read_and_saving_makes_it_yours(file):
    file.parent.mkdir()
    file.write_text(json.dumps(ENTRIES))
    file.chmod(0o644)
    assert a.read_auth()["config"] == MASKED
    a.write_auth(sent(MASKED))
    assert file.stat().st_mode & 0o777 == 0o600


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
    ({"a b": {"type": "ssh-key"}}, "letters, digits"),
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
    assert a.auth_files() == {}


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
    ("knownHostsFile", b"# mine\ngithub.com ssh-ed25519 AAAA\n\nexample.org ssh-rsa AAAA\n", "2 hosts"),
    ("knownHostsFile", b"github.com ssh-ed25519 AAAA\n", "1 host"),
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
