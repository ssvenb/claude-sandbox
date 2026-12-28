"""src/interfaces/driver/host/importing.py: what an import holds checked, all of it, and then put in the place of what is there (CFG-30, CFG-32). A directory stands in for the two services
(support/entered.py), whose saves are the ones of the web UI."""
import base64
import io
import json

import pytest

from interfaces.driver.host import importing, settings
from interfaces.driver.host.settings_job import MASKED
from support import entered
from support.records import _Asking

pytestmark = pytest.mark.usefixtures("settings_here")
b64 = lambda data: base64.b64encode(data).decode()  # noqa: E731
KEY = b"-----BEGIN PRIVATE KEY-----"
PROFILE = {"name": "main", "auth": "k"}


@pytest.fixture
def at(tmp_path, shipped):
    """What is entered: `.env`; `.now()` all of it, in an export's form."""
    class At:
        env = {"HOME": str(tmp_path / "home"), "ENTERED_HERE": str(tmp_path / "entered")}

        def now(self):
            held, its = entered.held(self.env), entered.authentications(self.env)
            named = lambda sort: {n.partition(":")[2]: v for n, v in held.items() if n.startswith(f"{sort}:")}  # noqa: E731
            return {"settings": held.get("system"), "roles": held.get("roles"), "groups": named("group"), "projects": named("project"), "authentications": its["entries"], "files": {n: sorted(f) for n, f in its["files"].items()}}

        def put(self, what):
            return importing.imported(self.env, json.loads(json.dumps(what)))
    return At()


ALL = {"settings": {"groups": ["work", "home"], "defaultRole": "lead", "agents": {"two": {"profiles": [PROFILE]}}}, "roles": {"lead": {"label": "Lead", "groupSettings": {"home": {"plugins": {"starts": {"roles": ["coder"]}}}}}, "coder": {}},
       "groups": {"home": {"agent": "two", "agentProfile": "main"}}, "projects": {"müller": {"group": "home"}, "a b": {"group": "work"}},
       "authentications": {"k": {"type": "api-key", "key": "s3cret"}, "app": {"type": "app", "appId": "7"}}, "authentication-files": {"app": {"privateKeyFile": b64(KEY)}}}
LINES = ["settings", "roles", "group home", "project müller", "project a b", "authentication k", "authentication app", "file app/privateKeyFile"]


def test_CFG_30_all_of_it_is_put_on_a_machine_without_settings_and_each_thing_said(at):
    """The settings name a role, which names a project group; the group names the profile and that an authentication: no save finds something missing."""
    assert at.put(ALL) == {"ok": LINES}
    assert at.now() == {**{k: v for k, v in ALL.items() if k != "authentication-files"}, "files": {"app": ["privateKeyFile"]}}
    assert at.put(ALL) == {"ok": LINES}, "again, over what is there"


def test_CFG_30_what_it_does_not_name_stays_and_a_secret_that_is_masked_is_the_one_there(at):
    at.put(ALL)
    new = {"projects": {"new": {"group": "home"}}, "authentications": {"k": {"type": "api-key", "key": MASKED}, "l": {"type": "api-key", "key": "another"}}}
    assert at.put(new) == {"ok": ["project new", "authentication k", "authentication l"]}
    now = at.now()
    assert now["authentications"] == {**ALL["authentications"], "l": {"type": "api-key", "key": "another"}} and set(now["projects"]) == {"müller", "a b", "new"}
    assert {k: now[k] for k in ("settings", "roles", "groups")} == {k: ALL[k] for k in ("settings", "roles", "groups")} and now["files"] == {"app": ["privateKeyFile"]}


def test_CFG_30_a_group_and_a_profile_go_with_the_import_that_moves_what_names_them(at):
    at.put(ALL)
    moved = {"settings": {"groups": ["work", "third"], "agents": {"two": {"profiles": [{**PROFILE, "name": "other"}]}}}, "roles": {"coder": {}}, "groups": {"third": {"agent": "two", "agentProfile": "other"}},
             "projects": {"müller": {"group": "third"}}}
    assert at.put(moved) == {"ok": ["settings", "roles", "group third", "project müller"]}
    now = at.now()
    assert now["settings"] == moved["settings"] and now["roles"] == {"coder": {}} and now["projects"] == {"müller": {"group": "third"}, "a b": {"group": "work"}}
    assert now["groups"] == {"third": moved["groups"]["third"]}, "what the group held is still there, and in the next export"


