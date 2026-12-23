"""drivers/web/domain/recorded.py: the runs whose records this machine keeps, as the dashboard reads them
(SET-82, SET-83, SET-86, SET-87; WEB-44, WEB-127, WEB-168, WEB-312)."""
import json

import pytest
from domain import projects, recorded


@pytest.fixture
def runs(tmp_path, monkeypatch):
    """This machine's runs' records directory, in a HOME of the test's own; `put(run_id, record)`."""
    monkeypatch.setenv("HOME", str(tmp_path))
    folder = tmp_path / ".local/state/claude-sandbox/runs"
    folder.mkdir(parents=True)
    monkeypatch.setattr(projects, "group_of", lambda project: {"proj": "work"}.get(project, ""))
    monkeypatch.setattr(projects, "_roles", lambda: {"lead": {"groupSettings": {"work": {"orchestrates": True}}}, "coder": {}})

    def put(run_id, record):
        (folder / f"{run_id}.json").write_text(json.dumps(record))
    return put


def test_a_run_works_on_the_branch_its_record_keeps_in_its_project(runs):
    runs("0a1b2c", {"branch": "claude-code/20261201-0a1b2c", "project": "proj", "works_on": "feat/x"})
    rec = recorded.record("0a1b2c")
    assert recorded.works_on(rec) == "feat/x" and recorded.works_on(rec, "proj") == "feat/x"
    assert recorded.works_on(rec, "other") == ""  # of another project's run (WEB-44)
    assert recorded.works_on(recorded.record("ffffff")) == "" and recorded.works_on(recorded.record(None)) == ""  # no record


def test_a_record_of_no_branch_it_works_on_takes_its_own_branch_name(runs):
    """SET-86: a record kept before runs kept the branch they work on."""
    runs("0a1b2c", {"branch": "claude-code/20261201-0a1b2c"})
    assert recorded.works_on(recorded.record("0a1b2c"), "proj") == "claude-code/20261201-0a1b2c"


def test_a_run_is_resumable_where_its_record_keeps_its_own_branch_name(runs):
    """SET-81, WEB-127, WEB-168."""
    runs("0a1b2c", {"branch": "claude-code/20261201-0a1b2c"})
    runs("0a1b2d", {"on": {"project": "proj", "branch": "feat/legacy"}})
    assert [bool(recorded.own_branch(recorded.record(r))) for r in ("0a1b2c", "0a1b2d", "ffffff")] == [True, False, False]


def test_the_runs_are_listed_with_their_project_group_parent_and_start(runs):
    """A project's run; a project group's run on no project (its role's group); one started on a project
    (that project's group); a legacy one of no own branch name; a kept one (SVC-54)."""
    runs("000001", {"branch": "c/20261201-000001", "project": "proj", "works_on": "feat/a", "role": "coder",
                    "parent": "000002", "started": "2026-12-20T10:00:00+00:00", "deleted": True})
    runs("000002", {"branch": "c/20261201-000002", "project": "", "works_on": "c/20261201-000002", "role": "lead",
                    "parent": "", "started": "2026-12-20T09:00:00Z"})
    runs("000003", {"branch": "c/20261201-000003", "project": "proj", "on": {"project": "proj", "branch": ""},
                    "works_on": "c/20261201-000003", "role": "lead"})
    runs("000004", {"on": {"project": "proj", "branch": "feat/legacy"}})
    got = {r["run_id"]: r for r in recorded.listed(recorded.every())}
    assert got["000001"] == {"run_id": "000001", "project": "proj", "group": "", "branch": "feat/a", "own": True, "role": "coder",
                             "parent": "000002", "started": 1797760800.0, "deleted": True}
    assert (got["000002"]["group"], got["000002"]["project"], got["000002"]["started"]) == ("work", "", 1797757200.0)
    assert (got["000003"]["group"], got["000003"]["project"]) == ("work", "proj")
    assert got["000004"] == {"run_id": "000004", "project": "proj", "group": "work", "branch": "feat/legacy", "own": False, "role": "",
                             "parent": "", "started": 0.0, "deleted": False}


def test_the_group_a_record_keeps_wins():
    from domain import recorded
    assert recorded.group_of({"group": "g", "project": "", "role": "x"}) == "g"
