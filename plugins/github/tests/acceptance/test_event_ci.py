"""Acceptance tests of REQUIREMENTS.md's Plugins › github: which CI the events count (GH-35, GH-36, GH-41):
of GitHub Actions the runs a `push` or a `pull_request` event started, no other; for a pull request the
checks of other apps and the commit statuses too. The normal CI status (GH-14) counts every check still.

Each source in its job worker as the polling service runs it (hub.py's Worker), against the stand-in GitHub,
and its events function on two of its results, one after the other. What the event CI status is called in the
result is the plugin's own: the tests see it by the events it gives."""
import pytest
from support.harness import load

_hub = load("plugins/github/tests/acceptance/hub.py")
PULLS, RUNS, GRAPHQL = _hub.PULLS, _hub.RUNS, _hub.GRAPHQL
check, commit_status, good, item = _hub.check, _hub.commit_status, _hub.good, _hub.item
only_asked_whether, shown = _hub.only_asked_whether, _hub.shown
H1, H2 = "1" * 40, "2" * 40
PASSED, FAILED = "ci-passed", "ci-failed"
# Events that start runs which do not count.
OTHERS = ["pull_request_target", "merge_group", "dynamic", "schedule", "workflow_dispatch", "workflow_run",
          "pull_request_review", "status"]


class Source:
    """A source's worker, polled: `.poll()` its next result's CI events against the one before
    ([(ci-passed or ci-failed, branch, head)], sorted), `.fields` those events' fields by branch, `.result`
    the result. Each poll is 5 minutes after the last, so `pulls` asks in full (GH-43)."""

    def __init__(self, worker, name):
        self.w = worker(name)
        self.result = good(self.w)

    def poll(self, after=302) -> list:
        self.w.ahead += after
        before, self.result = self.result, good(self.w)
        found = [e for e in self.w.events(before, self.result) if ".ci-" in e["name"]]
        self.fields = {e["branch"]: e["fields"] for e in found}
        return sorted((e["name"].rsplit(".", 1)[1], e["branch"], e["fields"]["head"]) for e in found)


# --- pulls: GH-35, GH-36 ------------------------------------------------------------------------------------

def test_GH_36_a_reviews_run_beside_green_tests_gives_no_further_passed(hub, worker):
    """GH-36 (GH-35): #3's tests passed; a review's short run starts, then finishes: no event at either."""
    hub.pr(3, H1, ci=[check("pull_request")])
    pulls = Source(worker, "pulls")
    hub.ci(3, [check("pull_request"), check("pull_request_review", None)])
    assert pulls.poll() == [], "an event came as the review's run started"
    assert item(pulls.result, 3)["status"] == "pending", "GH-14: the normal CI status counts the review's run"
    hub.ci(3, [check("pull_request"), check("pull_request_review")])
    assert pulls.poll() == [], "an event came as the review's run finished"


def test_GH_36_a_reviews_run_before_the_tests_have_finished_gives_no_event_and_the_tests_give_one(hub, worker):
    """GH-36 (GH-35): on #3's new commit a review's run has passed before the tests are there, then while
    they run (there also a failed one): no event; the tests pass: one ci-passed."""
    hub.pr(3, H1, ci=[check("pull_request")])
    pulls = Source(worker, "pulls")
    hub.pr(3, H2, ci=[check("pull_request_review")])
    assert pulls.poll() == [], "the review's run alone gave the commit's CI event"
    hub.ci(3, [check("pull_request_review"), check("pull_request", None)])
    assert pulls.poll() == [], "an event came while the tests run"
    hub.ci(3, [check("pull_request_review"), check("pull_request_review", "FAILURE"), check("pull_request", None)])
    assert pulls.poll() == [], "a review's failed run gave an event while the tests run"
    hub.ci(3, [check("pull_request_review"), check("pull_request_review", "FAILURE"), check("pull_request")])
    assert pulls.poll() == [(PASSED, "fix/3", H2)]


def test_GH_35_GH_36_a_failed_run_that_does_not_count_gives_no_failed_but_a_failing_ci_status(hub, worker):
    """GH-35, GH-36, GH-14: one pull request for each event that does not count, its tests passed; a run that
    event started fails on each: no event, and each one's normal CI status is failing."""
    for n, _ in enumerate(OTHERS, 1):
        hub.pr(n, f"{n:040x}", ci=[check("push")])
    pulls = Source(worker, "pulls")
    for n, event in enumerate(OTHERS, 1):
        hub.ci(n, [check("push"), check(event, "FAILURE")])
    got = pulls.poll()
    assert {e: item(pulls.result, n)["status"] for n, e in enumerate(OTHERS, 1)} == dict.fromkeys(OTHERS, "fail"), \
        "GH-14: the normal CI status counts every check"
    assert got == [], {f"fix/{n}": e for n, e in enumerate(OTHERS, 1)}


