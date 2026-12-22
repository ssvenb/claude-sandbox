"""plugins/github: its events functions on `pulls` and `branch-ci` (GH-34..GH-41), what `pulls` returns
for them (GH-35) and `branch-ci`'s one request (GH-41), run in-process on results as the sources return
them."""
import json
import types

import pytest
from support.harness import REPO, load

H1, H2 = "1" * 40, "2" * 40


@pytest.fixture
def plugin():
    return load("plugins/github/plugin.py")


def pr(number, head=H1, *, status=None, draft=False, reviews=(), fork=False, merged=False):
    """A pull request's run item as `pulls` returns it."""
    item = {"ref": f"#{number}", "url": f"u{number}", "sha": head, "number": number, "head_branch": f"fix/{number}",
            "fork": fork, "draft": draft, "reviews": [{"id": i, "login": who, "state": st} for i, who, st in reviews]}
    if status:
        item.update(status=status, status_text={"ok": "CI: 1 checks passed", "fail": "CI: 1 of 1 checks failed"}.get(status, "CI: running"))
    if merged:
        item = {k: item[k] for k in ("ref", "url", "sha", "number", "head_branch", "fork")} | {"merged": True, "status": "done"}
    return item


def pulls(*items):
    return {"run_items": list(items)}


def keys(events):
    return sorted((e["name"], e["branch"], e["fields"].get("number")) for e in events)


def test_the_manifest_declares_the_forge_operations_and_each_sources_events():
    """GH-26, GH-34 (PLG-68)."""
    m = json.loads((REPO / "plugins/github/plugin.json").read_text())
    assert set(m["operations"]) == {"forge.create-branch", "forge.merge"}
    assert m["operations"]["forge.merge"]["takes"] == {"number": "integer", "base": "string"}
    assert len(m["events"]["pulls"]) == 9 and m["events"]["branch-ci"] == ["github.branch.ci-passed", "github.branch.ci-failed"]


def test_from_no_pull_requests_the_events_are_those_of_the_pull_requests_as_they_are(plugin):
    """GH-36..GH-40 (previous: no pull request); a fork's none, a running CI none."""
    now = pulls(pr(3, status="ok", reviews=[(9, "rita", "APPROVED")]), pr(4, status="fail", draft=True, reviews=[(8, "carl", "COMMENTED")]),
                pr(5, status="pending"), pr(6, status="ok", fork=True), pr(9, merged=True))
    events = plugin.pull_events(pulls(), now)
    assert keys(events) == sorted([
        ("github.pr.ci-passed", "fix/3", 3), ("github.pr.ci-failed", "fix/4", 4), ("github.pr.pushed", "fix/3", 3),
        ("github.pr.pushed", "fix/4", 4), ("github.pr.pushed", "fix/5", 5), ("github.pr.ready", "fix/3", 3),
        ("github.pr.ready", "fix/5", 5), ("github.pr.draft", "fix/4", 4), ("github.pr.approved", "fix/3", 3),
        ("github.pr.commented", "fix/4", 4), ("github.pr.merged", "fix/9", 9)])
    by = {(e["name"], e["fields"]["number"]): e["fields"] for e in events}
    assert by[("github.pr.ci-passed", 3)] == {"number": 3, "url": "u3", "head": H1, "status": "CI: 1 checks passed"}
    assert by[("github.pr.approved", 3)] == {"number": 3, "url": "u3", "head": H1, "reviewer": "rita"}
    assert by[("github.pr.merged", 9)] == {"number": 9, "url": "u9", "head": H1}


def test_a_later_result_gives_the_events_of_what_changed_alone(plugin):
    """GH-36..GH-40: nothing changed, nothing; a push, a review, ready, draft, a CI result, a merge."""
    before = pulls(pr(3, status="ok", reviews=[(9, "rita", "APPROVED")]), pr(4, status="fail", draft=True), pr(5, status="pending"))
    assert plugin.pull_events(before, before) == []
    after = pulls(pr(3, H2, status="pending", reviews=[(9, "rita", "APPROVED"), (10, "rita", "CHANGES_REQUESTED")]),
                  pr(4, status="fail"), pr(5, status="pending", draft=True))
    events = plugin.pull_events(before, after)
    assert keys(events) == sorted([("github.pr.pushed", "fix/3", 3), ("github.pr.changes-requested", "fix/3", 3),
                                   ("github.pr.ready", "fix/4", 4), ("github.pr.draft", "fix/5", 5)])
    failed = pulls(pr(3, H2, status="fail"), pr(4, status="fail"), pr(5, status="pending", draft=True))
    assert keys(plugin.pull_events(after, failed)) == [("github.pr.ci-failed", "fix/3", 3)]
    merged = pulls(pr(3, H2, merged=True), pr(4, status="fail"), pr(5, status="pending", draft=True))
    assert keys(plugin.pull_events(failed, merged)) == [("github.pr.merged", "fix/3", 3)]
    assert plugin.pull_events(merged, merged) == []  # merged already: once


