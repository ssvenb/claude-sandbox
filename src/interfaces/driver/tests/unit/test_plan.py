"""src/interfaces/driver/host/plan.py: what a run is handed of what the user has entered (USR-02, USR-03, USR-06, USR-12, USR-14), worked out from a
configuration of the test's own (runs.plan_of's, its agent and its plugins the test's)."""
import base64
import json
import os

import pytest

from common.host import Die
from interfaces.driver.host import plan, runs
from interfaces.driver.host.plan import PLACE
from interfaces.service.host.sandbox import HANDED
from services.interface import wire

SA = {"type": "gcp-service-account", "serviceAccount": "sa@p.iam"}
KEY = {"type": "api-key", "key": "K"}
SIGNED = json.dumps({"provider": "projects/1/p", "token": "signed"})  # what the credentials service would have signed (support/entered.py)
TYPES = {"api-key": {"required": ["key"], "optional": [], "secrets": ["key"]},
         "gcp-service-account": {"required": ["serviceAccount"], "optional": ["project", "credentialFile"], "secrets": []}}


@pytest.fixture
def planned(sb, monkeypatch):
    """planned(auth={…}, files={"name/field": text}, config={…}, **env): the plan of a run whose plugin `p` asks for the host's certificates and has settings that name an
    authentication: `auth`, to mint with; `attached`, for its account's name alone; `filled`, by its file; and `routes`, a list of objects whose `auth` does."""
    monkeypatch.setenv("CLAUDE_SANDBOX_CERTIFICATES", str(sb.tmp / "certificates"))
    roots = sb.tmp / "plugins"
    (roots / "p").mkdir(parents=True)
    google = {"type": "auth", "auth": "gcp-service-account"}
    (roots / "p/plugin.json").write_text(json.dumps({
        "hostCertificates": True, "authTypes": TYPES,
        "settings": [{"key": "auth", "env": "P_AUTH", **google}, {"key": "key", "env": "P_KEY_AUTH", "type": "auth", "auth": "api-key", "fills": {"key": "P_KEY"}},
                     {"key": "attached", "env": "P_ATTACHED", **google, "fills": {"serviceAccount": "P_ACCOUNT"}},
                     {"key": "filled", "env": "P_FILLED", **google, "fills": {"credentialFile": "P_FILE"}},
                     {"key": "routes", "env": "P_ROUTES", "type": "list", "items": {"type": "object", "fields": [
                         {"key": "auth", "type": "auth", "auth": ["api-key", "gcp-service-account"]}]}}]}))
    sb.roots(plugins_dir=roots)
    settings = sb.tmp / "settings"
    settings.mkdir()
    sb.env["SANDBOX_SETTINGS_DIR"] = str(settings)

    def of(auth=None, files=None, config=None, **env):
        (settings / "auth.json").write_text(json.dumps(auth or {}))
        for name, text in (files or {}).items():
            (settings / "auth-files" / name).parent.mkdir(parents=True, exist_ok=True)
            (settings / "auth-files" / name).write_text(text)
        sb.config({"agentVersion": "1.2.3", "plugins": {"p": {"enabled": True, **(config or {})}}})
        return runs.plan_of(runs.parse(["--project", "project"]), sb._env(env))
    return of


def held(found) -> dict:
    return {f["path"]: base64.b64decode(f["data"]).decode() for f in found["files"]}


def test_USR_03_AUTH_24_the_entries_the_configuration_names_alone_with_their_files(planned):
    """One a setting names, one named in a list; not the others there are."""
    auth = {"one": {"type": "api-key", "key": "K1"}, "two": {"type": "api-key", "key": "K2"}, "other": {"type": "api-key", "key": "K3"}}
    found = planned(auth, {"one/extra": "E", "other/extra": "no"}, {"key": "one", "routes": [{"auth": "two"}]})
    files = held(found)
    assert json.loads(files.pop("settings/auth.json")) == {"one": auth["one"], "two": auth["two"]}
    assert files == {"settings/auth-files/one/extra": "E"} and found["paths"] == {"SANDBOX_SETTINGS_DIR": "settings", "SANDBOX_HOST_CERTIFICATES": "certificates"}
    assert "K3" not in json.dumps(found)