@pytest.mark.parametrize("conclusion, status", [("SUCCESS", "ok"), ("FAILURE", "fail")])
def test_GH_35_GH_36_where_only_runs_that_do_not_count_exist_there_is_no_event(hub, worker, conclusion, status):
    """GH-35 ("none where that leaves neither checks nor statuses"), GH-36: new pull requests, each with one
    finished run alone, started by an event that does not count: no CI event, a normal CI status (GH-14)."""
    pulls = Source(worker, "pulls")
    for n, event in enumerate(OTHERS, 1):
        hub.pr(n, f"{n:040x}", ci=[check(event, conclusion)])
    got = pulls.poll()
    assert {item(pulls.result, n)["status"] for n, _ in enumerate(OTHERS, 1)} == {status}, "GH-14"
    assert got == [], {f"fix/{n}": e for n, e in enumerate(OTHERS, 1)}


COUNTED = {
    "push": lambda said: check("push", said),
    "pull_request": lambda said: check("pull_request", said),
    "another app's check": lambda said: check(None, said),
    "a commit status": lambda said: commit_status(said or "PENDING"),
}


@pytest.mark.parametrize("kind", COUNTED)
def test_GH_35_GH_36_what_counts_decides_beside_a_failed_run_that_does_not(hub, worker, kind):
    """GH-35, GH-36: on #3 and #4 a review's run failed, and what counts (a push's or a pull request's run, a
    check of another app, a commit status) still runs, alone: it passes on #3, fails on #4: ci-passed and
    ci-failed."""
    of, review = COUNTED[kind], check("pull_request_review", "FAILURE")
    hub.pr(3, H1, ci=[of(None), review])
    hub.pr(4, H2, ci=[of(None), review])
    pulls = Source(worker, "pulls")
    hub.ci(3, [of("SUCCESS"), review])
    hub.ci(4, [of("FAILURE"), review])
    assert pulls.poll() == [(FAILED, "fix/4", H2), (PASSED, "fix/3", H1)]


def test_GH_35_GH_36_the_events_status_is_the_text_of_what_counts_alone(hub, worker):
    """GH-35 ("with that status's own text"), GH-36: #3 and #5 have the checks of #4 and #6 and one more run
    each that does not count, failed on #3, passed on #5: their events' `status` is that of #4 and #6."""
    pulls = Source(worker, "pulls")
    green, red = [check("push"), check(None)], [check("push", "FAILURE"), commit_status("SUCCESS")]
    hub.pr(3, "3" * 40, ci=[*green, check("workflow_run", "FAILURE")])
    hub.pr(4, "4" * 40, ci=green)
    hub.pr(5, "5" * 40, ci=[*red, check("workflow_run")])
    hub.pr(6, "6" * 40, ci=red)
    assert pulls.poll() == [(FAILED, "fix/5", "5" * 40), (FAILED, "fix/6", "6" * 40),
                            (PASSED, "fix/3", "3" * 40), (PASSED, "fix/4", "4" * 40)]
    said = {branch: fields["status"] for branch, fields in pulls.fields.items()}
    assert said["fix/4"] and said["fix/3"] == said["fix/4"] and said["fix/6"] and said["fix/5"] == said["fix/6"], said


def test_GH_35_GH_42_GH_43_pulls_tells_the_runs_apart_without_a_further_request(hub, worker):
    """GH-35, GH-42, GH-43: a review's run on #3, its tests green, finishes: the runs' list changed, so
    `pulls` asks for the two lists and once in full, nothing more, and gives no event; nothing changed since:
    the two lists alone."""
    tests = hub.run(20, "fix/3", H1, event="pull_request")
    hub.pr(3, H1, ci=[check("pull_request"), check("pull_request_review", None)])
    hub.runs = [hub.run(21, "fix/3", H1, status="in_progress", event="pull_request_review"), tests]
    pulls = Source(worker, "pulls")
    assert sorted(r.path for r in pulls.w.log) == sorted([PULLS, RUNS, GRAPHQL]), shown(pulls.w.log)
    hub.ci(3, [check("pull_request"), check("pull_request_review")])
    hub.runs = [hub.run(21, "fix/3", H1, event="pull_request_review"), tests]
    got = pulls.poll(after=10)
    assert sorted(r.path for r in pulls.w.log) == sorted([PULLS, RUNS, GRAPHQL]), shown(pulls.w.log)
    assert got == [], "the review's run gave an event"
    assert pulls.poll(after=10) == []
    only_asked_whether(pulls.w, PULLS, RUNS)


