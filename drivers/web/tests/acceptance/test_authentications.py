"""Acceptance tests of the web UI's part of REQUIREMENTS.md's Authentications (AUTH-07, AUTH-20,
AUTH-21, AUTH-28) and SECURITY.md's Authentications (AUTH-05, AUTH-13, SEC-47, SEC-48), through the
web UI server's HTTP API: the settings form's (GET /api/settings: each setting as the page draws it,
an authentication setting as a choice of names) and the menu General's (GET and PUT /api/auth, PUT
/api/auth/<entry>/files/<field>).

The server runs with the default settings directory, ~/.config/claude-sandbox (AUTH-02), in the
test's own home."""
import json
import os
import stat

import pytest

ENTRIES = {
    "g1": {"type": "an-account", "serviceAccount": "a@p.iam.gserviceaccount.com"},
    "g2": {"type": "an-account"},
    "coder": {"type": "an-app", "appId": "123"},
    "pat": {"type": "a-pat", "key": "nbp-5ecret-a1"},
    "setup": {"type": "a-setup-key", "key": "nbs-5ecret-b2"},
    "tok": {"type": "an-agent-token", "token": "sk-ant-5ecret-c3"},
    "oauth": {"type": "an-oauth-client", "tokenUrl": "https://t.example/token", "clientId": "cid", "clientSecret": "cs-5ecret-d4"},
    "key": {"type": "a-key", "key": "ak-5ecret-e5"},
}
SECRETS = ["nbp-5ecret-a1", "nbs-5ecret-b2", "sk-ant-5ecret-c3", "cs-5ecret-d4", "ak-5ecret-e5"]
MASKED = "(saved, not shown)"
PEM = b"-----BEGIN RSA PRIVATE KEY-----\nMIIEsecretbytes-f6\n-----END RSA PRIVATE KEY-----\n"

# A plugin of the test's own: the types of ENTRIES but the agent's token, and a setting for each way to ask for one: of one type, of either of two in a list's items, of any of three.
TYPED = {"name": "typed", "title": "Typed", "description": "Has authentications.", "scope": "project", "priority": 50,
         "authTypes": {"an-account": {"required": [], "optional": ["serviceAccount"], "secrets": []}, "an-app": {"required": ["appId", "privateKeyFile"], "optional": ["host"], "secrets": []},
                       "a-pat": {"required": ["key"], "optional": ["managementUrl"], "secrets": ["key"]}, "a-setup-key": {"required": ["key"], "optional": ["managementUrl"], "secrets": ["key"]},
                       "an-oauth-client": {"required": ["tokenUrl", "clientId", "clientSecret"], "optional": [], "secrets": ["clientSecret"]}, "a-key": {"required": ["key"], "optional": [], "secrets": ["key"]}},
         "settings": [{"key": "auth", "env": "TYPED_AUTH", "type": "auth", "auth": "an-account", "label": "Account"}, {"key": "otherAuth", "env": "TYPED_OTHER_AUTH", "type": "auth", "auth": "an-account", "label": "Other"},
                      {"key": "services", "type": "list", "label": "Services", "items": {"type": "object", "title": "name", "fields": [
                          {"key": "name", "type": "string", "label": "Name"}, {"key": "auth", "type": "auth", "auth": ["a-pat", "a-setup-key"], "label": "Credential"}]}},
                      {"key": "credential", "type": "auth", "auth": ["an-account", "an-oauth-client", "a-key"], "label": "Credential"}]}


@pytest.fixture
def ui(ui):  # noqa: F811
    """The shared one, with the plugin TYPED in its checkout."""
    folder = ui.root / "plugins/typed"
    folder.mkdir()
    (folder / "plugin.json").write_text(json.dumps(TYPED))
    return ui


def auth_file(ui):
    return ui.tmp / ".config/claude-sandbox/auth.json"


def write(ui, entries, mode=0o600):
    path = auth_file(ui)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(entries if isinstance(entries, str) else json.dumps(entries))
    path.chmod(mode)
    return path


def offered(node, owner="", found=None):
    """Every authentication setting of the settings form, wherever it is (a plugin's, an agent's, a
    list's items, a route's fields): "owner/env-or-key" → the setting as the page has it."""
    found = {} if found is None else found
    if isinstance(node, dict):
        owner = node.get("name") if isinstance(node.get("name"), str) and "settings" in node else owner
        if "authTypes" in node and "choices" in node:
            found[f"{owner}/{node.get('env') or node.get('key')}"] = node
        for v in node.values():
            offered(v, owner, found)
    elif isinstance(node, list):
        for v in node:
            offered(v, owner, found)
    return found


