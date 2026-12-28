"""Acceptance tests of the web UI's part of REQUIREMENTS.md's Authentications (AUTH-07, AUTH-20,
AUTH-21, AUTH-28, AUTH-43) and SECURITY.md's (AUTH-13, SEC-48, SEC-126, SEC-136), through the
web UI server's HTTP API: the settings form's (GET /api/settings: each setting as the page draws it,
an authentication setting as a choice of names) and the menu General's (GET and PUT /api/auth, PUT
/api/auth/<entry>/files/<field>).

The authentications and their files are the credentials service's to keep (AUTH-01, AUTH-03); what it keeps is read as that service does (acceptance/entered.py's Kept)."""
import json
import re

import pytest

from acceptance.entered import Kept
from acceptance.google_stub import OF_THE_HOST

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
         "authTypes": {"an-account": {"required": [], "optional": ["serviceAccount"], "secrets": []}, "gcp-service-account": {"required": ["serviceAccount"], "optional": ["project", "credentialFile"], "secrets": []}, "an-app": {"required": ["appId", "privateKeyFile"], "optional": ["host"], "secrets": []},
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


def write(ui, entries):
    """What the credentials service keeps, entered; of it, as it keeps it."""
    held = Kept(ui.tmp) / "auth.json"
    held.write_text(json.dumps(entries))
    return held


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


# --- the settings form (AUTH-07) ---------------------------------------------------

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


# --- the menu General (AUTH-13, SEC-48, AUTH-20, AUTH-21, AUTH-28, AUTH-43) ----------------------------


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


def upload(ui, entry, field, data):
    got = ui(f"/api/auth/{entry}/files/{field}", data, "PUT", **{"Content-Type": "application/octet-stream"})
    return got.status, got.read().decode()


def test_AUTH_20_AUTH_21_an_uploaded_file_is_kept_for_its_entry_and_field_in_place_of_the_one_before(ui):
    """AUTH-20, AUTH-03: coder's privateKeyFile, uploaded in the menu General, is what the credentials service keeps for it, and another uploaded takes its place; nothing of it lies in the user's own directory (USR-01). AUTH-21: the menu
    General is answered its kind, its size and when it was put there, none for an entry without, and nothing of what it holds."""
    write(ui, {**ENTRIES, "coder2": {"type": "an-app", "appId": "456"}})
    held = Kept(ui.tmp) / "auth-files/coder/privateKey"
    for data in (b"-----BEGIN EC PRIVATE KEY-----\nx\n-----END EC PRIVATE KEY-----\n", PEM):
        status, said = upload(ui, "coder", "privateKeyFile", data)
        assert status == 200, said
        assert held.read_bytes() == data, "AUTH-20: the credentials service does not keep what was uploaded"
    assert not (ui.tmp / ".config/claude-sandbox/auth-files").exists(), "USR-01: the file lies in the user's own directory"
    body = ui("/api/auth").read().decode()
    files = json.loads(body)["files"]
    there = files["coder"]["privateKeyFile"]
    assert there["size"] == len(PEM) and "RSA" in there["kind"] and there["modified"] > 1_700_000_000, there
    assert "privateKeyFile" not in files.get("coder2", {}) and "credentialFile" not in files.get("g1", {})
    assert "MIIEsecretbytes-f6" not in body and "BEGIN RSA" not in body
    assert ui("/api/auth/coder/files/privateKeyFile", method="DELETE").status == 200 and not held.exists()


@pytest.mark.parametrize("entries", [["g1"], {"g1": "an-account"}, {"g1": None}], ids=["a-list", "a-text-as-an-entry", "null-as-an-entry"])
def test_AUTH_28_what_is_no_object_of_entries_is_refused_and_the_authentications_stay(ui, entries):
    """AUTH-28: saved in the menu General (its JSON view): refused with an error that says so, and what was kept stays."""
    held = write(ui, ENTRIES)
    before = held.read_text()
    answer = ui("/api/auth", json.dumps(entries).encode(), "PUT")
    said = answer.read().decode()
    assert answer.status == 400 and json.loads(said)["error"].strip(), f"AUTH-28: {answer.status} {said}"
    assert held.read_text() == before


@pytest.mark.parametrize("what", OF_THE_HOST)
def test_AUTH_43_a_google_credential_that_rests_on_the_host_is_refused_at_upload_naming_it(ui, what):
    """AUTH-43: a credentialFile that takes its token from something of the host, or is no Google credential: the server answers the upload with an error that names what it rests on and says that the sandbox's own identity needs no file; the one
    that was there stays."""
    write(ui, {"cloud": {"type": "gcp-service-account", "serviceAccount": "a@p.iam.gserviceaccount.com"}})
    good = json.dumps({"type": "authorized_user", "client_id": "c", "client_secret": "s", "refresh_token": "r"}).encode()
    status, said = upload(ui, "cloud", "credentialFile", good)
    assert status == 200, f"the check itself: a login file is refused: {said}"
    credential, named = OF_THE_HOST[what]
    status, said = upload(ui, "cloud", "credentialFile", json.dumps(credential).encode())
    assert status == 400, f"AUTH-43: {what} is taken: {status} {said}"
    error = json.loads(said)["error"]
    assert named in error, f"AUTH-43: the refusal does not name {named}: {error}"
    assert re.search(r"own identity", error) and re.search(r"no (credential )?file|without a file", error), f"AUTH-43: the refusal does not say that the sandbox's own identity needs no file: {error}"
    assert (Kept(ui.tmp) / "auth-files/cloud/credential").read_bytes() == good, "AUTH-43: the file that was there is another after a refusal"


# --- what no answer of the server holds (SEC-126, SEC-136) ----------------------------------------------

def test_SEC_126_SEC_136_no_page_of_the_server_answers_a_secret_or_exports_anything(ui):
    """SEC-126, SEC-136: with every authentication and a file kept, each address of the server's that is read without naming anything, and those of the project, its group and the role there are, holds no secret's value and nothing of the file; and
    none of the server's addresses, whatever it does, is one of an export or an import."""
    write(ui, ENTRIES)
    assert upload(ui, "coder", "privateKeyFile", PEM)[0] == 200
    paths = json.load(ui("/api/openapi.json"))["paths"]
    assert "/api/auth" in paths, f"the check itself: {sorted(paths)}"
    assert not [p for p in paths if re.search(r"export|import|backup|dump", p)], f"SEC-136: {sorted(paths)}"
    asked = 0
    for path, does in paths.items():
        path = path.replace("/groups/{", "/groups/work{").replace("/projects/{", "/projects/proj{").replace("/roles/{", "/roles/coder{").replace("/agents/{", "/agents/an-agent{")
        path = re.sub(r"(?<=[a-z])\{\w+\}", "", path)
        if "get" not in does or "{" in path or "events" in path or path.endswith("/stream"):
            continue
        got = ui(path)
        if "json" not in got.headers.get("Content-Type", ""):
            continue
        body, asked = got.read().decode(), asked + 1
        for value in [*SECRETS, "MIIEsecretbytes-f6"]:
            assert value not in body, f"SEC-126: {path} answers {value}"
    assert asked >= 5, f"the check itself: {asked} addresses asked"
