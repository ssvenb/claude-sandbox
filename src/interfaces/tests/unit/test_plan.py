"""src/interfaces/driver/host/plan.py: what a run is handed of the user's files (USR-02, USR-03, USR-06, USR-07, USR-11), worked out from a
configuration of the test's own (runs.plan_of's, its agent and its plugins the test's)."""
import base64
import json
import os

import pytest

from common.host import Die
from interfaces.driver.host import config, federated, plan, runs, user_jobs
from interfaces.service.host.sandbox import FURTHER, HERE, PLAN_VARIABLE

SA = {"type": "gcp-service-account"}


@pytest.fixture
def planned(sb):
    """planned(auth={…}, files={"name/field": text}, config={…}, **env): the plan of a run whose plugin `p` declares host files FILE and FOLDER, a setting
    `auth` that names an authentication, and `routes`, a list of objects whose `auth` does."""
    roots = sb.tmp / "plugins"
    (roots / "p").mkdir(parents=True)
    (roots / "p/plugin.json").write_text(json.dumps({
        "hostFiles": [{"env": "FILE", "default": "~/.p/file", "kind": "file"}, {"env": "FOLDER", "kind": "directory"}],
        "settings": [{"key": "auth", "env": "P_AUTH", "type": "auth", "authTypes": ["api-key", "gcp-service-account"], "fills": {"key": "P_KEY"}},
                     {"key": "routes", "env": "P_ROUTES", "type": "list", "items": {"type": "object", "fields": [
                         {"key": "auth", "type": "auth", "authTypes": ["api-key", "gcp-service-account"]}]}}]}))
    sb.roots(plugins_dir=roots)
    settings = sb.tmp / "settings"
    settings.mkdir()
    sb.env["SANDBOX_SETTINGS_DIR"] = str(settings)

    def of(auth=None, files=None, config=None, **env):
        (settings / "auth.json").write_text(json.dumps(auth or {}))
        (settings / "auth.json").chmod(0o600)
        for name, text in (files or {}).items():
            (settings / "auth-files" / name).parent.mkdir(parents=True, exist_ok=True)
            (settings / "auth-files" / name).write_text(text)
        sb.env["SANDBOX_SETTINGS_DIR"] = str(settings)
        sb.config({"agentVersion": "1.2.3", "agents": {"claude": {"homeMount": True}}, "plugins": {"p": {"enabled": True, **(config or {})}}})
        return runs.plan_of(runs.parse([]), sb._env(env))
    return of


def held(found) -> dict:
    return {f["path"]: base64.b64decode(f["data"]).decode() for f in found["files"]}


def test_USR_03_AUTH_24_the_entries_the_configuration_names_alone_with_their_files(planned):
    """One a setting names, one named in a list; not the others there are."""
    auth = {"one": {"type": "api-key", "key": "K1"}, "two": {"type": "api-key", "key": "K2"}, "other": {"type": "api-key", "key": "K3"}}
    found = planned(auth, {"one/extra": "E", "other/extra": "no"}, {"auth": "one", "routes": [{"auth": "two"}]})
    files = held(found)
    assert json.loads(files.pop("settings/auth.json")) == {"one": auth["one"], "two": auth["two"]}
    assert files == {"settings/auth-files/one/extra": "E"} and found["paths"] == {"SANDBOX_SETTINGS_DIR": "settings"}
    assert "K3" not in json.dumps(found)


def test_USR_02_the_plan_says_the_users_own_places_as_texts(planned, sb):
    found = planned()
    assert found["user"] == {"settings_dir": str((sb.tmp / "settings").resolve()), "host_files": {
        "GOOGLE_APPLICATION_CREDENTIALS": str(sb.home.resolve() / ".config/gcloud/application_default_credentials.json")}, "entries": [], "agent_files": [
        {"path": str(sb.home / ".claude"), "kind": "directory", "writes": [".credentials.json"]}, {"path": str(sb.home / ".claude.json"), "kind": "file", "writes": []}]}
    assert set(found) == {"run", "files", "paths", "user", "follow"} and found["follow"] == []
    json.dumps(found)  # it goes over the wire as it is


def test_an_authentication_there_is_not_is_warned_of(planned):
    said = planned({"k": {"type": "api-key", "key": "K"}}, config={"routes": [{"auth": "nobody"}]})["run"]["said"]
    assert any(which == "err" and "names nobody, which" in line for which, line in said)


