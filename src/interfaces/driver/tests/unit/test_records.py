"""src/interfaces/driver/host/records.py: runs' records, a run's deletion for good or kept (SVC-53..SVC-56),
the sweep of the kept runs (SVC-57..SVC-62), and what a record says (SET-82, SET-86, SET-87)."""
import pytest

from interfaces.driver.host import Die, kept, records
from interfaces.service.host.client import Error

OPEN = {"lists": [{"title": "Pull requests", "items": [{"ref": "#1", "branch": "feature/x", "status": "ok"}]}]}
GOOD = {"described": True, "notes": [], "sources": [{"plugin": "lister", "source": "s", "last_call": "succeeded"}]}


@pytest.fixture
def env(tmp_path):
    return {"HOME": str(tmp_path)}


def write(env, run_id, **rec):
    kept.change_run(env, run_id, lambda _: rec)


@pytest.fixture
def world(monkeypatch, env):
    """The polling service's views (`world.views[project]`: a view, or an Exception it raises) and
    the runs forgotten (`world.forgot`)."""
    class World:
        views: dict = {}
        forgot: list = []
        asked: list = []
        marks: list = []  # whether each run forgotten was marked as being deleted by then
    w = World()
    w.views, w.forgot, w.asked, w.marks = {}, [], [], []

    def refreshed(env_, project):
        w.asked.append(project)
        found = w.views.get(project, GOOD)
        if isinstance(found, Exception):
            raise found
        return found

    def forget(env_, run_id):
        w.forgot.append(run_id)
        w.marks.append((records.record(env_, run_id) or {}).get(records.DELETING))
        kept.remove_run(env_, run_id)
        return []
    monkeypatch.setattr(records, "refreshed", refreshed)
    monkeypatch.setattr(records, "forget", forget)
    return w


# --- what a record says ------------------------------------------------------------------------------

def test_works_on_is_the_records_else_the_branch_a_group_run_was_started_on_else_its_own():
    """SET-82, SET-86."""
    assert records.works_on({"works_on": "feature/a", "branch": "own"}) == "feature/a"
    assert records.works_on({"on": {"project": "p", "branch": "feature/b"}, "branch": "own"}) == "feature/b"
    assert records.works_on({"on": {"project": "p", "branch": ""}, "branch": "own"}) == "own"
    assert records.works_on({}) == ""


def test_INST_138_the_projects_files_that_records_name_are_each_named_once():
    assert records.project_files([{"file": "/b.json"}, {}, {"file": "/a.json"}, {"file": "/b.json"}, {"file": 7}]) == ["/a.json", "/b.json"]


def test_target_keys_name_the_target_branch_expanded_else_mark_the_default_branch():
    """SET-88: a named target kept by name, each {branch} replaced by the branch the run works on;
    none named: the default-branch mark, no name."""
    assert records.target_keys("rel/x", "fix/a") == {"target": "rel/x"}
    assert records.target_keys("integ/{branch}/{branch}", "fix/a") == {"target": "integ/fix/a/fix/a"}
    assert records.target_keys("", "fix/a") == {"target_default": True}


def test_project_of_is_the_records_else_the_one_a_group_run_was_started_on():
    assert records.project_of({"project": "p"}) == "p"
    assert records.project_of({"project": "", "on": {"project": "q"}}) == "q"
    assert records.project_of({"on": "junk"}) == ""


def test_open_on_is_the_items_not_done_on_the_branch_of_the_sections_and_the_run_items():
    view = {"lists": [{"title": "s", "items": [{"branch": "b", "status": "ok"}, {"branch": "b", "status": "done"},
                                               {"branch": "c"}]}],
            "run_items": [{"branch": "b"}]}
    assert records.open_on(view, "b") == [{"branch": "b", "status": "ok"}, {"branch": "b"}]
    assert records.open_on(view, "") == []


@pytest.mark.parametrize("view, why", [
    (None, "no view"),
    ({**GOOD, "described": False}, "not described"),
    ({**GOOD, "notes": ["Still being composed: this is the view as it was."]}, "still being composed"),
    ({**GOOD, "sources": [{"plugin": "l", "source": "s", "last_call": "failed", "error": "it broke"}]}, "it broke"),
    ({"described": True, "notes": []}, "says nothing of its sources"),
])
def test_a_view_that_cannot_be_trusted_says_why(view, why):
    """SVC-55, SVC-58."""
    assert why in records.untrusted(view)
    assert records.untrusted(GOOD) == ""


