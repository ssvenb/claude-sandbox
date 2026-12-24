"""src/interfaces/driver/host/delegation.py: the delegation contract for the driver that does what it
asks, and what of the configuration it checks requests against."""
import json
import time

import pytest

from interfaces.driver.host import config, delegation
from services.delegation.host import contract


def test_a_driver_speaks_the_services_contract_through_its_interface():
    assert (delegation.check, delegation.Refused, delegation.OPS) == (contract.check, contract.Refused, contract.OPS)
    assert delegation.SOCKET == "sessions.sock"
    assert not hasattr(delegation, "starter_env")  # what a session starts with is what its run's open handed over


def test_a_groups_projects_are_those_whose_file_names_it(tmp_path):
    projects = tmp_path / "projects"  # of the settings directory (SET-31)
    projects.mkdir()
    for name, own in {"app": {"group": "work"}, "api": {"group": "work"}, "blog": {"group": "home"}, "none": {}}.items():
        (projects / f"{name}.json").write_text(json.dumps(own))
    (projects / "broken.json").write_text("{")
    (projects / "list.json").write_text("[]")
    env = {"SANDBOX_SETTINGS_DIR": str(tmp_path)}
    assert delegation.projects(env, "work") == ["api", "app"]
    assert delegation.projects(env, "home") == ["blog"] and delegation.projects(env, "other") == []
    assert [config.project_group(env, n) for n in ("app", "none", "broken", "list", "missing")] == ["work", "", "", "", ""]


def test_the_roles_are_named_and_described_and_none_without_a_readable_file(tmp_path):
    roles = tmp_path / "roles.json"
    roles.write_text(json.dumps({"coder": {"label": "Coder", "description": "Opens pull requests", "briefing": "x"}, "lead": {}}))
    assert delegation.roles({"SANDBOX_SETTINGS_DIR": str(tmp_path)}) == {
        "coder": {"label": "Coder", "description": "Opens pull requests"}, "lead": {"label": "lead", "description": ""}}
    roles.write_text("[]")
    assert delegation.roles({"SANDBOX_SETTINGS_DIR": str(tmp_path)}) == {}



def test_a_projects_repo_is_its_files_own_repo(tmp_path):
    """CFG-04, ORC-184: the project file's `repo`, the sandbox's own; "" for none, or a file that cannot be read."""
    projects = tmp_path / "projects"
    projects.mkdir()
    for name, own in {"app": {"group": "work", "repo": " https://github.com/o/app "}, "none": {"group": "work"},
                      "old": {"plugins": {"git-workspace": {"repo": "https://github.com/o/old"}}}, "odd": {"repo": 5}}.items():
        (projects / f"{name}.json").write_text(json.dumps(own))
    (projects / "broken.json").write_text("{")
    env = {"SANDBOX_SETTINGS_DIR": str(tmp_path)}
    assert [delegation.repo(env, n) for n in ("app", "none", "old", "odd", "broken", "missing")] == [
        "https://github.com/o/app", "", "", "", "", ""]


def test_a_role_orchestrates_the_groups_its_orchestrates_names(tmp_path):
    """ORC-222: its `orchestrates` per group, the sandbox's own setting; the orchestrator plugin's switch
    alone makes no orchestrator."""
    (tmp_path / "roles.json").write_text(json.dumps({
        "lead": {"groupSettings": {"work": {"orchestrates": True}, "home": {"orchestrates": False}, "lab": {"orchestrates": "yes"}}},
        "plugged": {"groupSettings": {"work": {"plugins": {"orchestrator": {"enabled": True}}}}},
        "coder": {}}))
    env = {"SANDBOX_SETTINGS_DIR": str(tmp_path)}
    assert delegation.orchestrates({"groupSettings": {"work": {"orchestrates": True}, "home": {}}}) == ["work"]
    assert delegation.orchestrators(env, "work") == {"lead"} and delegation.orchestrators(env, "lab") == {"lead"}
    assert delegation.orchestrators(env, "home") == set()


# --- a run on the delegation service (ORC-61, ORC-87) --------------------------------------------

def test_a_run_is_opened_and_held_where_the_service_answers_with_its_starters_environment(services_home, run_service, tmp_path):
    """ORC-61, SVC-76: opened once, with what its sessions run with (its starter's), and held on a connection of its own
    until it is closed, once too."""
    service = run_service("delegation")
    (tmp_path / "starter.json").write_text(json.dumps({"HOME": "/s"}))
    env = {**services_home.env, "SANDBOX_STARTER_ENV": str(tmp_path / "starter.json")}
    run = delegation.RunDelegation(env, "abc123-0f")
    assert run.open() == {"dir": "/d"} and run.open() == {"dir": "/d"}  # once
    hold = run.hold
    run.close()
    run.close()  # once
    assert not hold.thread.is_alive()
    [opened], [closed] = service.asked("open_run"), service.asked("close_run")
    assert opened["args"] == {"run": "abc123-0f", "env": env, "starter": {"HOME": "/s"}} and closed["args"] == {"run": "abc123-0f"}
    assert service.asked("hold_run")[0]["args"] == {"run": "abc123-0f"}


def test_a_starter_that_cannot_be_had_is_none_never_the_runs_environment(tmp_path):
    """ORC-67: missing, unreadable, empty or not a map of strings: None (the service then serves the
    run no socket), never the run's own environment."""
    env = {"HOME": str(tmp_path), "SANDBOX_STARTER_ENV": str(tmp_path / "none"), "A": "1"}
    assert delegation.RunDelegation(env, "r").starter() is None
    assert delegation.RunDelegation({"HOME": str(tmp_path)}, "r").starter() is None
    for bad in ('{"A": 1}', "{}", "[]", "not json"):
        (tmp_path / "bad").write_text(bad)
        assert delegation.RunDelegation({**env, "SANDBOX_STARTER_ENV": str(tmp_path / "bad")}, "r").starter() is None


@pytest.mark.parametrize("how", ["nothing there", "not the user's", "refuses"])
def test_a_run_is_not_opened_where_the_service_is_not_there_is_not_the_users_or_refuses(services_home, stand_in, how):
    """ORC-87, SEC-98: no service, or one that does not prove it is the user's, which is sent nothing of the run's: no
    error of the driver's (ORC-63 is the plugin's), and at once, for a run that does not orchestrate."""
    service = None
    if how == "not the user's":
        service = stand_in("delegation", proof="wrong")
    elif how == "refuses":
        service = stand_in("delegation", lambda request: {"error": {"kind": "failed", "message": "no"}})
    began = time.monotonic()
    run = delegation.RunDelegation(services_home.env, "r")
    assert run.open() is None
    run.close()
    assert time.monotonic() - began < 5  # no 10 s of a service that may not run
    assert service is None or [r["op"] for r in service.heard] == ["hello", *(["open_run"] if how == "refuses" else [])]
