"""Acceptance tests of the auto-merge (REQUIREMENTS.md, "Tests in CI": CI-24 to CI-27; SECURITY.md, "Tests in
CI": CI-28 to CI-30), through .github/workflows/auto-merge.yml as GitHub runs it: its triggers, then each
job's `if:` and steps, the scripts run for real against a stand-in for GitHub's API (github_stub.py), what
the auto-merge does being the merges that API is asked for and the log of the run. The live events, the
environment and the reviewer app's token for the merge are GitHub's: here the secrets are the test's, given
only to a job in the environment `auto-merge`, and actions/create-github-app-token answers a token the stand-in takes."""
import functools
import os
import re
import subprocess
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from acceptance.ci_tree import PAGES, PLUGIN
from acceptance.github_stub import MERGE, READ, REPO, REVIEWER, GitHub
from acceptance.test_ci_pull_request import (Event, block, condition, env_of, interpolate, jobs, mapping, run_script,
                                             scalar, steps)

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github/workflows"
SECRETS = {"AUTO_MERGE_APP_ID": "123", "AUTO_MERGE_APP_PRIVATE_KEY": "a key"}
HEAD, OTHER = "a" * 40, "c" * 40


def workflow(name="auto-merge.yml") -> str:
    path = WORKFLOWS / name
    assert path.is_file(), f"there is no .github/workflows/{name}: CI merges no pull request by itself (CI-24)"
    return path.read_text()


def code(text) -> str:
    """The workflow without its comments."""
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))


def section(lines, key) -> list:
    """The lines under `key:` ([] where it has none)."""
    keys = mapping(lines)
    return block(lines, keys[key]) if key in keys else []


def triggers(text) -> dict:
    """Each event of the workflow's `on:`, its configuration as text."""
    lines = section(code(text).splitlines(), "on")
    return {event: " ".join(line.strip() for line in section(lines, event) if line.strip()) or scalar(lines, i)
            for event, i in mapping(lines).items()}