def test_a_failed_source_is_said_before_a_view_not_described():
    view = {"described": False, "sources": [{"plugin": "l", "source": "s", "last_call": "failed", "error": "broke"}]}
    assert "broke" in records.untrusted(view)


def test_resumed_clears_the_mark_and_keeps_the_time(env):
    """SET-87, SVC-66."""
    write(env, "0a0a0a", deleted=True, started="2020-01-01T00:00:00+00:00")
    records.resumed(env, "0a0a0a")
    rec = records.record(env, "0a0a0a")
    assert "deleted" not in rec and rec["started"] > "2020-01-01T00:00:00+00:00"
    records.resumed(env, "0b0b0b")  # no record: nothing made
    assert records.record(env, "0b0b0b") is None


def test_SVC_70_a_run_being_deleted_is_not_resumed_and_its_record_stays_as_it_is(env):
    write(env, "0a0a0a", deleted=True, deleting=True, branch="b")
    with pytest.raises(Die, match="Run 0a0a0a is being deleted for good and cannot be resumed"):
        records.resumed(env, "0a0a0a")
    assert records.record(env, "0a0a0a") == {"deleted": True, "deleting": True, "branch": "b"}


def test_records_are_the_runs_alone_and_one_that_cannot_be_read_is_said(env, records_here, capsys):
    write(env, "0a0a0a", project="p")
    write(env, "notarun")
    records_here(env).put(kept.RECORDS, "0b0b0b", [1])
    assert records.records(env) == {"0a0a0a": {"project": "p"}}
    assert "run 0b0b0b: its record cannot be read: it holds no JSON object" in capsys.readouterr().err
    assert records.record(env, "../x") is None
    with pytest.raises(Die, match="run-records 0b0b0b"):  # not a run of no record
        records.record(env, "0b0b0b")


def test_SVC_69_records_that_cannot_be_asked_for_are_a_refusal_and_nothing_is_forgotten(env, world, records_here, monkeypatch):
    write(env, "0a0a0a", project="", deleted=True)

    def unanswered(self, *a, **k):
        raise Error("failed", "the sandbox service does not answer: see systemctl status x")
    monkeypatch.setattr(records_here, "_ask", unanswered)
    for ask in (lambda: records.record(env, "0a0a0a"), lambda: records.records(env), lambda: records.amend(env, "0a0a0a", lambda rec: None),
                lambda: records.resumed(env, "0a0a0a"), lambda: records.delete_run(env, "0a0a0a"), lambda: records.sweep_deleted_runs(env, print)):
        with pytest.raises(Die, match="does not answer: see systemctl"):
            ask()
    assert world.forgot == []


def test_SBX_18_a_change_made_on_a_record_another_changed_meanwhile_is_made_again_on_that_one(env):
    write(env, "0a0a0a", n=1)
    seen = []

    def change(rec):
        seen.append(rec["n"])
        if len(seen) == 1:
            write(env, "0a0a0a", n=5, theirs=True)
        rec["n"] += 1
    assert records.amend(env, "0a0a0a", change)
    assert seen == [1, 5] and records.record(env, "0a0a0a") == {"n": 6, "theirs": True}


def test_what_the_agents_offered_is_kept_by_project_and_begun_anew_where_it_cannot_be_read(env, records_here):
    assert kept.offers(env) == {}
    assert kept.offer(env, "p", {"model": "a"}) == {"p": {"model": "a"}}
    assert kept.offer(env, "q", {"model": "b"}) == kept.offer(env, "q", {"model": "b"}) == kept.offers(env) == {"p": {"model": "a"}, "q": {"model": "b"}}
    records_here(env).put(kept.OFFERS, kept.OFFERS, "junk")
    with pytest.raises(Die):
        kept.offers(env)
    assert kept.offer(env, "p", {"model": "c"}) == kept.offers(env) == {"p": {"model": "c"}}


