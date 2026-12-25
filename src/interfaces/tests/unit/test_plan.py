"""src/interfaces/driver/host/plan.py: what a run is handed of the user's files (USR-02, USR-03, USR-06, USR-07, USR-11), worked out from a
configuration of the test's own (runs.plan_of's, its agent and its plugins the test's)."""
import base64
import json
import os

import pytest

from common.host import Die
from interfaces.driver.host import plan, runs
from interfaces.service.host.sandbox import PLAN_VARIABLE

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
        "GOOGLE_APPLICATION_CREDENTIALS": str(sb.home.resolve() / ".config/gcloud/application_default_credentials.json")}}
    assert set(found) == {"run", "files", "paths", "user"}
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
