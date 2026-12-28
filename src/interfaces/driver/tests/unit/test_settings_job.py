"""src/interfaces/driver/host/settings_job.py, settings.py: what the user has entered read and saved for a driver (USR-19), and what a driver hears of it. What the services that
keep it hand the job and keep of its answer, a directory stands in for (support/entered.py)."""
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
from support import entered


@pytest.fixture
def held(tmp_path, shipped):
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
            return entered.asked(self.env, what)

        def error(self, **what):
            said = self.ask(**what)
            assert set(said) == {"error"}, said
            return said["error"]["kind"], said["error"]["message"]
    it = Held()
    it.put("settings.json", {"groups": ["work", "home"]})
    it.put("groups/home.json", {"agent": "two"})
    it.put("projects/app.json", {"group": "work"})
    it.put("roles.json", {"coder": {"label": "Coder"}})
    it.put("auth.json", {"k": {"type": "api-key", "key": "s3cret"}}, 0o600)
    return it


def test_the_projects_come_with_their_groups_and_the_groups_with_their_agents(held):
    held.put("projects/none.json", {})
    assert held.ask(read="projects") == {"ok": {"app": "work", "none": ""}}
    assert list(held.ask(read="groups")["ok"].items()) == [("work", "one"), ("home", "two")]


def test_SEC_126_with_a_manifest_that_cannot_be_read_every_field_is_masked_but_the_type(held, tmp_path, monkeypatch):
    """Which fields are secret nobody can say then; the settings forms go on offering the names there are."""
    (tmp_path / "agents/broken").mkdir(parents=True)
    (tmp_path / "agents/broken/agent.json").write_text("{")
    held.put("auth.json", {"app": {"type": "app", "appId": "7"}}, 0o600)
    with monkeypatch.context() as broken:
        broken.setattr(agent_interface, "ROOT", tmp_path / "agents")
        shown = held.ask(read="auth")["ok"]["config"]
    assert shown == {"app": {"type": "app", "appId": settings_job.MASKED}}
    assert held.ask(save="auth", value=shown) == {"ok": True}  # once it can be read again: what was not shown is kept, secret or not
    assert json.loads((held.dir / "auth.json").read_text()) == {"app": {"type": "app", "appId": "7"}}