# --- a run's last session deleted (SVC-53..SVC-56) --------------------------------------------------------

def test_nothing_keeping_it_the_run_is_deleted_for_good(env, world):
    """SVC-53."""
    write(env, "0a0a0a", project="p", works_on="feature/x")
    assert records.delete_run(env, "0a0a0a") == []
    assert world.forgot == ["0a0a0a"] and world.asked == ["p"]
    assert world.marks == [True]  # before any service is told: a deletion cut short is taken up by the next sweep


def test_a_deletion_cut_short_is_taken_up_whatever_is_listed_by_now(env, world):
    world.views["p"] = {**GOOD, **OPEN}
    write(env, "0a0a0a", project="p", works_on="feature/x", deleted=True, deleting=True)
    write(env, "0b0b0b", project="p", works_on="feature/x", deleted=True, deleting=True)
    assert records.delete_run(env, "0a0a0a") == [] and world.forgot == ["0a0a0a"]
    assert records.sweep_deleted_runs(env, lambda _: None) == 0 and world.forgot == ["0a0a0a", "0b0b0b"] and world.asked == []


def test_an_open_item_on_its_branch_keeps_it_marked_deleted(env, world):
    """SVC-54."""
    world.views["p"] = {**GOOD, **OPEN}
    write(env, "0a0a0a", project="p", works_on="feature/x")
    assert records.delete_run(env, "0a0a0a") == []
    assert world.forgot == [] and records.record(env, "0a0a0a")["deleted"] is True


def test_the_sessions_project_stands_in_for_a_record_of_none(env, world):
    """SET-86: a record of no project: the session's."""
    world.views["p"] = {**GOOD, **OPEN}
    write(env, "0a0a0a", branch="feature/x")
    records.delete_run(env, "0a0a0a", project="p")
    assert world.asked == ["p"] and records.record(env, "0a0a0a")["deleted"] is True


@pytest.mark.parametrize("view", [records.NoAnswer("down"), {**GOOD, "described": False},
                                  {**GOOD, "sources": [{"plugin": "l", "source": "s", "last_call": "failed"}]}])
def test_a_view_it_cannot_trust_keeps_it(env, world, view):
    """SVC-55."""
    world.views["p"] = view
    write(env, "0a0a0a", project="p", works_on="feature/x")
    records.delete_run(env, "0a0a0a")
    assert world.forgot == [] and records.record(env, "0a0a0a")["deleted"] is True


def test_a_child_with_a_record_keeps_its_parent_without_asking_the_view(env, world):
    """SVC-56."""
    write(env, "0a0a0a", project="", works_on="")
    write(env, "0b0b0b", project="p", works_on="feature/x", parent="0a0a0a")
    records.delete_run(env, "0a0a0a")
    assert world.forgot == [] and world.asked == [] and records.record(env, "0a0a0a")["deleted"] is True


def test_a_record_that_cannot_be_read_may_be_a_childs_and_keeps_the_run_deleted(env, world, records_here):
    """SVC-56, SVC-69."""
    write(env, "0a0a0a", project="", works_on="")
    records_here(env).put(kept.RECORDS, "0b0b0b", ["damaged"])
    records.delete_run(env, "0a0a0a")
    assert world.forgot == [] and records.record(env, "0a0a0a")["deleted"] is True


def test_a_run_of_no_record_is_forgotten(env, world):
    assert records.delete_run(env, "0c0c0c") == [] and world.forgot == ["0c0c0c"]


# --- the sweep (SVC-57..SVC-62) ---------------------------------------------------------------------------

def test_the_sweep_deletes_the_kept_runs_nothing_keeps_children_first(env, world):
    """SVC-57, SVC-59: the open item's run and the live one stay; a parent goes after its last kept child."""
    world.views["p"] = {**GOOD, **OPEN}
    write(env, "0a0a0a", project="p", works_on="feature/x", deleted=True)       # open item: kept
    write(env, "0b0b0b", project="p", works_on="feature/y", deleted=True, parent="0d0d0d")
    write(env, "0c0c0c", project="p", works_on="feature/z")                     # not kept: left alone
    write(env, "0d0d0d", project="", deleted=True)                              # its child 0b0b0b goes first
    said = []
    assert records.sweep_deleted_runs(env, said.append) == 0
    assert world.forgot == ["0b0b0b", "0d0d0d"] and world.asked == ["p"]
    assert said == ["Deleted run 0b0b0b for good.", "Deleted run 0d0d0d for good."]