def run_auto_merge(github, tmp_path, sha=HEAD, event="workflow_run", secrets=SECRETS, between=None):
    """One run of the workflow, started by `event` for the commit `sha`; `between` is called before each job
    but the first."""
    payload = {"repository": {"default_branch": "main", "full_name": REPO}}
    payload.update({"workflow_run": {"workflow_run": {"head_sha": sha, "head_branch": "feature", "event": "pull_request",
                                                      "conclusion": "success", "pull_requests": []}},
                    "status": {"sha": sha, "state": "success"}}[event])
    base = dict(github={"event_name": event, "repository": REPO, "token": READ, "ref": "refs/heads/main", "event": payload},
                matrix={}, env={})
    needs, log, failed, order = {}, "", False, []
    for i, (key, job) in enumerate(jobs(code(workflow())).items()):
        lines = job.splitlines()[1:]
        keys = mapping(lines)
        needed = re.findall(r"[\w-]+", scalar(lines, keys["needs"])) if "needs" in keys else []
        context = {**base, "needs": needs, "steps": {}, "secrets": {"GITHUB_TOKEN": READ}}
        if any(needs[n]["result"] != "success" for n in needed) \
                or "if" in keys and not condition(scalar(lines, keys["if"]), context):
            needs[key] = {"result": "skipped", "outputs": {}}
            continue
        if between and i:
            between()
        if "environment" in keys and scalar(lines, keys["environment"]).split("#")[0].strip() == "auto-merge":
            context["secrets"].update(secrets)
        order.append(key)
        result = "success"
        for step in steps(job):
            skeys = mapping(step)
            if "if" in skeys and not condition(scalar(step, skeys["if"]), context):
                outputs = {}
            elif "uses" in skeys:
                uses, outputs = scalar(step, skeys["uses"]), {}
                given = {k: interpolate(scalar(section(step, "with"), n), context)
                         for k, n in mapping(section(step, "with")).items()}
                if uses.startswith("actions/create-github-app-token@"):
                    assert (given.get("client-id") or given.get("app-id")) and given.get("private-key"), \
                        "the reviewer app's token is asked for without its ID or key: the step fails"
                    outputs = {"token": MERGE}
                else:
                    assert uses.startswith("actions/checkout@"), f"an action the auto-merge does not need: {uses}"
            else:
                out = tmp_path / "github_output"
                out.write_text("")
                env = {k: v for k, v in os.environ.items() if not k.startswith(("GITHUB_", "GH_"))}
                env.update(env_of(code(workflow()).splitlines(), context))
                env.update(env_of(lines, context))
                env.update(env_of(step, context))
                env.update(GITHUB_OUTPUT=str(out), GITHUB_API_URL=github.url, GITHUB_REPOSITORY=REPO,
                           GITHUB_EVENT_NAME=event)
                done = subprocess.run(["bash", "-eo", "pipefail", "-c", interpolate(run_script(step), context)],
                                      cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
                log += done.stdout + done.stderr
                outputs = dict(line.split("=", 1) for line in out.read_text().splitlines() if "=" in line)
                if done.returncode:
                    result, failed = "failure", True
                    break
            if "id" in skeys:
                context["steps"][scalar(step, skeys["id"])] = {"outputs": outputs}
        outs = section(lines, "outputs")
        needs[key] = {"result": result, "outputs": {k: interpolate(scalar(outs, n), context)
                                                    for k, n in mapping(outs).items()}}
    return SimpleNamespace(log=log, failed=failed, jobs=order)


@pytest.fixture
def github():
    stub = GitHub()
    yield stub
    stub.close()


@functools.cache
def jobs_run(draft: bool) -> dict:
    """The jobs of tests.yml by name, and how each ends in a green run of a pull request that changes a plugin's requirements alone, which leaves
    the jobs of the tests nothing to do (CI-05): `success` or `skipped`."""
    with tempfile.TemporaryDirectory() as folder:
        event = Event(Path(folder), [f"{PLUGIN}/spec/REQUIREMENTS.md"], draft=draft)
        names = {key: re.search(r"^    name: (.*)$", job, re.M)[1] for key, job in event.jobs.items()}
        return {name: "success" if event.runs(key) else "skipped" for key, name in names.items()}


def ci(github, number=1, **more):
    """The tests' run on the pull request's head (a draft's: its tests skipped, CI-11), whose title is
    the pull request's, as its author writes it."""
    pull = github.pulls[number]
    ended = more.get("conclusion", "success")
    more["jobs"] = {**{name: ended if how == "success" else how for name, how in jobs_run(pull["draft"]).items()}, **more.get("jobs", {})}
    github.run(pull["head"]["sha"], pull["title"], branch=pull["head"]["ref"],
               repo=(pull["head"]["repo"] or {"full_name": None})["full_name"], **more)


def ready(github, number=1, sha=HEAD, **more):
    """A pull request that meets every condition: approved by the reviewer app, its CI green."""
    github.pull(number, sha, **more)
    branch = github.pulls[number]["head"]["ref"]
    github.run(sha, "a commit", event="push", branch=branch)
    ci(github, number)
    github.run(sha, "a change", path="mermaid.yml", jobs=["Mermaid diagrams render"], branch=branch)
    github.review(number)


def left(github, tmp_path, *said, **more):
    """The run leaves the pull request unmerged and its log says why: each pattern of `said`."""
    done = run_auto_merge(github, tmp_path, **more)
    assert github.merged == [], f"merged all the same; the log:\n{done.log}"
    for pattern in said:
        assert re.search(pattern, done.log, re.I), f"the log does not say {pattern!r}:\n{done.log}"
    return done


# --- CI-24: a pull request that meets every condition is merged ------------------------------------------

def test_ci_24_merges_a_pull_request_that_meets_every_condition_with_a_merge_commit(github, tmp_path):
    ready(github)
    done = run_auto_merge(github, tmp_path)
    assert [n for n, _ in github.merged] == [1], done.log
    assert github.merged[0][1]["merge_method"] == "merge"
    assert github.merged[0][1]["sha"] == HEAD, "the merge does not name the head commit it was checked on"
    assert not done.failed, done.log


@pytest.mark.parametrize("event", ["workflow_run", "status"])
def test_ci_24_merges_on_each_event_that_may_bring_the_last_condition(github, tmp_path, event):
    """CI-24: a finished workflow run and a commit status each have the pull request looked at."""
    assert event in triggers(workflow()), f"the auto-merge does not run on {event}"
    ready(github)
    done = run_auto_merge(github, tmp_path, event=event)
    assert [n for n, _ in github.merged] == [1], done.log


def test_ci_24_ci_57_no_push_starts_it_nor_the_end_of_a_run_that_one_to_the_default_branch_has_started():
    """CI-24, CI-57."""
    on = triggers(workflow())
    assert "push" not in on, f"the auto-merge runs on a push: {on['push']}"
    assert "branches-ignore: [main]" in on["workflow_run"], on["workflow_run"]


def test_ci_24_what_meets_the_conditions_since_the_default_branch_moved_is_merged_when_its_ci_next_finishes(github, tmp_path):
    """CI-24: the pull request changed a file elsewhere, which the default branch has got meanwhile, so that it changes plugins/ alone now."""
    ready(github, files=["plugins/x/plugin.py", "run.sh"])
    left(github, tmp_path, r"run\.sh")
    github.files[1].pop()
    github.pulls[1]["changed_files"] = 1
    ci(github)
    done = run_auto_merge(github, tmp_path)
    assert [n for n, _ in github.merged] == [1], done.log


def test_ci_24_runs_when_the_tests_the_mermaid_check_or_a_reviews_run_finish():
    """CI-24, whichever condition comes last: the green CI, the approval (or a dismissed request for changes)."""
    started = triggers(workflow())["workflow_run"]
    names = {}
    for path in WORKFLOWS.glob("*.yml"):
        lines = code(path.read_text()).splitlines()
        names[scalar(lines, mapping(lines)["name"])] = path.name
    watched = {names[n] for n in names if re.search(rf"(?<![\w-]){re.escape(n)}(?![\w-])", started.split("types")[0])}
    assert {"tests.yml", "mermaid.yml"} <= watched
    assert "completed" in started
    on = {}
    for name in watched:
        for event, how in triggers((WORKFLOWS / name).read_text()).items():
            on[event] = on.get(event, "") + " " + how
    assert "submitted" in on.get("pull_request_review", "") and "dismissed" in on["pull_request_review"]


def test_ci_24_merges_each_pull_request_whose_head_is_the_commit(github, tmp_path):
    """CI-24: one commit may be the head of several pull requests; each is judged by itself."""
    ready(github, 1)
    github.pull(2, HEAD, base="integration")
    ci(github, 2)
    github.review(2)
    ci(github, 1)
    done = run_auto_merge(github, tmp_path)
    assert [n for n, _ in github.merged] == [1], done.log


def test_ci_24_does_not_merge_a_head_pushed_after_the_check(github, tmp_path):
    ready(github)

    def pushed():
        github.pulls[1]["head"]["sha"] = OTHER
        return None
    github.refuse[1] = pushed
    done = left(github, tmp_path, "Head branch was modified")
    assert github.writes and not done.failed


def test_ci_24_checks_the_conditions_again_in_the_run_that_merges(github, tmp_path):
    """CI-24: a request for changes that comes in while the auto-merge runs holds the merge off."""
    ready(github)
    left(github, tmp_path, between=lambda: github.review(1, "someone", "CHANGES_REQUESTED"))


def test_ci_24_two_runs_at_once_merge_once_and_neither_fails(github, tmp_path):
    ready(github)

    def other_run_merged():
        github.pulls[1]["state"] = "closed"
        return None
    github.refuse[1] = other_run_merged
    done = run_auto_merge(github, tmp_path)
    assert github.merged == [] and not done.failed, done.log


@pytest.mark.parametrize("change, said", [
    ({"draft": True}, "draft"), ({"base": "integration"}, "integration")], ids=["a draft", "another base"])
def test_ci_24_leaves_a_draft_and_a_pull_request_into_another_branch(github, tmp_path, change, said):
    ready(github, **change)
    left(github, tmp_path, said)


def test_ci_24_leaves_a_pull_request_with_no_approval(github, tmp_path):
    ready(github)
    github.reviews[1].clear()
    left(github, tmp_path, "approv")


def test_ci_24_leaves_one_whose_other_reviewer_requests_changes(github, tmp_path):
    """CI-24: anyone's latest review counts, whatever their access; a comment after it changes nothing."""
    ready(github)
    github.review(1, "a-stranger", "CHANGES_REQUESTED", sha=OTHER)
    github.review(1, "a-stranger", "COMMENTED")
    left(github, tmp_path, "changes.*a-stranger|a-stranger.*changes")


@pytest.mark.parametrize("later", ["APPROVED", "DISMISSED"])
def test_ci_24_a_request_for_changes_that_is_withdrawn_holds_nothing_off(github, tmp_path, later):
    ready(github)
    if later == "APPROVED":
        github.review(1, "someone", "CHANGES_REQUESTED")
    github.review(1, "someone", later)
    done = run_auto_merge(github, tmp_path)
    assert [n for n, _ in github.merged] == [1], done.log


# --- CI-25: only files under plugins/ and web/ ---------------------------------------------------------------

@pytest.mark.parametrize("files", [
    ["plugins/x/plugin.py", "plugins/y/tests/unit/test_y.py"], [f"{PAGES}/src/App.tsx", f"{PAGES}/package-lock.json"], ["plugins/x/web/X.tsx", f"{PAGES}/src/App.tsx"],
    ["plugins/x/spec/SECURITY.md", "plugins/x/spec/models/x/x.smt2"], [f"{PAGES}/spec/SECURITY.md", f"{PAGES}/spec/REQUIREMENTS.md"],
    ["plugins/x/tests/acceptance/ci.json"],
], ids=["plugins/", "web/", "both", "a plugin's security requirements", "the pages' security requirements", "how a plugin's tests are shared out"])
def test_ci_25_merges_a_pull_request_of_plugins_and_web_their_spec_folders_included(github, tmp_path, files):
    ready(github, files=files)
    done = run_auto_merge(github, tmp_path)
    assert [n for n, _ in github.merged] == [1], done.log


@pytest.mark.parametrize("path", ["README.md", "agents/an-agent/agent.json", "plugins", PAGES, "pluginsx/a", "webx/a", "web.md", "src/plugins/a", "drivers/a-driver/a",
                                  "spec/REQUIREMENTS.md", "src/services/a/spec/SECURITY.md", ".github/workflows/tests.yml", "Plugins/a", "Web/a"])
def test_ci_25_leaves_a_pull_request_that_changes_a_file_elsewhere(github, tmp_path, path):
    ready(github, files=["plugins/x/plugin.py", f"{PAGES}/src/App.tsx", path])
    left(github, tmp_path, re.escape(path))


@pytest.mark.parametrize("old, new", [("src/a.py", "plugins/x/a.py"), ("plugins/x/a.py", "src/a.py"), ("src/a.py", f"{PAGES}/a.py")])
def test_ci_25_a_renamed_file_counts_with_both_its_paths(github, tmp_path, old, new):
    ready(github, files=[{"filename": new, "previous_filename": old, "status": "renamed"}])
    left(github, tmp_path, "src/a.py")


@pytest.mark.parametrize("old", ["plugins/y/b", f"{PAGES}/b"])
def test_ci_25_a_file_renamed_within_the_two_is_merged(github, tmp_path, old):
    ready(github, files=[{"filename": "plugins/x/b", "previous_filename": old, "status": "renamed"}])
    done = run_auto_merge(github, tmp_path)
    assert [n for n, _ in github.merged] == [1], done.log


def test_ci_25_leaves_a_pull_request_that_changes_no_file(github, tmp_path):
    ready(github, files=[])
    left(github, tmp_path, r"no file|0 files")


def test_ci_25_reads_every_page_of_the_files(github, tmp_path):
    ready(github, files=[f"plugins/x/{i}" for i in range(250)] + ["run.sh"])
    left(github, tmp_path, r"run\.sh")


def test_ci_25_merges_a_pull_request_of_several_pages_of_plugin_files(github, tmp_path):
    ready(github, files=[f"plugins/x/{i}" for i in range(250)])
    done = run_auto_merge(github, tmp_path)
    assert [n for n, _ in github.merged] == [1], done.log


@pytest.mark.parametrize("count, claimed", [(3000, 3000), (3001, 3001), (2, 3)])
def test_ci_25_leaves_a_pull_request_whose_list_of_files_is_not_complete(github, tmp_path, count, claimed):
    """CI-25: GitHub lists 3000 files at most; and the list must hold as many as the pull request says."""
    ready(github, files=[f"plugins/x/{i}" for i in range(count)], changed_files=claimed)
    left(github, tmp_path, "complete")


# --- CI-26: its CI is green --------------------------------------------------------------------------------

def test_ci_26_leaves_a_pull_request_whose_tests_have_not_run(github, tmp_path):
    """CI-26: a push's green run is not the tests CI-05 names."""
    github.pull(1, HEAD)
    github.run(HEAD, "a commit", event="push")
    github.review(1)
    left(github, tmp_path, "tests")


def test_ci_26_a_run_as_a_draft_is_not_the_tests(github, tmp_path):
    """CI-26: a draft's run (CI-11) is green and ran none; marked ready since, its own has not started yet."""
    github.pull(1, HEAD, draft=True)
    ci(github)
    github.pull(1, HEAD)
    github.review(1)
    left(github, tmp_path, "tests")


def test_ci_26_a_check_another_workflow_makes_up_is_not_the_tests(github, tmp_path):
    """CI-26: any workflow of the repository may write a check on the commit, into any run's suite."""
    github.pull(1, HEAD, draft=True)
    ci(github)
    for name in (n for n, how in jobs_run(False).items() if how != jobs_run(True)[n]):
        github.check(HEAD, name, "success", suite=github.runs[-1]["check_suite_id"])
    github.pull(1, HEAD)
    github.review(1)
    left(github, tmp_path, "tests")


FORGED = "#1 into main: x"  # a title that claims to be another run's


@pytest.mark.parametrize("event", ["base_ref_changed", "automatic_base_change_succeeded"])
@pytest.mark.parametrize("started", ["before", "after"])
def test_ci_26_a_run_into_another_base_is_not_the_tests_once_the_base_is_changed(github, tmp_path, event, started):
    """CI-26: the tests ran into another branch (what they change against it, by whatever tests.yml it holds), then the base
    was changed to main, whatever the pull request's title says; a run GitHub starts only after the change may
    still be an earlier event's."""
    github.pull(1, HEAD, base="integration", title=FORGED)
    if started == "before":
        ci(github)
    github.retarget(1, event=event)
    if started == "after":
        ci(github)
    github.review(1)
    left(github, tmp_path, "base")


def test_ci_26_a_base_changed_away_and_back_does_not_make_the_runs_between_its_tests(github, tmp_path):
    github.pull(1, OTHER)
    github.retarget(1, "integration")
    github.pull(1, HEAD, base="integration", title=FORGED)
    ci(github)
    github.retarget(1)
    github.review(1)
    left(github, tmp_path, "base")


def test_ci_26_a_commit_forced_back_onto_the_branch_brings_no_earlier_run_with_it(github, tmp_path):
    github.pull(1, HEAD, base="integration")
    ci(github)
    github.retarget(1)
    for sha in (OTHER, HEAD):
        at, time = github.now()
        github.activity.append({"id": at, "ref": "refs/heads/feature-1", "after": sha, "timestamp": time})
    github.review(1)
    left(github, tmp_path, "base")


def test_ci_26_a_commit_pushed_after_the_base_was_changed_has_its_own_tests(github, tmp_path):
    github.pull(1, OTHER, base="integration")
    ci(github)
    github.retarget(1)
    ready(github)
    done = run_auto_merge(github, tmp_path)
    assert [n for n, _ in github.merged] == [1], done.log


def test_ci_26_leaves_it_where_the_push_of_its_commit_is_not_on_record(github, tmp_path):
    github.pull(1, OTHER, base="integration")
    github.retarget(1)
    ready(github)
    github.activity.clear()
    left(github, tmp_path, "base")


FORK = {"full_name": "x/r", "default_branch": "main", "fork": True, "id": 2}


def beside(github, where, **more):
    """#13, a second pull request on #1's head commit: from another branch, from a fork (whose branch is named
    as #1's), or from #1's own branch into another base."""
    github.pull(13, HEAD, title=FORGED, base="integration",
                branch="feature-13" if where == "another branch" else "feature-1", **more)
    if where == "a fork":
        github.pulls[13]["head"]["repo"] = FORK


@pytest.mark.parametrize("where", ["another branch", "a fork", "the same branch"])
def test_ci_26_another_pull_requests_run_on_the_same_commit_does_not_hide_its_failed_tests(github, tmp_path, where):
    """CI-26: #1's tests failed; #13's on the same commit are newer, passed, and titled as #1's."""
    github.pull(1, HEAD)
    ci(github, conclusion="failure")
    github.review(1)
    beside(github, where)
    ci(github, 13)
    left(github, tmp_path, r"#1: left unmerged:\n.*(the tests|#13)")


@pytest.mark.parametrize("where", ["another branch", "a fork", "the same branch"])
def test_ci_26_another_pull_requests_run_on_the_same_commit_is_not_its_tests(github, tmp_path, where):
    github.pull(1, HEAD)
    github.review(1)
    beside(github, where)
    ci(github, 13)
    left(github, tmp_path, r"#1: left unmerged:\n.*(the tests|#13)")


@pytest.mark.parametrize("where", ["another branch", "a fork", "the same branch"])
def test_ci_26_another_pull_requests_skipped_check_does_not_hide_its_failed_one(github, tmp_path, where):
    """CI-26: #1's Mermaid check failed, then a draft #13 on the same commit has it skipped."""
    ready(github)
    github.run(HEAD, "a change", path="mermaid.yml", jobs=["Mermaid diagrams render"], conclusion="failure")
    beside(github, where, draft=True)
    pull = github.pulls[13]["head"]
    github.run(HEAD, FORGED, path="mermaid.yml", jobs=["Mermaid diagrams render"], conclusion="skipped",
               branch=pull["ref"], repo=pull["repo"]["full_name"])
    left(github, tmp_path, "#1: left")


@pytest.mark.parametrize("sha, merged", [(OTHER, True), (HEAD, False)], ids=["an older commit", "the same commit"])
def test_ci_26_a_closed_pull_request_of_the_same_branch_holds_it_off_only_on_the_same_commit(github, tmp_path, sha, merged):
    github.pull(13, sha, branch="feature-1", base="integration")
    github.close_pull(13)
    ready(github)
    done = run_auto_merge(github, tmp_path)
    assert bool(github.merged) == merged, done.log
    assert merged or "#13" in done.log, done.log


@pytest.mark.parametrize("conclusion", ["failure", "cancelled", "timed_out", "action_required", "startup_failure"])
def test_ci_26_leaves_a_pull_request_with_a_failed_check(github, tmp_path, conclusion):
    ready(github)
    github.check(HEAD, "an app's check", conclusion, app="other")
    left(github, tmp_path, "an app's check")


def test_ci_26_leaves_a_pull_request_with_an_unfinished_check(github, tmp_path):
    ready(github)
    github.check(HEAD, "an app's check", None, app="other")
    left(github, tmp_path, "an app's check")


def test_ci_26_a_push_runs_failure_counts_though_the_pull_requests_check_of_that_name_passed(github, tmp_path):
    github.pull(1, HEAD)
    github.run(HEAD, "a commit", event="push", conclusion="failure")
    ci(github)
    github.review(1)
    left(github, tmp_path, "Unit tests")


def test_ci_26_leaves_a_pull_request_with_a_run_whose_next_jobs_have_no_check_yet(github, tmp_path):
    """CI-26: between two jobs of a run every check there is has finished, the run has not."""
    ready(github)
    github.run(HEAD, "a commit", event="push", status="in_progress", jobs={"What changed": "success"})
    left(github, tmp_path, "unfinished|not finished|has not")


def test_ci_26_leaves_a_pull_request_whose_run_failed_before_any_job(github, tmp_path):
    ready(github)
    github.run(HEAD, "a commit", path="other.yml", event="push", conclusion="startup_failure", jobs=())
    left(github, tmp_path, "startup_failure")


@pytest.mark.parametrize("state", ["pending", "failure", "error"])
def test_ci_26_leaves_a_pull_request_with_a_commit_status_that_is_not_success(github, tmp_path, state):
    ready(github)
    github.statuses.append({"sha": HEAD, "context": "deploy/preview", "state": state})
    left(github, tmp_path, "deploy/preview")


def test_ci_26_each_check_counts_by_its_latest_run_and_a_skipped_one_passes(github, tmp_path):
    github.pull(1, HEAD)
    ci(github, conclusion="cancelled")
    ci(github, jobs={"Unit tests": "success", "Core": "skipped", "Another": "neutral"})
    github.check(HEAD, "an app's check", "failure", app="other")
    github.check(HEAD, "an app's check", "success", app="other")
    github.statuses.append({"sha": HEAD, "context": "deploy/preview", "state": "success"})
    github.review(1)
    done = run_auto_merge(github, tmp_path)
    assert [n for n, _ in github.merged] == [1], done.log


def test_ci_26_leaves_a_pull_request_whose_latest_tests_failed(github, tmp_path):
    ready(github)
    ci(github, conclusion="failure")
    left(github, tmp_path, "tests")


@pytest.mark.parametrize("conclusion", [None, "failure", "cancelled"])
def test_ci_26_leaves_out_the_auto_merges_own_checks(github, tmp_path, conclusion):
    """CI-26: the run a review starts on the pull request's commit is the auto-merge's own."""
    ready(github)
    [own] = [p.name for p in WORKFLOWS.glob("*.yml") if "pull_request_review" in triggers(p.read_text())] or [None]
    assert own, "no workflow runs on a review"
    github.run(HEAD, "a change", path=own, event="pull_request_review", conclusion=conclusion,
               status="completed" if conclusion else "in_progress", jobs=["its job"])
    done = run_auto_merge(github, tmp_path)
    assert [n for n, _ in github.merged] == [1], done.log


def test_ci_26_reads_every_page_of_the_checks(github, tmp_path):
    ready(github)
    github.check(HEAD, "the oldest check", "failure", app="other")
    github.checks.insert(0, github.checks.pop())
    for i in range(130):
        github.check(HEAD, f"check {i}", app="other")
    left(github, tmp_path, "the oldest check")


@pytest.mark.parametrize("key", ["check_runs", "workflow_runs"])
def test_ci_26_leaves_a_pull_request_whose_checks_are_not_all_listed(github, tmp_path, key):
    ready(github)
    github.short = key
    left(github, tmp_path, "complete")


# --- CI-27: what is not merged is left to a person ----------------------------------------------------------

def test_ci_27_names_each_condition_not_met(github, tmp_path):
    ready(github, files=["run.sh"], draft=True, base="integration")
    github.reviews[1].clear()
    github.review(1, "someone", "CHANGES_REQUESTED")
    github.check(HEAD, "an app's check", "failure", app="other")
    done = left(github, tmp_path, "#1", "draft", "integration", r"run\.sh", "approv", "someone", "an app's check")
    assert not done.failed, done.log


@pytest.mark.parametrize("status, message", [
    (405, "Pull Request has merge conflicts"),
    (405, "At least 1 approving review is required by reviewers with write access."),
    (403, "Resource not accessible by integration"),
    (422, "Validation Failed")])
def test_ci_27_names_githubs_reason_where_it_refuses_the_merge(github, tmp_path, status, message):
    """CI-27: a merge conflict and the branch protection among them; the run is not failed for it."""
    ready(github)
    github.refuse[1] = (status, message)
    done = left(github, tmp_path, "#1", re.escape(message))
    assert len(github.writes) == 1, f"it tried another way round the refusal: {github.writes}"
    assert not done.failed, done.log


def test_ci_27_a_refused_pull_request_does_not_hold_up_another(github, tmp_path):
    """CI-27: two of the same head commit, which one run looks at."""
    ready(github, 1)
    github.pull(2, HEAD)
    ci(github, 2)
    ci(github, 1)
    github.review(2)
    github.refuse[1] = (405, "Pull Request has merge conflicts")
    done = run_auto_merge(github, tmp_path)
    assert [n for n, _ in github.merged] == [2], done.log


@pytest.mark.parametrize("missing", [["AUTO_MERGE_APP_ID"], ["AUTO_MERGE_APP_PRIVATE_KEY"], list(SECRETS)],
                         ids=["no ID", "no key", "neither"])
def test_ci_27_without_the_secrets_of_the_merge_merges_nothing_and_names_them(github, tmp_path, missing):
    ready(github)
    done = left(github, tmp_path, *missing, secrets={k: v for k, v in SECRETS.items() if k not in missing})
    assert not done.failed, done.log
    assert github.writes == []


@pytest.mark.parametrize("path", ["/files", "/reviews", "/check-runs", "/status", "/actions/runs", "/jobs", "/events",
                                  "/activity"])
def test_ci_27_merges_nothing_where_github_does_not_answer(github, tmp_path, path):
    ready(github)
    github.fail = path + "$"
    left(github, tmp_path, "502")


# --- CI-28: whose approval counts ---------------------------------------------------------------------------

@pytest.mark.parametrize("access, merged", [("admin", True), ("write", True), ("read", False), ("none", False)])
def test_ci_28_a_persons_approval_counts_only_with_write_access(github, tmp_path, access, merged):
    ready(github)
    github.reviews[1].clear()
    github.review(1, "a-person")
    github.permissions["a-person"] = access
    done = run_auto_merge(github, tmp_path)
    assert bool(github.merged) == merged, done.log
    assert merged or re.search("approv", done.log), done.log


@pytest.mark.parametrize("login, kind", [("github-actions[bot]", "Bot"), ("agent-sandbox-app[bot]", "Bot"),
                                         ("agent-sandbox-reviewer-app", "User")])
def test_ci_28_no_other_apps_approval_counts_nor_a_user_of_the_apps_name(github, tmp_path, login, kind):
    ready(github)
    github.reviews[1].clear()
    github.review(1, login, kind=kind)
    if kind == "Bot":
        github.permissions[login] = github.permissions[login.replace("[", "%5B").replace("]", "%5D")] = "write"
    left(github, tmp_path, "approv")


def test_ci_28_an_approval_of_an_older_commit_does_not_count(github, tmp_path):
    ready(github)
    github.reviews[1].clear()
    github.review(1, sha=OTHER)
    left(github, tmp_path, "approv")


@pytest.mark.parametrize("event", ["base_ref_changed", "automatic_base_change_succeeded"])
def test_ci_28_an_approval_given_before_the_base_was_changed_lapses(github, tmp_path, event):
    """CI-28: its reviewer never saw what the pull request changes against the new base, whether a person
    changed it or GitHub did (the old base merged and deleted)."""
    ready(github, base="integration")
    github.retarget(1, event=event)
    left(github, tmp_path, "no approval")


def test_ci_24_a_request_for_changes_made_before_the_base_was_changed_still_holds_it_off(github, tmp_path):
    github.pull(1, OTHER, base="integration")
    github.review(1, "someone", "CHANGES_REQUESTED")
    github.retarget(1)
    ready(github)
    left(github, tmp_path, "someone")


def test_ci_28_an_approval_given_after_the_base_was_changed_counts(github, tmp_path):
    github.pull(1, OTHER, base="integration")
    github.review(1)
    github.retarget(1)
    ready(github)
    done = run_auto_merge(github, tmp_path)
    assert [n for n, _ in github.merged] == [1], done.log


@pytest.mark.parametrize("later", ["DISMISSED", "CHANGES_REQUESTED"])
def test_ci_28_only_an_authors_latest_review_counts(github, tmp_path, later):
    ready(github)
    github.review(1, REVIEWER, later)
    left(github, tmp_path, "approv")


def test_ci_28_a_comment_after_the_approval_leaves_it_standing(github, tmp_path):
    ready(github)
    github.review(1, REVIEWER, "COMMENTED")
    done = run_auto_merge(github, tmp_path)
    assert [n for n, _ in github.merged] == [1], done.log


def test_ci_28_reads_every_page_of_the_reviews(github, tmp_path):
    ready(github)
    for _ in range(120):
        github.review(1, "a-stranger", "COMMENTED")
    github.review(1, REVIEWER, "CHANGES_REQUESTED")
    left(github, tmp_path, "approv")


# --- CI-29: no fork -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("repo", [FORK, None],
                         ids=["a fork", "a deleted fork"])