def test_USR_02_the_plan_has_what_the_containers_are_handed_and_goes_over_the_wire(planned):
    found = planned()
    assert set(found) == {"run", "files", "paths", "user", "follow"} and found["user"] == {"entries": []} and found["follow"] == [] == found["files"]
    json.dumps(found)


def test_an_authentication_there_is_not_is_warned_of(planned):
    said = planned({"k": {"type": "api-key", "key": "K"}}, config={"routes": [{"auth": "nobody"}]})["run"]["said"]
    assert any(which == "err" and "names nobody, which" in line for which, line in said)


def test_USR_03_STK_37_the_hosts_certificates_are_there_for_who_asks_for_them(planned, sb):
    (sb.tmp / "certificates/deeper").mkdir(parents=True)
    (sb.tmp / "certificates/a.crt").write_bytes(b"\xff\x00")
    (sb.tmp / "certificates/deeper/b.crt").write_text("B")
    found = planned()
    assert {f["path"]: base64.b64decode(f["data"]) for f in found["files"]} == {"certificates/a.crt": b"\xff\x00", "certificates/deeper/b.crt": b"B"}
    assert found["paths"]["SANDBOX_HOST_CERTIFICATES"] == "certificates"
    manifest = sb.tmp / "plugins/p/plugin.json"
    manifest.write_text(json.dumps({**json.loads(manifest.read_text()), "hostCertificates": False}))
    found = planned()
    assert found["files"] == [] and "SANDBOX_HOST_CERTIFICATES" not in found["paths"]


def test_USR_06_more_than_a_run_can_be_handed_is_refused_naming_the_largest(planned):
    with pytest.raises(Die, match=rf"more than 640 KiB: the largest is the authentication 'k', 640 KiB \({plan.MOST + 1} bytes\)"):
        planned({"k": KEY}, {"k/extra": "x" * (plan.MOST + 1)}, {"key": "k"})
    with pytest.raises(Die, match="more than 640 KiB"):  # the entries count too
        planned({"k": KEY}, {"k/extra": "x" * plan.MOST}, {"key": "k"})


# --- SEC-117: what a run's containers are handed of it ---------------------------------------------------------------------------------

@pytest.fixture
def secret(sb, monkeypatch):
    """secret(name=bytes, …): the secret this process's container was handed, as the runtime port mounts it: its directory; .put(name, bytes) a value put anew."""
    folder = sb.tmp / "secret"

    def put(name, data):
        (folder / f"{name}.new").write_bytes(data)
        (folder / f"{name}.new").chmod(0o600)
        (folder / f"{name}.new").replace(folder / name)

    def handed(**values):
        folder.mkdir(mode=0o700, exist_ok=True)
        for name, data in values.items():
            put(name.replace("_", "-"), data)
        monkeypatch.setenv(HANDED, str(folder))
        return folder
    handed.put = put
    return handed


def test_USR_02_a_process_of_a_runs_containers_has_the_plan_of_their_secret_and_any_other_none(secret, monkeypatch):
    monkeypatch.delenv(HANDED, raising=False)
    assert plan.handed() is None  # no container: a driver that works its plan out itself
    folder = secret(token=b"t")
    assert plan.handed() is None  # one that was handed no plan
    secret(plan=b'{"run": {"id": "0a1b2c-0"}}')
    assert plan.handed() == {"run": {"id": "0a1b2c-0"}} == plan.handed()  # as often as it is asked
    (folder / "plan").chmod(0o644)
    with pytest.raises(wire.Unsafe, match="others"):  # SEC-100
        plan.handed()


LAID = {"files": [{"path": "settings/auth.json", "key": "file-0"}, {"path": "further/g/subject-token", "key": "file-1"}],
        "paths": {"SANDBOX_SETTINGS_DIR": "settings", "SANDBOX_HOST_CERTIFICATES": "certificates", "KEY": "further/g/subject-token"}}


