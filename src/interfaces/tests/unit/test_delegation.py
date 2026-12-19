"""src/interfaces/driver/host/delegation.py: the delegation contract for a driver that serves it, and
what of the configuration it checks requests against."""
import json

import pytest

from interfaces.driver.host import config, delegation
from services.delegation.host import contract


def test_a_driver_speaks_the_services_contract_through_its_interface():
    assert (delegation.check, delegation.declared, delegation.Refused, delegation.OPS) == (
        contract.check, contract.declared, contract.Refused, contract.OPS)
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

class Opened:
    """The delegation service's client, stood in for: what it was asked."""

    def __init__(self, asked, fail=None):
        self.asked, self.fail = asked, fail

    def __call__(self, token=None, env=None, wait=None):
        self.wait = wait
        return self

    def open_run(self, run, pid, env, starter=None):
        if self.fail:
            raise self.fail
        self.asked.append(("open_run", run, pid, starter))
        return {"dir": "/d"}

    def close_run(self, run):
        self.asked.append(("close_run", run))


@pytest.fixture
def a_socket(tmp_path):
    """A socket at HOME's delegation directory (made with `mode`), nothing answering it."""
    import os
    import socket
    made = []

    def make(mode=0o700):
        folder = tmp_path / ".local/state/claude-sandbox/delegation"
        folder.mkdir(parents=True)
        folder.chmod(mode)
        s = socket.socket(socket.AF_UNIX)
        fd = os.open(folder, os.O_PATH)
        s.bind(f"/proc/self/fd/{fd}/daemon.sock")  # a path in an AF_UNIX address is at most 108 bytes
        os.close(fd)
        made.append(s)
        return folder
    yield make
    for s in made:
        s.close()


def test_a_run_is_opened_where_the_service_listens_with_its_starters_environment(tmp_path, monkeypatch, a_socket):
    import os
    a_socket()
    asked = []
    monkeypatch.setattr(delegation, "Delegation", Opened(asked))
    (tmp_path / "starter.json").write_text(json.dumps({"HOME": "/s"}))
    run = delegation.RunDelegation({"HOME": str(tmp_path), "SANDBOX_STARTER_ENV": str(tmp_path / "starter.json")}, "abc123-0f")
    assert run.open() == {"dir": "/d"} and run.open() == {"dir": "/d"}  # once
    run.close()
    run.close()  # once
    assert asked == [("open_run", "abc123-0f", os.getpid(), {"HOME": "/s"}), ("close_run", "abc123-0f")]
    assert delegation.Delegation.wait <= 2  # one try: no 10 s of a service that may not run


def test_a_starter_that_cannot_be_had_is_none_never_the_runs_environment(tmp_path):
    """ORC-67: missing, unreadable, empty or not a map of strings: None (the service then serves the
    run no socket), never the run's own environment."""
    env = {"HOME": str(tmp_path), "SANDBOX_STARTER_ENV": str(tmp_path / "none"), "A": "1"}
    assert delegation.RunDelegation(env, "r").starter() is None
    assert delegation.RunDelegation({"HOME": str(tmp_path)}, "r").starter() is None
    for bad in ('{"A": 1}', "{}", "[]", "not json"):
        (tmp_path / "bad").write_text(bad)
        assert delegation.RunDelegation({**env, "SANDBOX_STARTER_ENV": str(tmp_path / "bad")}, "r").starter() is None


@pytest.mark.parametrize("how", ["no socket", "open to others", "does not answer"])
def test_a_run_is_not_opened_where_the_service_is_not_there_is_unsafe_or_does_not_answer(tmp_path, monkeypatch, a_socket, how):
    """ORC-87: nothing connected to in an unsafe directory; no service: no error of the driver's (ORC-63
    is the plugin's)."""
    from services.interface.wire import Error
    if how != "no socket":
        a_socket(0o777 if how == "open to others" else 0o700)
    asked = []
    monkeypatch.setattr(delegation, "Delegation", Opened(asked, Error("failed", "no") if how == "does not answer" else None))
    run = delegation.RunDelegation({"HOME": str(tmp_path)}, "r")
    assert run.open() is None
    run.close()
    assert asked == []
