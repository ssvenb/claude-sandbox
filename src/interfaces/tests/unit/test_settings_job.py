"""src/interfaces/driver/host/settings_job.py, settings.py: the settings read and saved for a driver (USR-19), and what a driver hears of it. The worker behind
the sandbox service, on the shipped manifests: src/services/tests/acceptance/test_settings.py."""
import base64
import json
import os
import subprocess

import pytest

from common.host import Die
from interfaces.agent.host import agents as agent_interface
from interfaces.driver.host import settings, settings_job, views
from interfaces.plugin.host import plugins as plugin_interface
from interfaces.service.host.client import Error


@pytest.fixture
def held(tmp_path):
    """A settings directory with two groups, a project, a role and an authentication: `.env`, `.dir`, `.ask(**what)` the job's answer."""
    class Held:
        dir, env = tmp_path, {"HOME": str(tmp_path / "home"), "SANDBOX_SETTINGS_DIR": str(tmp_path)}

        def put(self, name, value, mode=0o644):
            path = self.dir / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(value if isinstance(value, str) else json.dumps(value))
            path.chmod(mode)
            return path

        def ask(self, **what):
            return settings_job.answer(self.env, what)

        def error(self, **what):
            said = self.ask(**what)
            assert set(said) == {"error"}, said
            return said["error"]["kind"], said["error"]["message"]
    it = Held()
    it.put("settings.json", {"groups": ["work", "home"]})
    it.put("groups/home.json", {"agent": "copilot"})
    it.put("projects/app.json", {"group": "work"})
    it.put("roles.json", {"coder": {"label": "Coder"}})
    it.put("auth.json", {"k": {"type": "api-key", "key": "s3cret"}}, 0o600)
    return it


def test_the_projects_come_with_their_groups_and_the_groups_with_their_agents(held):
    held.put("projects/broken.json", "{")
    held.put("projects/.app.json.x1", "")  # a save in progress
    held.put("projects/notes.txt", "")
    assert held.ask(read="projects") == {"ok": {"app": "work", "broken": ""}}
    assert list(held.ask(read="groups")["ok"].items()) == [("work", "claude"), ("home", "copilot")]


@pytest.mark.parametrize("text, said", [("{not json", "is not valid JSON"), ("[]", "must hold a JSON object")])
def test_a_file_that_is_no_json_object_is_left_to_be_fixed_by_hand(held, text, said):
    path = held.put("groups/work.json", text)
    kind, message = held.error(read="group:work")
    assert kind == "bad_request" and message.startswith(f"{path} {said}") and message.endswith("fix it by hand first")


def test_SEC_126_with_a_manifest_that_cannot_be_read_every_field_is_masked_but_the_type(held, tmp_path, monkeypatch):
    """Which fields are secret nobody can say then; the settings forms go on offering the names there are."""
    (tmp_path / "agents/broken").mkdir(parents=True)
    (tmp_path / "agents/broken/agent.json").write_text("{")
    monkeypatch.setattr(agent_interface, "ROOT", tmp_path / "agents")
    held.put("auth.json", {"app": {"type": "github-app", "appId": "7"}}, 0o600)
    shown = held.ask(read="auth")["ok"]["config"]
    assert shown == {"app": {"type": "github-app", "appId": settings_job.MASKED}}
    monkeypatch.undo()
    assert held.ask(save="auth", value=shown) == {"ok": True}  # once it can be read again: what was not shown is kept, secret or not
    assert json.loads((held.dir / "auth.json").read_text()) == {"app": {"type": "github-app", "appId": "7"}}


@pytest.mark.parametrize("entry, clear", [
    ({"type": "vault-token", "secretId": "s3cret", "host": "h", "key": ""}, {"type", "key"}),  # whose plugin is gone: nobody declares the type
    ({"type": "api-key", "apiKey": "s3cret"}, {"type"}),  # misnamed by hand: its type has no such field
    ({"type": "github-app", "appId": "7", "token": "s3cret"}, {"type", "appId"}),
    ({"type": ["api-key"], "key": "s3cret"}, {"type"}),
], ids=["a type nobody declares", "a field its type has not", "a field of another type", "no type"])
def test_SEC_126_a_field_is_shown_only_where_the_entrys_own_type_declares_it_as_no_secret(held, entry, clear):
    held.put("auth.json", {"e": entry}, 0o600)
    assert held.ask(read="auth")["ok"]["config"] == {"e": {k: v if k in clear else settings_job.MASKED for k, v in entry.items()}}