def settings_form(ui):
    answer = ui("/api/settings")
    assert answer.status == 200, answer.read()
    return offered(json.load(answer))


# --- the settings form (AUTH-07, AUTH-05, AUTH-28) ---------------------------------------------------

def test_AUTH_07_the_settings_form_offers_the_names_of_the_authentications_of_the_types_a_setting_takes(ui):
    write(ui, ENTRIES)
    form = settings_form(ui)
    assert form["typed/TYPED_AUTH"]["choices"] == ["g1", "g2"]
    assert form["typed/TYPED_OTHER_AUTH"]["choices"] == ["g1", "g2"]
    # The auth of a list's items: the a-pat and a-setup-key entries.
    listed = [s for k, s in form.items() if k.startswith("typed/") and "a-pat" in s["authTypes"]]
    assert listed, sorted(form)
    assert sorted(listed[0]["choices"]) == ["pat", "setup"]
    assert form["an-agent/AN_AGENT_AUTH"]["choices"] == ["tok"]
    credential = [s for k, s in form.items() if k.startswith("typed/") and "an-oauth-client" in s["authTypes"]]
    assert credential and sorted(credential[0]["choices"]) == ["g1", "g2", "key", "oauth"]


def test_AUTH_07_the_settings_form_sends_nothing_of_an_entry_but_its_name(ui):
    write(ui, ENTRIES)
    body = ui("/api/settings").read().decode()
    for value in [*SECRETS, "a@p.iam.gserviceaccount.com", "https://t.example/token"]:
        assert value not in body


@pytest.mark.parametrize("mode", [0o640, 0o604, 0o620, 0o602], ids=oct)
def test_AUTH_05_the_settings_form_offers_no_authentication_from_a_file_others_have_a_permission_on(ui, mode):
    """AUTH-05: the form offers no authentication, saying to make the file readable by the user
    alone (chmod 600), naming it."""
    path = write(ui, ENTRIES, mode)
    form = settings_form(ui)
    assert all(s["choices"] == [] for s in form.values()), {k: s["choices"] for k, s in form.items()}
    said = json.dumps(form["typed/TYPED_AUTH"])
    assert str(path) in said and "chmod 600" in said, said


@pytest.mark.parametrize("content", ["[]", '{"g1": "an-account"}', "{not json"])
def test_AUTH_28_the_settings_form_offers_no_authentication_from_a_file_not_an_object_of_entries(ui, content):
    """AUTH-28: refused, naming the file: no authentication offered."""
    path = write(ui, content)
    form = settings_form(ui)
    assert all(s["choices"] == [] for s in form.values()), {k: s["choices"] for k, s in form.items()}
    assert str(path) in json.dumps(form["typed/TYPED_AUTH"])


# --- the menu General (AUTH-05, AUTH-13, SEC-47, SEC-48, AUTH-20, AUTH-21) ----------------------------

@pytest.mark.parametrize("mode", [0o640, 0o604, 0o620, 0o602], ids=oct)
def test_AUTH_05_the_menu_General_shows_no_entry_of_a_file_others_have_a_permission_on(ui, mode):
    """AUTH-05: the menu General refuses to read the file: it shows none of its entries, and says to
    make it readable by the user alone (chmod 600), naming it."""
    path = write(ui, ENTRIES, mode)
    answer = ui("/api/auth")
    body = answer.read().decode()
    try:
        shown = json.loads(body).get("config") or {}
    except ValueError:
        shown = {}
    assert not shown, f"entries shown: {sorted(shown)}"
    for name in ENTRIES:
        assert f'"{name}"' not in body, f"{name} is shown: {body}"
    assert str(path) in body and "chmod 600" in body, body


def test_AUTH_13_a_secret_field_holding_a_value_is_sent_only_as_saved_not_shown(ui):
    write(ui, ENTRIES)
    answer = ui("/api/auth")
    body = answer.read().decode()
    config = json.loads(body)["config"]
    assert config["pat"]["key"] == MASKED and config["setup"]["key"] == MASKED and config["key"]["key"] == MASKED
    assert config["tok"]["token"] == MASKED and config["oauth"]["clientSecret"] == MASKED
    for value in SECRETS:
        assert value not in body
    assert config["oauth"]["clientId"] == "cid"  # not a secret