WRONG = {
    "a part that no export has": ({"logins": {}}, ["logins: "]), "a part that is a list": ({"authentications": []}, ["authentications: not a JSON object"]), "a project that is none": ({"projects": {"q": 1}}, ["projects: q: "]),
    "a project of no group": ({"projects": {"q": {"group": "nobodys"}}}, ["project q: ", "'nobodys'"]), "a name that leads elsewhere": ({"projects": {"../../roles": {"group": "work"}}}, ["project ../../roles: "]),
    "a group there is not": ({"groups": {"third": {}}}, ["group third: "]), "a group that is still used goes": ({"settings": {"groups": ["work"]}}, ["settings: ", "project müller"]),
    "a role that is none": ({"roles": {"lead": {"demo": "yes"}}}, ["role lead: ", ".demo"]), "a role's name that is none": ({"roles": {".x": {}}}, ["role .x: "]), "roles that are too much": ({"roles": {"big": {"briefing": "x" * settings.MOST}}}, ["roles: ", "640 KiB"]),
    "a type there is not": ({"authentications": {"odd": {"type": "nobodys", "key": "of-a-secret"}}}, ["authentication odd: "]), "a secret that is not saved": ({"authentications": {"lost": {"type": "api-key", "key": MASKED}}}, ["authentication lost: no key saved"]),
    "a file of no authentication": ({"authentication-files": {"nobodys": {"privateKeyFile": b64(KEY)}}}, ["file nobodys/privateKeyFile: "]), "a file that is no base64": ({"authentication-files": {"app": {"privateKeyFile": "-----BEGIN"}}}, ["file app/privateKeyFile: ", "base64"]),
    "a file that is no text": ({"authentication-files": {"app": {"privateKeyFile": 5}}}, ["file app/privateKeyFile: "]),
    "several": ({"projects": {"q": {"group": "nobodys"}, "good": {"group": "work"}}, "authentications": {"lost": {"type": "api-key", "key": MASKED}}, "settings": {"groups": "x"}}, ["project q: ", "authentication lost: ", "settings: "])}


@pytest.mark.parametrize("which", WRONG)
def test_CFG_32_one_thing_that_no_save_would_take_changes_nothing_and_is_named(at, which):
    at.put(ALL)
    before, (what, named) = at.now(), WRONG[which]
    _Asking.asked.clear()
    said = at.put({"roles": ALL["roles"], **what})
    assert set(said) == {"refused"} and not [n for n in named if n not in said["refused"]] and "of-a-secret" not in said["refused"], str(said)[:800]
    assert at.now() == before and not [a for a in _Asking.asked if "read" not in a], "something was saved"


def test_a_save_that_fails_says_what_was_put_there_before_it(at, monkeypatch):
    def fails(what, value, env=None):
        raise settings.Die("the stack's executor does not answer")
    monkeypatch.setattr(importing.settings, "save_file", lambda *a: None)
    save, n = settings.save, []
    monkeypatch.setattr(importing.settings, "save", lambda *a: (fails if n else save)(*a) or n.append(1))
    said = at.put(ALL)
    assert set(said) == {"error"} and "the stack's executor does not answer" in said["error"] and "put there before it: authentication k, authentication app, file app/privateKeyFile" in said["error"]


def test_the_first_save_that_is_refused_is_a_refusal_since_nothing_was_changed(at, monkeypatch):
    def refuses(*a):
        raise settings.TooLarge("this is more than a file of the settings may hold: 640 KiB")
    monkeypatch.setattr(importing.settings, "save", refuses)
    assert "640 KiB" in at.put(ALL)["refused"]


def test_the_program_reads_one_object_and_prints_one(monkeypatch, capsys):
    monkeypatch.setattr(importing.environment, "load", lambda: None)
    monkeypatch.setattr(importing, "imported", lambda env, what: {"ok": [what["a"]]})
    monkeypatch.setattr(importing.sys, "stdin", io.StringIO('{"a": "é"}'))
    assert importing.main() == 0 and json.loads(capsys.readouterr().out) == {"ok": ["é"]}
    monkeypatch.setattr(importing.environment, "load", lambda: (_ for _ in ()).throw(importing.environment.Refused("it is missing")))
    assert importing.main() == 0 and json.loads(capsys.readouterr().out) == {"error": "it is missing"}


def test_CFG_32_a_files_name_that_no_storage_takes_is_refused_before_anything_is_put(at):
    """Regression (review of #568): it passed the check, and the import stopped halfway."""
    at.put(ALL)
    before = at.now()
    for name in ("a..b", "x" * 201):
        said = at.put({"projects": {"new": {"group": "home"}}, "authentications": {name: {"type": "api-key", "key": "s"}}, "authentication-files": {name: {"privateKeyFile": b64(KEY)}}})
        assert f"file {name}/privateKeyFile: " in said["refused"] and at.now() == before


def test_CFG_31_an_export_after_an_entry_with_a_file_was_removed_or_renamed_is_imported(at):
    """Regression (review of #568): the file stayed, and an import of that export was refused as one of no authentication."""
    at.put(ALL)
    settings.save("auth", {"k": ALL["authentications"]["k"], "renamed": ALL["authentications"]["app"]}, at.env)
    assert at.now()["files"] == {"renamed": ["privateKeyFile"]}, "it follows the entry"
    settings.save("auth", {"k": ALL["authentications"]["k"]}, at.env)
    now = at.now()
    assert now["files"] == {}
    now.pop("files")
    assert "ok" in at.put(now)