# --- branch-ci: GH-41 ---------------------------------------------------------------------------------------

def run_url(id_):
    return f"https://github.com/o/app/actions/runs/{id_}"


def test_GH_41_further_runs_that_do_not_count_on_a_finished_commit_give_no_second_event(hub, worker):
    """GH-41, GH-44: main's push run finishes: ci-passed; then twice a `workflow_run` run starts and finishes
    on that commit, the second failing: no event. Each call asks GitHub once, and returns every run."""
    hub.runs = [hub.run(10, "main", H1, status="in_progress")]
    branches = Source(worker, "branch-ci")
    done = [hub.run(10, "main", H1)]
    hub.runs = done
    assert branches.poll() == [(PASSED, "main", H1)]
    for id_, conclusion in ((11, "success"), (12, "failure")):
        for status in ("in_progress", "completed"):
            hub.runs = [hub.run(id_, "main", H1, status=status, conclusion=conclusion, event="workflow_run"), *done]
            assert branches.poll() == [], f"run {id_}, {status}, gave an event"
            assert [r.path for r in branches.w.log] == [RUNS], shown(branches.w.log)
            assert [r["id"] for r in branches.result["workflow_runs"]] == [r["id"] for r in hub.runs]
        done = hub.runs


@pytest.mark.parametrize("conclusion", ["success", "failure"])
def test_GH_41_a_branch_with_only_runs_that_do_not_count_gives_no_event(hub, worker, conclusion):
    """GH-41: one branch for each event that does not count, its commit's one run started by it: the run
    finishes, passed or failed: no event."""
    def runs(status):
        return [hub.run(n, f"b/{event}", f"{n:040x}", status=status, conclusion=conclusion, event=event)
                for n, event in enumerate(OTHERS, 1)]
    hub.runs = runs("in_progress")
    branches = Source(worker, "branch-ci")
    hub.runs = runs("completed")
    assert branches.poll() == []


def test_GH_41_a_newer_commit_with_only_runs_that_do_not_count_leaves_the_commit_before_it_the_latest(hub, worker):
    """GH-41 ("latest head commit with counted runs"): main's commit H1 is tested while H2, newer, has a
    scheduled run alone, finished: nothing of H2; H1's push run finishes: ci-passed of H1; H2 gets a push
    run, finished: ci-passed of H2 (the result before had no counted run of it)."""
    running = hub.run(10, "main", H1, status="in_progress")
    hub.runs = [running]
    branches = Source(worker, "branch-ci")
    scheduled = hub.run(11, "main", H2, event="schedule")
    hub.runs = [scheduled, running]
    assert branches.poll() == [], "a commit whose only runs do not count gave an event"
    hub.runs = [scheduled, hub.run(10, "main", H1)]
    assert branches.poll() == [(PASSED, "main", H1)]
    assert branches.fields["main"]["url"] == run_url(10)
    hub.runs = [hub.run(12, "main", H2), *hub.runs]
    assert branches.poll() == [(PASSED, "main", H2)]
    assert branches.fields["main"]["url"] == run_url(12)


def test_GH_41_the_counted_runs_alone_decide_the_event_and_its_url(hub, worker):
    """GH-41: on each branch two counted runs, a push's and a pull request's, finish, beside a newer run that
    does not count: on a/ok both pass, the other failed: ci-passed, the `url` the latest counted run's; on
    b/bad the pull request's run, the older, fails, the other failed too: ci-failed, the `url` the failed
    counted run's; on c/going both pass while the other still runs: ci-passed at once."""
    h3 = "3" * 40

    def runs(status):
        return [hub.run(33, "c/going", h3, status="in_progress", event="workflow_run"),
                hub.run(32, "c/going", h3, status=status), hub.run(31, "c/going", h3, status=status, event="pull_request"),
                hub.run(23, "b/bad", H2, conclusion="failure", event="workflow_run"),
                hub.run(22, "b/bad", H2, status=status),
                hub.run(21, "b/bad", H2, status=status, conclusion="failure", event="pull_request"),
                hub.run(13, "a/ok", H1, conclusion="failure", event="workflow_run"),
                hub.run(12, "a/ok", H1, status=status), hub.run(11, "a/ok", H1, status=status, event="pull_request")]
    hub.runs = runs("in_progress")
    branches = Source(worker, "branch-ci")
    hub.runs = runs("completed")
    assert branches.poll() == [(FAILED, "b/bad", H2), (PASSED, "a/ok", H1), (PASSED, "c/going", h3)]
    assert {b: f["url"] for b, f in branches.fields.items()} == {"a/ok": run_url(12), "b/bad": run_url(21), "c/going": run_url(32)}
