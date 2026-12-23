"""Acceptance tests of REQUIREMENTS.md's Plugins › github: what the plugin's sources ask GitHub, and when
(GH-41..GH-44), call by call: each source in its job worker (POLL-10) as the polling service runs it
(hub.py's Worker), whose clock the test moves, against the stand-in GitHub, which says each request it got
and its answer. A rate limit and any other error:
test_rate_limit.py; the same on the polling service: test_polling_service.py."""
import pytest
from support.harness import load

_hub = load("plugins/github/tests/acceptance/hub.py")
shown, PULLS, RUNS, GRAPHQL = _hub.shown, _hub.PULLS, _hub.RUNS, _hub.GRAPHQL
SUCCESS, FAILURE, RUNNING = _hub.SUCCESS, _hub.FAILURE, _hub.RUNNING
good, item, only_asked_whether, world = _hub.good, _hub.item, _hub.only_asked_whether, _hub.world
H1, H2 = "1" * 40, "2" * 40


# --- pulls: GH-42, GH-43 ------------------------------------------------------------------------------------

def test_GH_42_where_nothing_changed_pulls_asks_whether_the_two_lists_changed_alone_and_gives_its_result_again(hub, worker):
    """GH-42: after a full request, each further call within 5 minutes asks for the two lists in one
    conditional request each, both answered 304, asks nothing more, and returns the same result."""
    world(hub)
    w = worker("pulls")
    first = good(w)
    assert item(first, 3) and w.asked(GRAPHQL), shown(w.log)
    for ahead in (10, 20, 290):
        w.ahead = ahead
        assert good(w) == first
        only_asked_whether(w, PULLS, RUNS)


def test_GH_42_the_lists_are_the_50_pull_requests_updated_last_in_any_state_and_the_100_latest_runs(hub, worker):
    """GH-42: of 60 pull requests, open, merged and closed, the 50 updated last (the oldest of all the
    very last), and of 120 workflow runs the 100 latest."""
    for n in range(60, 0, -1):
        hub.pr(n, f"{n:040x}", merged=n % 3 == 1, closed=n % 3 == 2)
    hub.runs = [hub.run(n, f"b/{n}", f"{n:040x}") for n in range(120, 0, -1)]
    w = worker("pulls")
    good(w)
    w.ahead = 10
    good(w)
    only_asked_whether(w, PULLS, RUNS)
    assert [p["number"] for p in w.asked(PULLS)[0].out] == list(range(1, 51))
    assert [r["id"] for r in w.asked(RUNS)[0].out["workflow_runs"]] == list(range(120, 20, -1))


def finish(hub):
    """#3's CI fails: its workflow run ends; the pull request's own `updated_at` stays."""
    hub.ci(3, FAILURE)
    hub.runs = [hub.run(20, "fix/3", H1, conclusion="failure")]


CHANGES = {
    "a push": (lambda hub: hub.pr(3, H2, ci=RUNNING), lambda r: item(r, 3)["sha"] == H2),
    "a new pull request": (lambda hub: hub.pr(6, H2), lambda r: item(r, 6)),
    "a merge": (lambda hub: hub.pr(3, H1, merged=True), lambda r: item(r, 3).get("merged")),
    "closed": (lambda hub: hub.pr(3, H1, closed=True), lambda r: item(r, 3) is None),
    "a workflow run alone": (finish, lambda r: item(r, 3)["status"] == "fail"),
}


@pytest.mark.parametrize("change", CHANGES)
def test_GH_43_where_either_list_changed_pulls_asks_in_full_and_gives_the_new_result(hub, worker, change):
    """GH-43 (GH-42): nothing changed: no full request; one of the lists did: a full one, and its result;
    then nothing changed since: none again, and that result."""
    world(hub)
    make, shows = CHANGES[change]
    w = worker("pulls")
    first = good(w)
    w.ahead = 10
    assert good(w) == first
    only_asked_whether(w, PULLS, RUNS)
    make(hub)
    w.ahead = 20
    new = good(w)
    assert len(w.asked(GRAPHQL)) == 1 and shows(new), f"{shown(w.log)}: {new}"
    w.ahead = 30
    assert good(w) == new
    only_asked_whether(w, PULLS, RUNS)


def test_GH_43_after_5_minutes_pulls_asks_in_full_though_neither_list_changed(hub, worker):
    """GH-42, GH-43: a check that no list shows (a commit status) fails: not seen before 5 minutes have
    passed since the last full request, seen once they have; the 5 minutes count from that request on
    again, also from one a changed list made, and not from a call that asked for the lists alone."""
    world(hub)
    w = worker("pulls")
    first = good(w)
    hub.ci(3, FAILURE)
    w.ahead = 290
    assert good(w) == first
    only_asked_whether(w, PULLS, RUNS)
    w.ahead = 302
    second = good(w)
    assert w.asked(GRAPHQL) and item(second, 3)["status"] == "fail", shown(w.log)
    w.ahead = 302 + 200
    hub.pr(6, H2)
    third = good(w)
    assert w.asked(GRAPHQL) and item(third, 6), shown(w.log)
    hub.ci(3, SUCCESS)
    w.ahead = 302 + 200 + 290
    assert good(w) == third
    only_asked_whether(w, PULLS, RUNS)
    w.ahead = 302 + 200 + 302
    assert item(good(w), 3)["status"] == "ok" and w.asked(GRAPHQL), shown(w.log)