def test_ci_29_leaves_a_pull_request_from_a_fork(github, tmp_path, repo):
    ready(github)
    github.pulls[1]["head"]["repo"] = repo
    github.review(1, "an-admin")
    github.permissions["an-admin"] = "admin"
    left(github, tmp_path, "fork|another repository")


# --- CI-30: the default branch's code, and nothing of the pull request's ------------------------------------

def test_ci_30_the_auto_merge_runs_only_on_events_that_take_the_default_branchs_workflow():
    """CI-30: `workflow_run` and `status` run the default branch's workflow; a push would run the pushed branch's."""
    on = triggers(workflow())
    assert set(on) <= {"workflow_run", "status", "schedule"}, on


def test_ci_30_the_auto_merge_checks_out_the_default_branch_alone_and_pastes_no_event_data_into_a_script():
    text = code(workflow())
    for key, job in jobs(text).items():
        for step in steps(job):
            keys = mapping(step)
            if "uses" in keys and scalar(step, keys["uses"]).startswith("actions/checkout@"):
                given = section(step, "with")
                at = mapping(given)
                assert "repository" not in at, step
                assert "ref" in at and scalar(given, at["ref"]) in ("main", "${{ github.event.repository.default_branch }}"), step
                assert "persist-credentials" in at and scalar(given, at["persist-credentials"]) == "false", step
            assert "${{" not in run_script(step), f"{key}: an expression in a script: {run_script(step)}"
            assert not re.search(r"\bgit (fetch|clone|checkout)|gh pr checkout|download-artifact", "\n".join(step)), step