@pytest.mark.parametrize("field, data, kind", [
    ("privateKeyFile", b"-----BEGIN OPENSSH PRIVATE KEY-----", "OpenSSH private key"),
    ("privateKeyFile", b"-----BEGIN RSA PRIVATE KEY-----", "RSA private key"),
    ("privateKeyFile", b"-----BEGIN EC PRIVATE KEY-----", "EC private key"),
    ("privateKeyFile", b"-----BEGIN  -----", ""),
    ("privateKeyFile", b"ssh-rsa AAAA", "Not a PEM key"),
    ("credentialFile", b'{"type": "service_account"}', "Service-account key"),
    ("credentialFile", b'{"type": "authorized_user"}', "User credentials"),
    ("credentialFile", b'{"type": "external_account"}', "Workload identity config"),
    ("credentialFile", b'{"type": "other"}', "JSON credentials"),
    ("credentialFile", b"[]", "Not JSON"),
    ("credentialFile", b"{", "Not JSON"),
])
def test_AUTH_21_a_file_is_described_by_its_kind_without_a_byte_of_it(tmp_path, field, data, kind):
    path = tmp_path / "f"
    path.write_bytes(data)
    os.utime(path, (0, 7))
    assert settings_job.described(path, field) == {"kind": kind, "size": len(data), "modified": 7}


def test_AUTH_21_only_files_in_place_under_a_proper_name_are_listed(held):
    held.put("auth-files/bad name/privateKey", "x")
    (held.dir / "auth-files/empty").mkdir()
    assert held.ask(read="auth")["ok"]["files"] == {}


def test_an_authentications_file_is_put_and_removed(held):
    data = base64.b64encode(b"-----BEGIN RSA PRIVATE KEY-----").decode()
    assert held.ask(file=["app", "privateKeyFile"], data=data) == {"ok": True}
    assert set(held.ask(read="auth")["ok"]["files"]) == {"app"}
    assert held.ask(remove="file:app/privateKeyFile") == {"ok": True}
    assert held.error(remove="file:app/privateKeyFile")[0] == "not_found" and not (held.dir / "auth-files/app/privateKey").exists()
    for what in ("file:../app/privateKeyFile", "file:app", "file:app/appId", "auth", "roles", "system", "projects", "role:gone"):
        assert held.error(remove=what)[0] in ("bad_request", "not_found"), what
    assert (held.dir / "auth.json").exists() and (held.dir / "roles.json").exists()


def test_a_role_alone_is_saved_and_removed_and_the_others_stay(held):
    """WEB-279, WEB-185: one that names a role that has gone is refused as it is saved again, unchanged too; and stays while another is."""
    lead = {"groupSettings": {"work": {"plugins": {"orchestrator": {"roles": ["coder"]}}}}}
    assert held.ask(save="role:lead", value=lead) == {"ok": True}
    assert held.ask(remove="role:coder") == {"ok": True} and json.loads((held.dir / "roles.json").read_text()) == {"lead": lead}
    kind, message = held.error(save="role:lead", value=lead)
    assert kind == "bad_request" and "no role 'coder'" in message
    assert held.ask(save="role:other", value={}) == held.ask(save="roles", value={"other": {}, "lead": lead}) == {"ok": True}
    assert list(json.loads((held.dir / "roles.json").read_text())) == ["other", "lead"]
    assert held.error(save="role:.x", value={})[0] == held.error(read="role:lead")[0] == "bad_request"


def test_roles_saved_together_may_name_each_other(held):
    lead = {"groupSettings": {"work": {"plugins": {"orchestrator": {"roles": ["new"]}}}}}
    assert held.ask(save="roles", value={"lead": lead, "new": {}}) == {"ok": True}


def test_a_group_that_nothing_is_in_goes_whatever_else_names_none_there_is(held):
    held.put("projects/stray.json", {"group": "gone"})
    assert held.ask(save="system", value={"groups": ["work"]}) == {"ok": True}  # home
    kind, message = held.error(save="system", value={"groups": []})
    assert kind == "conflict" and "still used by project app:" in message
    assert held.error(save="group:home", value={}) == ("not_found", "no project group 'home'")


def test_a_project_of_an_odd_name_that_is_there_is_saved_and_no_new_one_is_made(held):
    held.put("projects/my app.json", {"group": "work"})
    assert held.ask(save="project:my app", value={"group": "home"}) == {"ok": True}
    assert held.error(save="project:my other", value={"group": "home"}) == ("bad_request", settings_job.NAMED.format("project"))


def test_a_file_keeps_its_mode_and_a_new_one_is_readable_by_all_but_the_authentications(held):
    (held.dir / "projects/app.json").chmod(0o640)
    held.ask(save="project:app", value={"group": "home"})
    held.ask(save="project:new", value={"group": "home"})
    (held.dir / "auth.json").unlink()
    held.ask(save="auth", value={"k": {"type": "api-key", "key": "x"}})
    assert [oct((held.dir / n).stat().st_mode & 0o777) for n in ("projects/app.json", "projects/new.json", "auth.json")] == ["0o640", "0o644", "0o600"]
    assert (held.dir / "projects/new.json").read_text() == '{\n  "group": "home"\n}\n'


def test_a_write_that_fails_leaves_the_file_and_nothing_else(held, monkeypatch):
    def fails(*_):
        raise OSError(28, "No space left on device")
    before = sorted(held.dir.rglob("*"))
    monkeypatch.setattr(settings_job.os, "replace", fails)
    path = held.dir / "projects/app.json"
    assert held.error(save="project:app", value={"group": "home"}) == ("failed", f"{path} cannot be written: No space left on device")
    assert sorted(held.dir.rglob("*")) == before and json.loads(path.read_text()) == {"group": "work"}