def test_GH_43_a_new_job_worker_asks_in_full(hub, worker):
    """GH-43: a job worker without an earlier result asks in full, though another one just did, whose own
    next call does not."""
    world(hub)
    w = worker("pulls")
    first = good(w)
    good(w)
    only_asked_whether(w, PULLS, RUNS)
    new = worker("pulls")
    assert good(new) == first and new.asked(GRAPHQL), shown(new.log)


@pytest.mark.parametrize("first", [True, False], ids=["first-full-request", "a-later-one"])
@pytest.mark.parametrize("after", [(PULLS, RUNS), (GRAPHQL,)], ids=["between-lists-and-full", "as-the-full-is-answered"])
@pytest.mark.parametrize("change", ["a push", "a workflow run alone"])
def test_GH_42_a_change_made_while_pulls_asks_is_not_missed_on_the_next_call(hub, worker, change, after, first):
    """GH-42 ("from what GitHub answered right before that full request"), GH-43: a change made once the
    two lists were answered, before or just as the full request is, is in the next call's result, which
    asks in full; the call after that does not."""
    world(hub)
    make, shows = CHANGES[change]
    w = worker("pulls")
    if not first:
        good(w)
        hub.pr(6, H2)
        w.ahead = 10
    hub.then(after, lambda: make(hub))
    good(w)
    assert w.asked(GRAPHQL) and w.asked(PULLS) and w.asked(RUNS), \
        f"GH-42: the lists were not asked for with the full request: {shown(w.log)}"
    w.ahead = 20
    new = good(w)
    assert shows(new) and w.asked(GRAPHQL), f"the change was missed: {shown(w.log)}: {new}"
    w.ahead = 30
    assert good(w) == new
    only_asked_whether(w, PULLS, RUNS)


@pytest.mark.parametrize("why", ["a list changed", "5 minutes passed"])
def test_GH_43_a_full_request_github_failed_is_made_again_on_the_next_call(hub, worker, why):
    """GH-42, GH-43 ("with an answer"), GH-25: the full request is answered 502: that call fails, and the
    next one asks in full again."""
    world(hub)
    w = worker("pulls")
    good(w)
    if why == "a list changed":
        hub.pr(3, H2)
        w.ahead = 10
    else:
        hub.ci(3, FAILURE)
        w.ahead = 302
    hub.reply = lambda method, path, body: (502, {"message": "Server Error"}) if path == GRAPHQL else None
    result, error = w.call()
    assert error and w.asked(GRAPHQL), f"GH-25: the call did not fail: {result}"
    hub.reply = None
    w.ahead += 10
    new = good(w)
    assert w.asked(GRAPHQL), f"the full request was not made again: {shown(w.log)}"
    assert item(new, 3)["sha"] == H2 if why == "a list changed" else item(new, 3)["status"] == "fail"


# --- branch-ci: GH-44, GH-41 --------------------------------------------------------------------------------

def test_GH_44_GH_41_branch_ci_asks_conditionally_at_most_once_a_call_and_gives_its_result_again(hub, worker):
    """GH-44, GH-41: the first call reads the runs; each later one asks once, conditionally: told 304
    (an hour later too), it returns the earlier result, which gives no event; the runs changed, the new
    one, which gives its events once; an error between them loses none."""
    hub.runs = [hub.run(20, "a", H1, status="in_progress")]
    w = worker("branch-ci")
    first = good(w)
    assert [r["id"] for r in first["workflow_runs"]] == [20] and [r.path for r in w.log] == [RUNS], shown(w.log)
    for ahead in (10, 3600):
        w.ahead = ahead
        assert good(w) == first
        only_asked_whether(w, RUNS)
        assert w.events(first, first) == []
    hub.runs = [hub.run(20, "a", H1)]
    hub.reply = lambda method, path, body: (502, {"message": "Server Error"})
    result, error = w.call()
    assert error and len(w.log) == 1, f"GH-25: the call did not fail: {result}"
    hub.reply = None
    new = good(w)
    assert len(w.log) == 1 and w.log[0].asked and w.log[0].status == 200, shown(w.log)
    assert [(e["name"], e["branch"], e["fields"]["head"]) for e in w.events(first, new)] == [("github.branch.ci-passed", "a", H1)]
    again = good(w)
    only_asked_whether(w, RUNS)
    assert again == new and w.events(new, again) == []