def test_a_live_child_keeps_its_kept_parent(env, world):
    write(env, "0d0d0d", project="", deleted=True)
    write(env, "0b0b0b", project="p", works_on="feature/y", parent="0d0d0d")
    assert records.sweep_deleted_runs(env, lambda _: None) == 0 and world.forgot == []


def test_the_sweep_deletes_none_while_a_record_that_may_be_a_childs_cannot_be_read(env, world, records_here):
    """SVC-59, SVC-69: whose child that run is only its record says; a deletion begun before is ended all the same."""
    write(env, "0a0a0a", project="", deleted=True)
    write(env, "0c0c0c", project="", deleted=True, deleting=True)
    records_here(env).put(kept.RECORDS, "0b0b0b", ["damaged"])
    said = []
    assert records.sweep_deleted_runs(env, said.append) == 0
    assert world.forgot == ["0c0c0c"] and records.record(env, "0a0a0a")["deleted"] is True
    assert [s for s in said if "0b0b0b" in s and "cannot be read" in s] and len(said) == 2
    kept.remove_run(env, "0b0b0b")
    assert records.sweep_deleted_runs(env, said.append) == 0 and world.forgot == ["0c0c0c", "0a0a0a"]


def test_a_project_it_cannot_trust_is_skipped_saying_why_and_the_next_swept(env, world):
    """SVC-58, SVC-61."""
    world.views["p"] = {**GOOD, "sources": [{"plugin": "l", "source": "s", "last_call": "failed", "error": "l broke"}]}
    write(env, "0a0a0a", project="p", works_on="feature/x", deleted=True)
    write(env, "0b0b0b", project="q", works_on="feature/x", deleted=True)
    said = []
    assert records.sweep_deleted_runs(env, said.append) == 0
    assert world.forgot == ["0b0b0b"] and any("Skipped project p" in s and "l broke" in s for s in said)


def test_no_polling_service_deletes_nothing_of_its_projects_and_exits_1(env, world):
    """SVC-61."""
    world.views["p"] = records.NoAnswer("the polling service did not answer: down")
    write(env, "0a0a0a", project="p", works_on="feature/x", deleted=True)
    said = []
    assert records.sweep_deleted_runs(env, said.append) == 1
    assert world.forgot == [] and "polling service" in said[0]


def test_a_run_resumed_meanwhile_is_not_deleted(env, world, monkeypatch):
    """SVC-60: the mark looked at right before the deletion."""
    write(env, "0a0a0a", project="p", works_on="feature/x", deleted=True)

    def refreshed(env_, project):
        records.resumed(env_, "0a0a0a")
        return GOOD
    monkeypatch.setattr(records, "refreshed", refreshed)
    assert records.sweep_deleted_runs(env, lambda _: None) == 0 and world.forgot == []


def test_a_failed_deletion_is_said_and_exits_1(env, world, monkeypatch):
    write(env, "0a0a0a", project="", deleted=True)
    monkeypatch.setattr(records, "forget", lambda env_, run_id: ["claude: it broke"])
    said = []
    assert records.sweep_deleted_runs(env, said.append) == 1 and "claude: it broke" in said[-1]


def test_a_second_sweep_while_one_runs_deletes_nothing(env, world, records_here, monkeypatch):
    """SVC-62."""
    write(env, "0a0a0a", project="", deleted=True)
    monkeypatch.setattr(records_here, "swept", True)
    said = []
    assert records.sweep_deleted_runs(env, said.append) == 0
    assert world.forgot == [] and "Another sweep" in said[0]


def test_amend_changes_a_record_in_place_and_writes_none_without_one(env):
    write(env, "111111", project="app")
    assert records.amend(env, "111111", lambda rec: rec.update(triggers=[]))
    assert records.record(env, "111111") == {"project": "app", "triggers": []}
    assert records.amend(env, "222222", lambda rec: rec.update(x=1)) is False
    assert records.record(env, "222222") is None