@pytest.mark.parametrize("entry, clear", [
    ({"type": "vault-token", "secretId": "s3cret", "host": "h", "key": ""}, {"type", "key"}),  # whose plugin is gone: nobody declares the type
    ({"type": "api-key", "apiKey": "s3cret"}, {"type"}),  # misnamed by hand: its type has no such field
    ({"type": "app", "appId": "7", "token": "s3cret"}, {"type", "appId"}),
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
def test_AUTH_21_a_file_is_described_by_its_kind_without_a_byte_of_it(field, data, kind):
    assert settings_job.described(data, field) == kind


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
    """One that names a role that has gone is refused as it is saved again, unchanged too; and stays while another is."""
    lead = {"groupSettings": {"work": {"plugins": {"starts": {"roles": ["coder"]}}}}}
    assert held.ask(save="role:lead", value=lead) == {"ok": True}
    assert held.ask(remove="role:coder") == {"ok": True} and json.loads((held.dir / "roles.json").read_text()) == {"lead": lead}
    kind, message = held.error(save="role:lead", value=lead)
    assert kind == "bad_request" and "no role 'coder'" in message
    assert held.ask(save="role:other", value={}) == held.ask(save="roles", value={"other": {}, "lead": lead}) == {"ok": True}
    assert list(json.loads((held.dir / "roles.json").read_text())) == ["other", "lead"]
    assert held.error(save="role:.x", value={})[0] == held.error(read="role:lead")[0] == "bad_request"


def test_roles_saved_together_may_name_each_other(held):
    lead = {"groupSettings": {"work": {"plugins": {"starts": {"roles": ["new"]}}}}}
    assert held.ask(save="roles", value={"lead": lead, "new": {}}) == {"ok": True}


def test_a_group_that_nothing_is_in_goes_whatever_else_names_none_there_is(held):
    held.put("projects/stray.json", {"group": "gone"})
    assert held.ask(save="system", value={"groups": ["work"]}) == {"ok": True}  # home
    kind, message = held.error(save="system", value={"groups": []})
    assert kind == "conflict" and "still used by project app:" in message
    assert held.error(save="group:home", value={}) == ("not_found", "no project group 'home'")


@pytest.mark.parametrize("name", ["müller", "my app", "a..b", "-x", "é" * 60])
def test_CFG_21_a_projects_name_may_be_any_that_is_one_files(held, name):
    assert held.ask(save=f"project:{name}", value={"group": "home"}) == {"ok": True} and held.ask(read="projects")["ok"][name] == "home"


@pytest.mark.parametrize("name", ["", ".x", "a/b", "../auth", "a\0b", "a\nb", "é" * 61])
def test_CFG_21_a_name_that_is_none_is_refused(held, name):
    for what in ({"save": f"project:{name}", "value": {"group": "home"}}, {"read": f"project:{name}"}, {"remove": f"project:{name}"}):
        kind, message = held.error(**what)
        assert kind == "bad_request" and "a project's name" in message


@pytest.mark.parametrize("asked", [{"read": "auth", "of": "settings"}, {"save": "system", "value": {}, "of": "authentications"}, {"file": ["app", "privateKeyFile"], "data": "eA==", "of": "settings"}, {"read": "system"}])
def test_a_service_is_answered_about_what_it_keeps_alone(held, asked):
    assert settings_job.answer(held.env, {"held": {}, **asked})["error"]["kind"] == "bad_request"


URL = {"type": "external_account", "credential_source": {"url": "https://idp.example/t", "headers": {"M": "1"}, "format": {"type": "text"}}}


@pytest.mark.parametrize("credential, said", [
    ({"type": "service_account"}, ""), ({"type": "authorized_user"}, ""), (URL, ""),
    ({"type": "external_account"}, "names nothing"), ({"type": "external_account", "credential_source": {"environment_id": "aws1", "url": "http://169.254.169.254"}}, "from environment_id, url,"),
    ({"type": "external_account", "credential_source": {"executable": {"command": "/opt/print --secret hunter2"}}}, "the program /opt/print"),
    ({"type": "external_account", "credential_source": {"executable": None, "file": "/t"}}, "the file /t"),
    ({"type": "external_account", "credential_source": {"url": "http://user:hunter2@127.1:81/t?key=hunter2"}}, "http://127.1:81/t, an address of this machine's loopback"),
])
def test_AUTH_43_what_a_google_credential_rests_on(credential, said):
    found = settings_job.rests_on(json.dumps(credential).encode())
    assert said in found and bool(said) is bool(found) and "hunter2" not in found


def test_AUTH_43_a_file_of_the_same_field_of_another_type_is_no_google_credential(held, tmp_path):
    """The types of the test's manifests are not Google's: only a `gcp-service-account`, or an entry that is not there yet, is held to it."""
    held.put("auth.json", {"c": {"type": "cloud"}}, 0o600)
    assert held.ask(file=["c", "credentialFile"], data="eA==") == {"ok": True}
    assert "own identity" in held.error(file=["new", "credentialFile"], data="eA==")[1]


def test_USR_19_the_most_a_file_may_hold_is_what_the_file_would_be(held):
    """640 KiB: of an authentication's file its own bytes, not their base64; of JSON its text."""
    whole = {"file": ["app", "privateKeyFile"]}
    assert held.ask(**whole, data=base64.b64encode(b"x" * settings.MOST).decode()) == {"ok": True}
    assert held.error(**whole, data=base64.b64encode(b"x" * (settings.MOST + 1)).decode())[0] == "too_large"
    bare = len(settings.written({"group": "work", "repo": ""}))
    assert held.ask(save="project:app", value={"group": "work", "repo": "r" * (settings.MOST - bare)}) == {"ok": True}
    assert held.error(save="project:app", value={"group": "work", "repo": "r" * (settings.MOST - bare + 1)})[0] == "too_large"


def test_what_goes_wrong_unforeseen_is_answered_without_its_words(held, monkeypatch):
    monkeypatch.setattr(settings_job, "read", lambda *_: {}["s3cret"])
    assert held.error(read="system") == ("failed", "the settings could not be worked on (KeyError)")


def test_the_worker_answers_each_line_by_its_id(held):
    its = {"of": "settings", "held": {"project:app": {"group": "work"}, "roles": {"coder": {"label": "Coder"}}}}
    lines = [{"id": "1", "read": "project:app", **its}, {"id": "2", "read": "nonsense", **its}, {"id": "3", "read": "roles", **its}]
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
    settings.remove_file("app", "privateKeyFile", held.env)
    settings.save("auth", {"n": {"type": "api-key", "key": "x"}}, held.env)
    assert settings.read("auth", held.env)["config"] == {"n": {"type": "api-key", "key": settings_job.MASKED}}
    assert settings.read("auth", held.env)["files"] == {}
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
            raise Error(kind, "the stack's executor is not connected")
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


def test_AUTH_03_an_entry_that_is_the_one_that_went_is_that_one_renamed_and_no_other():
    app, other = {"type": "app", "appId": "1"}, {"type": "app", "appId": "2"}
    files = {"a": {"privateKeyFile": {}}, "b": {"privateKeyFile": {}}}
    for before, after, wanted in (({"a": app}, {"n": app}, {"a": "n"}), ({"a": app}, {"n": other}, {}), ({"a": app}, {"a": app, "n": app}, {}), ({"a": app}, {}, {}), ({"c": app}, {"n": app}, {}),
                                  ({"a": app, "b": other}, {"n": other, "m": app}, {"a": "m", "b": "n"}), ({"a": app, "b": app}, {"n": app}, {}), ({"a": app}, {"n": app, "m": app}, {})):
        assert settings_job.renamed(before, after, files) == wanted, (before, after)