def test_USR_19_the_most_a_file_may_hold_is_what_the_file_would_be(held):
    """640 KiB: of an authentication's file its own bytes, not their base64; of JSON the file as it is written."""
    whole = {"file": ["app", "privateKeyFile"]}
    assert held.ask(**whole, data=base64.b64encode(b"x" * settings.MOST).decode()) == {"ok": True}
    assert held.error(**whole, data=base64.b64encode(b"x" * (settings.MOST + 1)).decode())[0] == "too_large"
    bare = len(settings.written({"group": "work", "repo": ""}))
    assert held.ask(save="project:app", value={"group": "work", "repo": "r" * (settings.MOST - bare)}) == {"ok": True}
    assert (held.dir / "projects/app.json").stat().st_size == settings.MOST
    assert held.error(save="project:app", value={"group": "work", "repo": "r" * (settings.MOST - bare + 1)})[0] == "too_large"


def test_what_goes_wrong_unforeseen_is_answered_without_its_words(held, monkeypatch):
    monkeypatch.setattr(settings_job, "read", lambda *_: {}["s3cret"])
    assert held.error(read="system") == ("failed", "the settings could not be worked on (KeyError)")


def test_the_worker_answers_each_line_by_its_id(held):
    lines = [{"id": "1", "read": "project:app"}, {"id": "2", "read": "nonsense"}, {"id": "3", "read": "roles"}]
    done = subprocess.run([*views.JOB, "settings"], input="".join(json.dumps(line) + "\n" for line in lines), env={**os.environ, **held.env},
                          capture_output=True, text=True, timeout=60)
    said = [json.loads(line) for line in done.stdout.splitlines()]
    assert (done.returncode, done.stderr, said[0]) == (0, "", {"ready": True})
    assert said[1] == {"id": "1", "ok": {"group": "work"}} and said[2]["error"]["kind"] == "bad_request" and said[3] == {"id": "3", "ok": {"coder": {"label": "Coder"}}}


# --- what a driver hears (settings.py) ----------------------------------------------------------------------------

def test_a_driver_reads_and_saves_by_what_it_names(held, settings_here):
    assert settings.read("project:app", held.env) == {"group": "work"} and settings.read("project:none", held.env) is None
    assert settings.projects(held.env) == {"app": "work"} and list(settings.groups(held.env)) == ["work", "home"]
    settings.save("project:new", {"group": "home"}, held.env)
    settings.remove("project:app", held.env)
    assert settings.projects(held.env) == {"new": "home"}
    settings.save_file("app", "privateKeyFile", b"\x00key", held.env)
    assert (held.dir / "auth-files/app/privateKey").read_bytes() == b"\x00key"
    with pytest.raises(settings.NotFound):
        settings.remove("project:app", held.env)
    with pytest.raises(settings.Conflict):
        settings.save("system", {"groups": ["work"]}, held.env)


def test_USR_19_what_is_too_large_is_not_even_asked(held, settings_here):
    """It may not fit a request (SVC-22), and a driver is to hear why."""
    for ask in (lambda: settings.save("roles", {"r": {"briefing": "b" * settings.MOST}}, held.env), lambda: settings.save_file("app", "privateKeyFile", b"x" * (2 << 20), held.env)):
        with pytest.raises(settings.TooLarge, match="640 KiB"):
            ask()
    assert settings_here.asked == []


@pytest.mark.parametrize("kind", ["failed", "timeout", "refused"])
def test_where_nobody_answers_a_driver_hears_a_refusal_that_is_no_fault_of_what_it_asked(monkeypatch, kind):
    class Away:
        def __init__(self, env):
            pass

        def read(self, what):
            raise Error(kind, "the user's job executor is not connected")
    monkeypatch.setattr(settings, "Settings", Away)
    with pytest.raises(Die, match="is not connected"):
        settings.read("roles")


def test_a_type_that_a_plugin_declares_has_its_secret_kept_and_its_file_taken(held, tmp_path, monkeypatch):
    (tmp_path / "plugins/vault").mkdir(parents=True)
    (tmp_path / "plugins/vault/plugin.json").write_text(json.dumps({"authTypes": {
        "vault-token": {"required": ["token", "roleFile"], "optional": ["addr"], "secrets": ["token"]}}}))
    monkeypatch.setattr(plugin_interface, "ROOT", tmp_path / "plugins")
    monkeypatch.setattr(agent_interface, "ROOT", tmp_path / "none")
    entry = {"type": "vault-token", "token": "t0", "addr": "a"}
    assert held.ask(save="auth", value={"v": {**entry, "roleFile": "/etc/role"}}) == {"ok": True}
    assert held.ask(save="auth", value={"v": {**entry, "token": settings_job.MASKED, "addr": "b"}}) == {"ok": True}
    assert json.loads((held.dir / "auth.json").read_text()) == {"v": {**entry, "addr": "b"}}
    assert held.ask(file=["v", "roleFile"], data="eA==") == {"ok": True} and (held.dir / "auth-files/v/role").read_bytes() == b"x"