def test_a_pending_or_dismissed_review_gives_no_event_and_what_is_no_pull_request_is_left_out(plugin):
    now = pulls(pr(3, reviews=[(1, "x", "PENDING"), (2, "y", "DISMISSED")]), {"title": "no number"}, pr(7, head=None))
    assert keys(plugin.pull_events(pulls(), now)) == [("github.pr.pushed", "fix/3", 3), ("github.pr.ready", "fix/3", 3)]


def run(id_, branch, sha, status="completed", conclusion="success"):
    return {"id": id_, "head_branch": branch, "head_sha": sha, "status": status,
            "conclusion": conclusion if status == "completed" else None, "html_url": f"r{id_}"}


def test_each_branchs_latest_commit_whose_runs_all_finished_gives_its_ci_event(plugin):
    """GH-41: passed where none failed (skipped among them), failed where any did, with the failed run's
    url, else the latest run's; a commit whose runs run gives none, nor one finished before already."""
    runs = {"workflow_runs": [run(20, "a", "a1"), run(19, "a", "a1"), run(18, "b", "b1"), run(17, "b", "b1", conclusion="failure"),
                              run(16, "c", "c1", conclusion="cancelled"), run(15, "s", "s1", conclusion="skipped"),
                              run(14, "r", "r1", status="in_progress"), run(10, "a", "a0", conclusion="failure")]}
    events = plugin.branch_events({"workflow_runs": []}, runs)
    assert [(e["name"], e["branch"], e["fields"]) for e in events] == [
        ("github.branch.ci-passed", "a", {"branch": "a", "head": "a1", "url": "r20"}),
        ("github.branch.ci-failed", "b", {"branch": "b", "head": "b1", "url": "r17"}),
        ("github.branch.ci-failed", "c", {"branch": "c", "head": "c1", "url": "r16"}),
        ("github.branch.ci-passed", "s", {"branch": "s", "head": "s1", "url": "r15"})]
    assert plugin.branch_events(runs, runs) == []
    done = {"workflow_runs": [run(14, "r", "r1"), *runs["workflow_runs"]]}
    done["workflow_runs"] = [r for r in done["workflow_runs"] if not (r["id"] == 14 and r["status"] != "completed")]
    assert [(e["name"], e["branch"]) for e in plugin.branch_events(runs, done)] == [("github.branch.ci-passed", "r")]
    newer = {"workflow_runs": [run(21, "a", "a2", status="queued"), *done["workflow_runs"]]}
    assert plugin.branch_events(done, newer) == []
    failed = {"workflow_runs": [run(21, "a", "a2", conclusion="timed_out"), *done["workflow_runs"]]}
    assert [(e["name"], e["fields"]["head"], e["fields"]["url"]) for e in plugin.branch_events(newer, failed)] == [
        ("github.branch.ci-failed", "a2", "r21")]


def test_branch_ci_returns_the_runs_it_read_in_one_request_without_a_forks(plugin, monkeypatch):
    """GH-41: the runs' fields its events function takes; a fork's run is no branch of the repo's."""
    asked = []
    github = types.SimpleNamespace(GitHubError=Exception, runs=lambda *a: asked.append(a) or [
        {**run(2, "a", "a1"), "head_repository": {"full_name": "o/r"}, "extra": 1},
        {**run(1, "a", "f1"), "head_repository": {"full_name": "fork/r"}}])

    class Project:
        def __init__(self, view, note):
            self.token, self.slug, self.github, self.api, self.view = "t", ("o", "r"), github, "api", view
        ask = plugin.Project.ask
    monkeypatch.setattr(plugin, "Project", Project)
    assert plugin.branch_ci(types.SimpleNamespace(note=lambda t: None)) == {"workflow_runs": [run(2, "a", "a1")]}
    assert asked == [("api", "t", "o", "r")]


def test_a_failed_request_between_two_good_results_replays_nothing(plugin):
    """POLL-41, GH-25: a source's failed request ({}: no token, a GitHub error) is no previous result, so
    the good result after it gives no events; nor does the failed one itself."""
    good = pulls(pr(3, status="ok", reviews=[(9, "rita", "CHANGES_REQUESTED")]), pr(9, merged=True))
    assert plugin.pull_events(good, {}) == [] and plugin.pull_events({}, good) == []
    runs = {"workflow_runs": [run(20, "a", "a1")]}
    assert plugin.branch_events(runs, {}) == [] and plugin.branch_events({}, runs) == []