def test_USR_03_USR_07_host_files_as_configured_and_those_that_cannot_be_had_left_as_they_are(planned, sb):
    folder = sb.tmp / "folder"
    (folder / "a/b").mkdir(parents=True)
    (folder / "a/b/f").write_text("deep")
    (folder / "to-f").symlink_to("a/b/f")
    (folder / "to-a").symlink_to("a")
    os.mkfifo(folder / "fifo")
    (sb.home / ".p").mkdir(parents=True)
    (sb.home / ".p/file").write_text("the default one")
    found = planned(FOLDER=str(folder))
    files = held(found)
    assert files.pop("settings/auth.json") == "{}"  # none named: none
    assert files == {"host/FILE": "the default one", "host/FOLDER/a/b/f": "deep", "host/FOLDER/to-f": "deep"}
    assert found["paths"] == {"SANDBOX_SETTINGS_DIR": "settings", "FILE": "host/FILE", "FOLDER": "host/FOLDER"}
    assert ("out", f"📁 FOLDER: {folder}") in [tuple(s) for s in found["run"]["said"]]
    found = planned(FILE="/none/file", FOLDER="relative")
    assert set(held(found)) == {"settings/auth.json"} and "FILE" not in found["paths"]
    assert (found["run"]["env"]["FILE"], found["run"]["env"]["FOLDER"]) == ("/none/file", "relative")


@pytest.mark.parametrize("own", [False, True], ids=["none-of-its-own", "a-credential-of-its-own"])
def test_USR_11_the_cores_host_file_where_an_entry_of_its_type_has_no_file(planned, sb, own):
    adc = sb.tmp / "adc.json"
    adc.write_text("ADC")
    found = planned({"sa": SA}, {"sa/credential": "OWN"} if own else {}, {"auth": "sa"}, GOOGLE_APPLICATION_CREDENTIALS=str(adc))
    assert ("ADC" in held(found).values()) is not own and ("GOOGLE_APPLICATION_CREDENTIALS" in found["paths"]) is not own
    found = planned({"k": {"type": "api-key", "key": "K"}}, config={"auth": "k"}, GOOGLE_APPLICATION_CREDENTIALS=str(adc))
    assert "ADC" not in held(found).values()  # another type needs none


def test_USR_06_more_than_a_run_can_be_handed_is_refused_naming_the_largest(planned, sb):
    big = sb.tmp / "big"
    big.write_bytes(b"x" * (plan.MOST + 1))
    with pytest.raises(Die, match=rf"more than 640 KiB: the largest is {big}, 640 KiB \({plan.MOST + 1} bytes\)"):
        planned(FILE=str(big))
    big.write_bytes(b"x" * plan.MOST)
    with pytest.raises(Die, match="more than 640 KiB"):  # the authentications count too
        planned({"k": {"type": "api-key", "key": "K"}}, config={"auth": "k"}, FILE=str(big))


def test_USR_02_the_runs_process_takes_its_plan_from_its_descriptor_alone(monkeypatch):
    r, w = os.pipe()
    os.write(w, json.dumps({"run": {}}).encode())
    os.close(w)
    monkeypatch.setenv(PLAN_VARIABLE, str(r))
    assert plan.handed() == {"run": {}} and PLAN_VARIABLE not in os.environ  # nothing it starts looks for one
    with pytest.raises(OSError):
        os.fstat(r)
    with pytest.raises(Die, match="--planned is a session's"):
        plan.handed()


def test_INST_136_the_projects_and_groups_there_are(sb):
    projects = sb.tmp / "settings/projects"
    projects.mkdir(parents=True)
    (projects / "app.json").write_text("{}")
    env = sb._env({"SANDBOX_SETTINGS_DIR": str(sb.tmp / "settings")})
    assert plan.known(env, [str(projects / "app.json"), "/none.json"]) == {
        "projects": ["app"], "groups": [], "projects_dir": str(projects), "files": {str(projects / "app.json"): True, "/none.json": False}}
    (sb.tmp / "settings/settings.json").write_text("[]")
    assert plan.known(env, [])["groups"] is None


# --- USR-12..USR-14: a federated Google credential -------------------------------------------------------------------------------

