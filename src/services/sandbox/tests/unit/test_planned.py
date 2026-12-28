"""src/services/sandbox/host/planned.py: a run's plan taken apart for the run's own containers (SEC-117), and what of it is put anew (USR-13)."""
import base64
import json

import pytest

from services.sandbox.host import planned


def b64(text: str) -> str:
    return base64.b64encode(text.encode()).decode()


TOKEN = f"{planned.FURTHER}/g/token"
PLAN = {"run": {"id": "r", "env": {"A": "1"}}, "paths": {"SANDBOX_SETTINGS_DIR": "settings"}, "follow": [{"entry": "g", "path": TOKEN, "version": 1}],
        "user": {"entries": ["g"]},
        "files": [{"path": "settings/auth.json", "data": b64("the login")}, {"path": TOKEN, "data": b64("first")}]}


def test_the_runs_container_has_no_file_of_the_plan_and_its_executors_each_as_a_value_of_its_own():
    mine, jobs, kept = planned.apart(PLAN)
    assert list(mine) == ["plan"] and json.loads(mine["plan"]) == {k: PLAN[k] for k in ("run", "paths", "user")}
    said = json.loads(jobs["plan"])
    assert said["paths"] == PLAN["paths"] and {f["path"]: jobs[f["key"]] for f in said["files"]} == {"settings/auth.json": b"the login", TOKEN: b"first"}
    assert "the login" not in json.dumps([json.loads(mine["plan"]), said, kept]) and b64("the login") not in json.dumps(kept)
    keys = {f["path"]: f["key"] for f in said["files"]}
    assert kept == {"files": keys, "follow": [{**PLAN["follow"][0], "key": keys[TOKEN]}]}  # USR-13: which value is put anew


@pytest.mark.parametrize("plan", [{"files": [{"path": p, "data": b64("hunter2")}]} for p in ("../x", "/x", "a//b", "a/./b", "", 7, "a\0b")] +
                         [{"files": [{"path": "a"}]}, {"files": ["hunter2"]}, {"files": [{"path": "a", "data": "no base64: hunter2"}]}, {"paths": {"A": "../hunter"}}, {"follow": [7]}, {"follow": [{"entry": "g", "path": "no file of it", "version": 1}]}])
def test_a_plan_that_is_none_is_refused_saying_no_content(plan):
    with pytest.raises(ValueError) as e:
        planned.apart(plan)
    assert "hunter2" not in str(e.value)


# --- in a container that has files of a plan ---------------------------------------------------------------------------------------------------

@pytest.fixture
def place(tmp_path):
    """A plan's files, there: a federated credential with its further files, another's, and a host file."""
    at = tmp_path / "plan"
    for path, text in {"settings/auth-files/g/credential": f'{{"certificate_config_location": "{at}/further/g/certificates.json"}}', "settings/auth.json": "{}",
                       "further/g/certificates.json": f'{{"cert_path": "{at}/further/g/certificate.pem", "key_path": "{at}/further/g/key.pem"}}', "further/g/certificate.pem": "cert",
                       "further/g/key.pem": "key", "further/h/subject-token": "another's", "host/F": "f"}.items():
        (at / path).parent.mkdir(parents=True, exist_ok=True)
        (at / path).write_text(text)
    return at


def test_USR_12_SBX_38_a_file_is_taken_with_the_further_ones_it_names_and_those_these_name(place):
    found = planned.held([f"{place}/settings/auth-files/g/credential"], str(place))
    assert set(found) == {"settings/auth-files/g/credential", *(f"further/g/{n}" for n in ("certificates.json", "certificate.pem", "key.pem"))} and found["further/g/key.pem"] == b"key"
    assert planned.held([f"{place}/host/F"], str(place)) == {"host/F": b"f"}


def test_a_directory_is_taken_with_all_in_it(place):
    assert {p for p in planned.held([f"{place}/settings"], str(place)) if p.startswith("settings/")} == {"settings/auth.json", "settings/auth-files/g/credential"}


def test_what_is_not_in_the_plan_is_not_taken(place, tmp_path):
    """A variable without a value, one whose file the plan has not, and one that leads elsewhere: a run without a plan (a component's test) is started all the same."""
    (tmp_path / "elsewhere").write_text("x")
    (tmp_path / "plan-2").write_text("x")
    assert planned.held([None, "", f"{place}/host/G", str(tmp_path / "elsewhere"), str(tmp_path / "plan-2"), f"{place}/../elsewhere"], str(place)) == {}