def test_USR_13_a_plans_files_are_where_its_paths_say_and_one_put_anew_is_what_the_next_reader_finds(secret, sb):
    folder, place = secret(file_0=b"{}", file_1=b"subject"), sb.tmp / "at/plan"
    place.parent.mkdir()
    plan.laid_out(LAID, str(place))
    assert (place / "settings/auth.json").read_bytes() == b"{}" and (place / "further/g/subject-token").read_bytes() == b"subject"
    secret.put("file-1", b"renewed")
    assert (place / "further/g/subject-token").read_bytes() == b"renewed"
    # Nothing of it is written here: a link to its value each, and no other name beside them.
    assert {str(p.relative_to(place)): os.readlink(p) for p in place.rglob("*") if not p.is_dir()} == {
        "settings/auth.json": f"{folder}/file-0", "further/g/subject-token": f"{folder}/file-1"}


def test_SEC_117_a_plans_directories_are_the_users_alone_and_a_path_that_holds_nothing_is_an_empty_one(secret, sb):
    secret(file_0=b"{}", file_1=b"subject")
    before = os.umask(0)
    try:
        plan.laid_out(LAID, str(sb.tmp / "plan"))
    finally:
        os.umask(before)
    folders = [sb.tmp / "plan", *(p for p in (sb.tmp / "plan").rglob("*") if p.is_dir())]
    assert len(folders) == 5 and {p.stat().st_mode & 0o777 for p in folders} == {0o700}
    assert list((sb.tmp / "plan/certificates").iterdir()) == []  # where none were handed over (USR-03)


def test_a_plan_laid_out_again_is_as_it_is_now(secret, sb):
    """An executor started once more in the same place: its links lead to the secret it was handed."""
    secret(file_0=b"{}", file_1=b"old")
    plan.laid_out(LAID, str(sb.tmp / "plan"))
    plan.laid_out({"files": [{"path": "settings/auth.json", "key": "file-1"}], "paths": {}}, str(sb.tmp / "plan"))
    assert (sb.tmp / "plan/settings/auth.json").read_bytes() == b"old"


def test_INST_136_the_projects_and_groups_there_are(sb):
    projects = sb.tmp / "settings/projects"
    projects.mkdir(parents=True)
    (projects / "app.json").write_text("{}")
    env = {"HOME": str(sb.home), "SANDBOX_SETTINGS_DIR": str(sb.tmp / "settings")}
    assert plan.known(env) == {"projects": ["app"], "groups": []}
    (sb.tmp / "settings/settings.json").write_text('{"groups": "g"}')
    assert plan.known(env) == {"projects": ["app"], "groups": None}


# --- USR-12, USR-14: the sandbox's own identity at Google ----------------------------------------------------------------------------

@pytest.mark.parametrize("config", [{"auth": "g"}, {"filled": "g"}, {"routes": [{"auth": "g"}]}], ids=["no fills", "fills its file", "in a list"])
def test_USR_12_an_entry_to_mint_with_has_a_credential_that_names_its_signed_token(planned, config):
    found = planned({"g": SA}, config=config, GOOGLE=SIGNED)
    files = held(found)
    credential = json.loads(files["settings/auth-files/g/credential"])
    assert credential["type"] == "external_account" and credential["audience"] == "//iam.googleapis.com/projects/1/p"
    assert credential["credential_source"] == {"file": f"{PLACE}/further/g/token"} and files["further/g/token"] == "signed"
    assert [(f["entry"], f["path"]) for f in found["follow"]] == [("g", "further/g/token")] and found["follow"][0]["version"]
    assert found["paths"].get("P_FILE") == ("settings/auth-files/g/credential" if "filled" in config else None)


def test_USR_12_for_its_accounts_name_alone_nothing_is_signed_and_a_file_of_its_own_is_the_credential(planned):
    found = planned({"g": SA}, config={"attached": "g"}, GOOGLE=SIGNED)
    assert set(held(found)) == {"settings/auth.json"} and found["follow"] == [] and found["run"]["env"]["P_ACCOUNT"] == "sa@p.iam"
    found = planned({"g": SA}, {"g/credential": "OWN"}, {"auth": "g"})
    assert held(found)["settings/auth-files/g/credential"] == "OWN" and found["follow"] == []


def test_USR_14_without_a_credential_the_start_is_stopped_naming_both_ways(planned):
    with pytest.raises(Die, match="Authentication 'g' has no Google credential: the sandbox is not registered.*General.*register.*credential file"):
        planned({"g": SA}, config={"auth": "g"}, GOOGLE_APPLICATION_CREDENTIALS="/there")