@pytest.fixture
def gcloud(sb):
    """gcloud's directory with the further files of such a credential: `.put(name, text)` one, `.token` a credential by a token's file, `.certificate(…)` one by a certificate."""
    folder = sb.home / ".config/gcloud"
    folder.mkdir(parents=True)

    class Gcloud:
        dir = folder

        @staticmethod
        def put(name, text="x") -> str:
            (folder / name).write_text(text)
            return str(folder / name)

        @staticmethod
        def by(source) -> str:
            return json.dumps({"type": "external_account", "audience": "a", "credential_source": source})

        def pairs(self, name="certificate_config.json") -> str:
            return self.put(name, json.dumps({"cert_configs": {"workload": {"cert_path": self.put("c.pem", "CERT"), "key_path": self.put("k.pem", "KEY")}, "other": 1}}))
    return Gcloud()


def test_USR_12_a_credentials_file_of_its_own_is_in_the_plan_with_what_it_names_at_places_of_the_plan(planned, gcloud):
    token = gcloud.put("token", "subject")
    found = planned({"g": SA}, {"g/credential": gcloud.by({"file": token, "format": {"type": "text"}})}, {"auth": "g"})
    files = held(found)
    assert json.loads(files["settings/auth-files/g/credential"])["credential_source"] == {"file": f"{HERE}/{FURTHER}/g/subject-token", "format": {"type": "text"}}
    assert files[f"{FURTHER}/g/subject-token"] == "subject" and [(f["entry"], f["path"]) for f in found["follow"]] == [("g", token)] and found["follow"][0]["version"]
    assert found["user"]["entries"] == ["g"]


def test_USR_12_USR_11_the_default_certificate_is_named_and_the_configuration_says_what_it_said_besides(planned, gcloud):
    pairs, chain = gcloud.pairs(), gcloud.put("chain.pem", "ROOT")
    gcloud.put("application_default_credentials.json", gcloud.by({"certificate": {"use_default_certificate_config": True, "trust_chain_path": chain}}))
    found = planned({"g": SA}, config={"auth": "g"})
    files, at = held(found), f"{HERE}/{FURTHER}/host/GOOGLE_APPLICATION_CREDENTIALS"
    assert json.loads(files["host/GOOGLE_APPLICATION_CREDENTIALS"])["credential_source"]["certificate"] == {
        "certificate_config_location": f"{at}/certificates.json", "trust_chain_path": f"{at}/trust-chain.pem"}
    here = {p.rpartition("/")[2]: text for p, text in files.items() if p.startswith(FURTHER)}
    assert json.loads(here.pop("certificates.json")) == {"cert_configs": {"workload": {"cert_path": f"{at}/certificate.pem", "key_path": f"{at}/key.pem"}, "other": 1}}
    assert here == {"certificate.pem": "CERT", "key.pem": "KEY", "trust-chain.pem": "ROOT"}
    assert sorted(f["path"] for f in found["follow"]) == sorted([pairs, chain, str(gcloud.dir / "c.pem"), str(gcloud.dir / "k.pem")])


def test_USR_13_what_is_asked_for_again_is_what_a_plan_made_now_would_have(planned, gcloud, sb):
    token = gcloud.put("token", "subject")
    before = held(planned({"g": SA}, {"g/credential": gcloud.by({"file": token})}, {"auth": "g"}))
    assert {p: d.decode() for p, d in plan.renewed(sb._env({}), "g").items()} == {p: t for p, t in before.items() if p != "settings/auth.json"}
    gcloud.put("token", "renewed")
    assert plan.renewed(sb._env({}), "g")[f"{FURTHER}/g/subject-token"] == b"renewed"
    with pytest.raises(Die, match="No authentication 'nobody'"):
        plan.renewed(sb._env({}), "nobody")


@pytest.mark.parametrize("source, said", [
    ({"executable": {"command": "/opt/idp/print-token --secret hunter2", "timeout_millis": 1}}, "the program /opt/idp/print-token,"),
    ({"executable": None}, "the program \\(none is named\\)"), ({"file": "/nonexistent/token"}, "the file /nonexistent/token, which cannot be read: No such file"),
    ({"file": "token"}, "no absolute path"), ({"file": "/"}, "cannot be read: Is a directory"), ({"certificate": {"use_default_certificate_config": True}}, "certificate_config.json, which cannot be read")])
