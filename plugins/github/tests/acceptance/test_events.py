"""Acceptance tests of event triggers for sessions, part 1, the github plugin's side: REQUIREMENTS.md ›
Plugins › github (GH-18, GH-26, GH-34..GH-41).

The manifest (plugin.json) as the sandbox reads it, in the shape the user agreed to:

    "operations": {"<name>": {"takes": {"<field>": "<type>"}, "answers": {"<field>": "<type>"}}}
    "events":     {"<source>": ["<event name>", …]}

(types JSON's names; each field's type as PLG-55 gave it, else as the github plugin's code takes it:
`number` an integer). What `register(api)` registers is read by handing it an api that records each
call (PLG-14). The events, the whole way: project app (group work, repo o/app, the github plugin enabled
for the group, its groupTokens minting the view's token: conftest's `forge`) on HOME's polling service, a
subscriber of the project (the driver interface's client, `subscribe`) getting what the github plugin's
events functions emit, and GitHub a stand-in (conftest's RestGitHub) that answers, besides its REST calls,
GitHub's GraphQL for the project's pull requests (`open` and `merged`, as the plugin's query names them:
each node with GitHub's fields, its reviews among them as `reviews` and `latestReviews`; its REST
/pulls/{n}/reviews too), issues and branches, and its REST list of the repo's workflow runs
(GET /repos/o/app/actions/runs: `workflow_runs`, newest first)."""
import importlib.util
import json
import time

import pytest
from support.harness import REPO, load

_hub = load("plugins/github/tests/acceptance/hub.py")
PROJECT, FAILURE, RUNNING, baseline, until = _hub.PROJECT, _hub.FAILURE, _hub.RUNNING, _hub.baseline, _hub.until
keys = _hub.keys
REPO_URL = "https://github.com/o/app"
PR_EVENTS = {"github.pr.ci-passed", "github.pr.ci-failed", "github.pr.pushed", "github.pr.ready", "github.pr.draft",
             "github.pr.approved", "github.pr.changes-requested", "github.pr.commented", "github.pr.merged"}
BRANCH_EVENTS = {"github.branch.ci-passed", "github.branch.ci-failed"}
FORGE = {"forge.create-branch": {"takes": {"name": "string"}, "answers": {"created": "boolean", "message": "string"}},
         "forge.merge": {"takes": {"number": "integer", "base": "string"},
                         "answers": {"merge_commit": "string", "message": "string"}}}


def manifest() -> dict:
    return json.loads((REPO / "plugins/github/plugin.json").read_text())


# --- GH-26, GH-34: the manifest -------------------------------------------------------------------------

def test_GH_26_PLG_68_the_manifest_declares_the_forge_operations_with_what_they_take_and_answer():
    """GH-26, PLG-68: plugin.json's `operations` declares forge.create-branch taking {name} and answering
    {created: boolean, message: string}, and forge.merge taking {number, base} and answering
    {merge_commit: string, message: string}."""
    assert manifest().get("operations") == FORGE, manifest().get("operations")


def test_GH_34_PLG_68_the_manifest_declares_the_events_of_pulls_and_of_branch_ci():
    """GH-34, PLG-68: plugin.json's `events` declares for `pulls` the nine github.pr.* events and for
    `branch-ci` github.branch.ci-passed and github.branch.ci-failed, and nothing else."""
    events = manifest().get("events")
    assert isinstance(events, dict) and set(events) == {"pulls", "branch-ci"}, events
    assert all(isinstance(v, list) for v in events.values()), events
    assert set(events["pulls"]) == PR_EVENTS and len(events["pulls"]) == len(PR_EVENTS), events["pulls"]
    assert set(events["branch-ci"]) == BRANCH_EVENTS and len(events["branch-ci"]) == 2, events["branch-ci"]


class Recorder:
    """An api for `register(api)` that records each call: [(method, args, kwargs)]."""

    def __init__(self):
        self.calls = []

    def __getattr__(self, method):
        def record(*args, **kwargs):
            self.calls.append((method, args, kwargs))
            return args[-1] if args else None
        return record

    def of(self, method):
        return [(a, k) for m, a, k in self.calls if m == method]