def test_SEC_48_saving_a_secret_as_saved_not_shown_keeps_the_value_saved_under_that_name(ui):
    path = write(ui, ENTRIES)
    config = json.load(ui("/api/auth"))["config"]
    config["pat"]["managementUrl"] = "https://nb.example"
    answer = ui("/api/auth", json.dumps(config).encode(), "PUT")
    assert answer.status == 200, answer.read()
    saved = json.loads(path.read_text())
    assert saved["pat"] == {"type": "a-pat", "key": "nbp-5ecret-a1", "managementUrl": "https://nb.example"}
    assert saved["tok"]["token"] == "sk-ant-5ecret-c3" and saved["oauth"]["clientSecret"] == "cs-5ecret-d4"


def test_SEC_48_saving_a_secret_as_saved_not_shown_under_a_name_without_one_is_refused_naming_entry_and_field(ui):
    """SEC-48: "pat" renamed "pat2": nothing is saved under pat2, so the save is refused, naming
    pat2 and key; the file is as it was."""
    path = write(ui, ENTRIES)
    before = path.read_text()
    config = json.load(ui("/api/auth"))["config"]
    config["pat2"] = config.pop("pat")
    answer = ui("/api/auth", json.dumps(config).encode(), "PUT")
    body = answer.read().decode()
    assert answer.status == 400, f"saved: {answer.status} {body}"
    assert "pat2" in body and "key" in body, body
    assert path.read_text() == before


@pytest.fixture
def open_umask():
    """The server started with a umask that would let anyone read what it makes."""
    old = os.umask(0)
    yield
    os.umask(old)


def mode_of(path):
    return stat.S_IMODE(path.stat().st_mode)


def test_SEC_47_the_web_UI_writes_the_authentication_file_readable_by_the_user_alone_each_time(open_umask, ui):
    """SEC-47: written anew, and written again, the file is mode 0600."""
    path = auth_file(ui)
    entries = {"g1": {"type": "an-account"}}
    answer = ui("/api/auth", json.dumps(entries).encode(), "PUT")
    assert answer.status == 200, answer.read()
    assert mode_of(path) == 0o600, oct(mode_of(path))
    answer = ui("/api/auth", json.dumps({**entries, "g2": {"type": "an-account"}}).encode(), "PUT")
    assert answer.status == 200, answer.read()
    assert mode_of(path) == 0o600, oct(mode_of(path))
    assert sorted(json.loads(path.read_text())) == ["g1", "g2"]


def test_AUTH_20_an_uploaded_File_fields_file_is_stored_at_its_entrys_place_readable_by_the_user_alone(open_umask, ui):
    """AUTH-20: coder's privateKeyFile, uploaded in the menu General: auth-files/coder/privateKey
    beside auth.json, mode 0600, in directories of mode 0700."""
    write(ui, ENTRIES)
    answer = ui("/api/auth/coder/files/privateKeyFile", PEM, "PUT", **{"Content-Type": "application/octet-stream"})
    assert answer.status == 200, answer.read()
    stored = auth_file(ui).parent / "auth-files/coder/privateKey"
    assert stored.read_bytes() == PEM
    assert mode_of(stored) == 0o600, oct(mode_of(stored))
    assert mode_of(stored.parent) == 0o700, oct(mode_of(stored.parent))
    assert mode_of(stored.parent.parent) == 0o700, oct(mode_of(stored.parent.parent))


def test_AUTH_21_the_menu_General_shows_whether_a_File_fields_file_is_in_place_its_kind_size_and_time_not_its_contents(ui):
    """AUTH-21: coder's privateKeyFile in place: its kind, size and when it was put there; g1's
    credentialFile not in place; nothing of the file's contents."""
    write(ui, {**ENTRIES, "coder2": {"type": "an-app", "appId": "456"}})
    put = ui("/api/auth/coder/files/privateKeyFile", PEM, "PUT", **{"Content-Type": "application/octet-stream"})
    assert put.status == 200, put.read()
    stored = auth_file(ui).parent / "auth-files/coder/privateKey"
    body = ui("/api/auth").read().decode()
    files = json.loads(body)["files"]
    there = files["coder"]["privateKeyFile"]
    assert there["size"] == len(PEM)
    assert "RSA" in there["kind"]
    assert abs(there["modified"] - stored.stat().st_mtime) < 2
    assert "privateKeyFile" not in files.get("coder2", {})
    assert "credentialFile" not in files.get("g1", {})
    assert "MIIEsecretbytes-f6" not in body and "BEGIN RSA" not in body