@pytest.mark.parametrize("own", [True, False])
def test_USR_14_a_credential_no_container_can_use_stops_the_start_naming_whose_and_what(planned, gcloud, source, said, own):
    whose = "the authentication 'g'" if own else "the application default credentials"
    if not own:
        gcloud.put("application_default_credentials.json", gcloud.by(source))
    with pytest.raises(Die, match=f"{whose}.*{said}") as e:
        planned({"g": SA}, {"g/credential": gcloud.by(source)} if own else None, {"auth": "g"})
    assert "hunter2" not in str(e.value)


@pytest.mark.parametrize("text", ["no json", "[]", '{"type": "service_account", "private_key": "x"}', '{"type": "external_account"}',
                                  '{"type": "external_account", "credential_source": {"url": "http://169.254.169.254/token"}}',
                                  '{"type": "impersonated_service_account", "source_credentials": {"type": "external_account", "credential_source": {"file": "/nonexistent"}}}'])
def test_USR_12_what_names_no_further_file_is_in_the_plan_as_it_is(planned, text):
    found = planned({"g": SA}, {"g/credential": text}, {"auth": "g"})
    assert held(found)["settings/auth-files/g/credential"] == text and found["follow"] == []


def test_USR_04_the_executors_answer_has_the_further_files_by_the_names_the_user_gave_them(planned, gcloud, sb, monkeypatch):
    token = gcloud.put("token", "subject")
    planned({"g": SA, "k": {"type": "api-key", "key": "K"}}, {"g/credential": gcloud.by({"file": token})}, {"auth": "g"})
    for name, value in sb._env({}).items():
        monkeypatch.setenv(name, value)
    said = user_jobs.got({"get": "g"})
    assert said["more"] == {token: base64.b64encode(b"subject").decode()} and "more" not in user_jobs.got({"get": "k"})
    assert set(user_jobs.got({"get": "g", "plan": True})["plan_files"]) == {"settings/auth-files/g/credential", f"{FURTHER}/g/subject-token"}
    os.unlink(token)
    with pytest.raises(Die, match="the authentication 'g'.*token, which cannot be read"):
        user_jobs.got({"get": "g"})


# --- USR-11, USR-17: where the user's files are --------------------------------------------------------------------------------------

@pytest.mark.parametrize("env, path", [({}, "/h/.config/gcloud"), ({"CLOUDSDK_CONFIG": "/moved"}, "/moved"), ({"CLOUDSDK_CONFIG": "~/moved"}, "/h/moved"), ({"CLOUDSDK_CONFIG": ""}, "/h/.config/gcloud")])
def test_USR_11_the_default_login_is_in_gclouds_directory(env, path):
    [declared] = config.host_files_of()
    env = {"HOME": "/h", **env}
    assert str(config.host_file(env, declared)) == f"{path}/application_default_credentials.json" and str(config.gcloud_dir(env)) == path
    assert str(config.host_file({**env, "GOOGLE_APPLICATION_CREDENTIALS": "/x/${CLOUDSDK_CONFIG:-y}"}, declared)) == "/x/${CLOUDSDK_CONFIG:-y}"  # the user's own word, as it is


def test_USR_17_an_agents_files_are_named_as_written_and_one_that_is_nowhere_is_left_out():
    manifest = {"userFiles": [{"env": "D", "default": "~/.d", "kind": "directory", "writes": ["w"]}, {"default": "~/f/../g", "kind": "file"}, {"env": "UNSET", "kind": "file"}]}
    assert config.user_files({"HOME": "/h", "D": "/a/link"}, manifest) == [{"path": "/a/link", "kind": "directory", "writes": ["w"]}, {"path": "/h/f/../g", "kind": "file", "writes": []}]
    for bad in ({"userFiles": ["x"]}, {"userFiles": [{"kind": "socket", "default": "/x"}]}, {"userFiles": [{"kind": "file", "default": "/x", "writes": "all"}]}):
        with pytest.raises(ValueError):
            config.user_files({"HOME": "/h"}, bad)


def test_a_certificate_configuration_that_names_no_certificate_is_handed_on_as_it_is(gcloud, sb):
    pairs = gcloud.put("odd.json", "[]")
    found = federated.found(gcloud.by({"certificate": {"certificate_config_location": pairs}}).encode(), {"HOME": str(sb.home)})
    credential, files = found.placed("/plan")
    assert files == {"certificates.json": b"[]"} and json.loads(credential)["credential_source"]["certificate"]["certificate_config_location"] == "/plan/certificates.json"