def test_ci_30_only_the_merging_job_has_the_secrets_and_no_job_a_built_in_token_that_can_write():
    text = code(workflow())
    assert "secrets." not in text[:text.index("\njobs:")]
    for key, job in jobs(text).items():
        lines = job.splitlines()[1:]
        keys = mapping(lines)
        given = re.search(r"^( *)permissions:(.*(?:\n\1 +.*)*)", "\n".join(lines), re.M)
        assert given is None or "write" not in given[2], f"{key} has a token that can write"
        if "secrets." in job:
            assert "environment" in keys and scalar(lines, keys["environment"]) == "auto-merge", key
    assert re.search(r"^permissions: \{\}$", text, re.M), "a job without permissions of its own gets the default ones"
    [asked] = [section(step, "with") for job in jobs(text).values() for step in steps(job)
               if any("actions/create-github-app-token@" in line for line in step)]
    granted = {k: scalar(asked, i) for k, i in mapping(asked).items() if k.startswith("permission-")}
    assert granted == {"permission-contents": "write"}, "the merging token has more than the merge needs"


def test_ci_30_what_a_review_starts_on_the_pull_requests_ref_has_no_token_and_no_secret():
    found = [p for p in WORKFLOWS.glob("*.yml") if "pull_request_review" in triggers(p.read_text())]
    assert found, "no workflow runs on a review"
    for path in found:
        text = code(path.read_text())
        assert re.search(r"^permissions: \{\}$", text, re.M), path
        assert not re.search(r"secrets|environment:|uses:|\$\{\{", text), path