@pytest.fixture
def registered():
    spec = importlib.util.spec_from_file_location("github_plugin_registered", REPO / "plugins/github/plugin.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    api = Recorder()
    module.register(api)
    return api


def test_GH_34_PLG_69_register_attaches_an_events_function_to_pulls_and_to_branch_ci(registered):
    """GH-34, PLG-69: the github plugin's register(api) calls api.events for `pulls` and for `branch-ci`,
    each with a function."""
    attached = {a[0]: a[1] if len(a) > 1 else k.get("fn") for a, k in registered.of("events") if a}
    assert set(attached) == {"pulls", "branch-ci"}, f"api.events called for: {sorted(attached)}"
    assert all(callable(fn) for fn in attached.values()), attached


def test_GH_18_pulls_and_branch_ci_are_polled_every_10_s_issues_and_branches_every_60_s(registered):
    """GH-18 (GH-41): the sources' intervals as register(api) registers them (api.source)."""
    def seconds(a, k):
        return a[1] if len(a) > 1 else k.get("seconds")
    intervals = {a[0]: seconds(a, k) for a, k in registered.of("source") if a}
    assert intervals == {"pulls": 10, "branch-ci": 10, "issues": 60, "branches": 60}, intervals


# --- the events, the whole way -------------------------------------------------------------------------------

H1, H2, H4, H5, H6, H9 = ("1" * 40, "2" * 40, "4" * 40, "5" * 40, "6" * 40, "9" * 40)


def url(n):
    return f"https://github.com/o/app/pull/{n}"


def test_POLL_41_GH_36_GH_41_the_first_result_is_a_baseline_and_gives_no_event(hub):
    """POLL-41 (GH-36..GH-41): pull requests and finished workflow runs already there when the project is
    first polled give no event: that poll has no previous result, so no events function is called."""
    hub.pr(3, H1, reviews=[(98765, "rita", "APPROVED")])
    hub.pr(4, H4, draft=True, ci=FAILURE)
    hub.runs = [hub.run(20, "a/ok", "a1" * 20)]
    stream = hub.stream()
    baseline(hub)
    time.sleep(5)
    assert stream.events() == [], f"POLL-41: the first poll's results gave events: {stream.events()}"


def test_GH_36_GH_37_GH_38_GH_39_GH_40_pull_requests_new_since_the_last_result_give_the_events_of_their_state(hub):
    """GH-36..GH-40 (POLL-41: a first poll with no pull request, then they appear): #3 open, ready, CI passing, approved by rita;
    #4 a draft, CI failing, commented on by carl; #5 open, CI running; #6 a fork's; #9 merged. The
    subscriber gets, each on the pull request's head branch: ci-passed #3, ci-failed #4 (their
    `status` the CI's status text), pushed #3 #4 #5, ready #3 #5, draft #4, approved #3 (reviewer rita),
    commented #4 (reviewer carl), merged #9; nothing of #6, and no CI event of #5."""
    stream = hub.stream()  # before they appear: a poll between the two would tell nobody of them
    baseline(hub)  # no pull request yet
    hub.pr(3, H1, reviews=[(98765, "rita", "APPROVED")])
    hub.pr(4, H4, draft=True, ci=FAILURE, reviews=[(98766, "carl", "COMMENTED")])
    hub.pr(5, H5, ci=RUNNING)
    hub.pr(6, H6, fork=True, reviews=[(98767, "fred", "APPROVED")])
    hub.pr(9, H9, merged=True)
    hub.refresh()
    got = stream.take(11)
    assert keys(got) == sorted([
        ("github.pr.ci-passed", "fix/3", 3), ("github.pr.ci-failed", "fix/4", 4),
        ("github.pr.pushed", "fix/3", 3), ("github.pr.pushed", "fix/4", 4), ("github.pr.pushed", "fix/5", 5),
        ("github.pr.ready", "fix/3", 3), ("github.pr.ready", "fix/5", 5), ("github.pr.draft", "fix/4", 4),
        ("github.pr.approved", "fix/3", 3), ("github.pr.commented", "fix/4", 4), ("github.pr.merged", "fix/9", 9),
    ]), got
    by = {(e["name"], e["fields"].get("number")): e["fields"] for e in got}
    heads = {3: H1, 4: H4, 5: H5, 9: H9}
    for (name, number), fields in by.items():
        assert fields.get("url") == url(number) and fields.get("head") == heads[number], (name, fields)
    assert by[("github.pr.approved", 3)].get("reviewer") == "rita", by[("github.pr.approved", 3)]
    assert by[("github.pr.commented", 4)].get("reviewer") == "carl", by[("github.pr.commented", 4)]
    for name, number, word in (("github.pr.ci-passed", 3, "passed"), ("github.pr.ci-failed", 4, "failed")):
        status = by[(name, number)].get("status")
        assert isinstance(status, str) and word in status, f"GH-36: {name}'s status is no CI status text: {status!r}"


def test_GH_36_GH_37_GH_38_GH_39_GH_40_a_later_result_gives_the_events_of_what_changed_alone(hub):
    """GH-36..GH-40: after the first result (a baseline, POLL-41), nothing changed gives none; then #3 pushed (head
    H2, CI running) and changes requested by rita, #4 made ready, #5 made a draft: pushed #3,
    changes-requested #3, ready #4, draft #5 (no CI event of #3: its CI runs); then #3's CI fails on H2:
    ci-failed #3; then #3 merged: merged #3."""
    hub.pr(3, H1, reviews=[(98765, "rita", "APPROVED")])
    hub.pr(4, H4, draft=True, ci=FAILURE)
    hub.pr(5, H5, ci=RUNNING)
    stream = hub.stream()
    baseline(hub)  # POLL-41: the first result, a baseline
    stream.take(0, quiet=2)  # whatever came of it, left aside
    hub.refresh()
    time.sleep(3)
    assert stream.take(0, quiet=2) == [], "events came of a result that changed nothing"
    hub.pr(3, H2, ci=RUNNING, reviews=[(98765, "rita", "APPROVED"), (98770, "rita", "CHANGES_REQUESTED")])
    hub.pr(4, H4, ci=FAILURE)
    hub.pr(5, H5, draft=True, ci=RUNNING)
    hub.refresh()
    got = stream.take(4)
    assert keys(got) == sorted([("github.pr.pushed", "fix/3", 3), ("github.pr.changes-requested", "fix/3", 3),
                                ("github.pr.ready", "fix/4", 4), ("github.pr.draft", "fix/5", 5)]), got
    [changes] = [e for e in got if e["name"] == "github.pr.changes-requested"]
    assert changes["fields"].get("reviewer") == "rita" and changes["fields"].get("head") == H2, changes
    hub.pr(3, H2, ci=FAILURE, reviews=[(98765, "rita", "APPROVED"), (98770, "rita", "CHANGES_REQUESTED")])
    hub.refresh()
    got = stream.take(1)
    assert keys(got) == [("github.pr.ci-failed", "fix/3", 3)], got
    assert got[0]["fields"].get("head") == H2, got
    hub.pr(3, H2, ci=FAILURE, merged=True, reviews=[(98765, "rita", "APPROVED"), (98770, "rita", "CHANGES_REQUESTED")])
    hub.refresh()
    got = stream.take(1)
    assert keys(got) == [("github.pr.merged", "fix/3", 3)], got
    assert got[0]["fields"].get("url") == url(3) and got[0]["fields"].get("head") == H2, got


def test_GH_35_PLG_23_the_pulls_data_carries_each_pull_requests_head_ci_and_reviews(hub):
    """GH-35 (PLG-23: the view keeps what a source returns): the project's view, after `pulls` answered,
    carries #3's number, URL, head branch, head commit, its being a draft, its CI status and text, and its
    review: its id (98765), its reviewer (rita) and that it requests changes."""
    from interfaces.driver.host import views
    hub.pr(3, H1, draft=True, ci=FAILURE, reviews=[(98765, "rita", "CHANGES_REQUESTED")])
    c = views.connect()
    view = until(lambda: (v := c.refresh(PROJECT)) and H1 in json.dumps(v) and v, timeout=30)
    assert view, f"#3 is not in the view: {c.get(PROJECT)}"
    dumped = json.dumps(view)
    for what, value in (("number", "3"), ("URL", url(3)), ("head branch", "fix/3"), ("head commit", H1),
                        ("review id", "98765"), ("reviewer", "rita")):
        assert value in dumped, f"GH-35: the pulls data carries no {what} ({value}): {dumped[:3000]}"
    assert "changes" in dumped.lower() and "requested" in dumped.lower(), \
        f"GH-35: the review's state (requests changes) is not carried: {dumped[:3000]}"


def test_GH_41_branch_ci_gives_each_branchs_finished_ci_on_its_latest_commit(hub):
    """GH-41 (POLL-41: a first poll with no runs, then they appear): the workflow runs, newest first: on a/ok its latest commit's
    two runs succeeded (an older commit's failed); on b/bad one of its latest commit's runs failed; one
    branch per further failing conclusion (cancelled, timed out, action required, startup failure); on
    s/skip one skipped; on r/run one still runs. Each finished branch gets its event, whether or not it
    has a pull request (none here), with `branch`, `head` and `url` (a failed run's where one failed,
    else the latest run's); r/run none."""
    a1, a0, b1 = "a1" * 20, "a0" * 20, "b1" * 20
    stream = hub.stream()  # before they appear: a poll between the two would tell nobody of them
    baseline(hub)  # no workflow run yet
    hub.runs = [
        hub.run(20, "a/ok", a1), hub.run(19, "a/ok", a1),
        hub.run(18, "b/bad", b1), hub.run(17, "b/bad", b1, conclusion="failure"),
        hub.run(16, "c/cancelled", "c1" * 20, conclusion="cancelled"),
        hub.run(15, "t/timed", "d1" * 20, conclusion="timed_out"),
        hub.run(14, "x/required", "e1" * 20, conclusion="action_required"),
        hub.run(13, "y/startup", "f1" * 20, conclusion="startup_failure"),
        hub.run(12, "s/skip", "ab" * 20, conclusion="skipped"),
        hub.run(11, "r/run", "cd" * 20, status="in_progress"),
        hub.run(10, "a/ok", a0, conclusion="failure"),
    ]
    hub.refresh()
    got = [e for e in stream.take(7) if e["name"].startswith("github.branch.")]
    by = {e["branch"]: e for e in got}
    assert sorted((e["branch"], e["name"]) for e in got) == sorted([
        ("a/ok", "github.branch.ci-passed"), ("b/bad", "github.branch.ci-failed"),
        ("c/cancelled", "github.branch.ci-failed"), ("t/timed", "github.branch.ci-failed"),
        ("x/required", "github.branch.ci-failed"), ("y/startup", "github.branch.ci-failed"),
        ("s/skip", "github.branch.ci-passed")]), got
    assert by["a/ok"]["fields"] == {**by["a/ok"]["fields"], "branch": "a/ok", "head": a1,
                                    "url": "https://github.com/o/app/actions/runs/20"}, by["a/ok"]
    assert by["b/bad"]["fields"] == {**by["b/bad"]["fields"], "branch": "b/bad", "head": b1,
                                     "url": "https://github.com/o/app/actions/runs/17"}, by["b/bad"]


def test_GH_41_branch_ci_gives_an_event_once_a_commits_runs_have_all_finished(hub):
    """GH-41: r/run's run still runs: nothing; it finishes with success: ci-passed on r/run (once: a
    later result that changed nothing gives none); a new commit on r/run, queued: nothing; it is
    cancelled: ci-failed on r/run, its head that commit and its url that run's. Each call of branch-ci
    reads the runs in at most one request, the list of the repo's workflow runs (GH-44: test_polling.py)."""
    r1, r2 = "cd" * 20, "ef" * 20
    hub.runs = [hub.run(11, "r/run", r1, status="in_progress")]
    stream = hub.stream()
    hub.refresh()
    time.sleep(5)
    assert [e for e in stream.events() if e["name"].startswith("github.branch.")] == [], stream.events()
    hub.runs = [hub.run(11, "r/run", r1)]
    hub.refresh()
    got = stream.take(1)
    assert [(e["name"], e["branch"], e["fields"].get("head")) for e in got] == [("github.branch.ci-passed", "r/run", r1)], got
    hub.refresh()
    time.sleep(3)
    assert stream.take(0, quiet=2) == [], "branch-ci gave an event again for what did not change"
    hub.runs = [hub.run(12, "r/run", r2, status="queued"), hub.run(11, "r/run", r1)]
    hub.refresh()
    time.sleep(5)
    assert stream.take(0, quiet=1) == [], "branch-ci gave an event for a commit whose runs have not finished"
    hub.runs = [hub.run(12, "r/run", r2, conclusion="cancelled"), hub.run(11, "r/run", r1)]
    hub.refresh()
    got = stream.take(1)
    assert [(e["name"], e["branch"], e["fields"].get("head"), e["fields"].get("url")) for e in got] == [
        ("github.branch.ci-failed", "r/run", r2, "https://github.com/o/app/actions/runs/12")], got
    actions = [r for r in hub.github.requests if "/actions/" in r[1]]
    assert actions and {r[1] for r in actions} == {"/repos/o/app/actions/runs"}, \
        f"GH-41: branch-ci asked GitHub more than the runs' list: {sorted({r[1] for r in actions})}"
