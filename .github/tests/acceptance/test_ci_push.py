"""Acceptance tests of what CI runs on a push (.github/spec/REQUIREMENTS.md, "Tests in CI": CI-03, CI-06, CI-08 to CI-10, CI-17, CI-18), through
the "What changed" job's push step of .github/workflows/tests.yml as CI runs it: its script, and the .github/ci.py it calls, in a small
repository of stand-in components (ci_tree.py) whose branch makes the push's changes; what the step writes to
GITHUB_OUTPUT is what the push's jobs run (test_ci_pull_request.py runs the jobs). A push to the default branch runs none of it (CI-57):
test_ci_default_branch.py. A stand-in `gh` on PATH answers any question to GitHub's API
about the open pull requests (none, unless a test names them); what a push changes (CI-06) depends on none of them. CI-06's tests push to a bare
repository of their own, as GitHub holds it, and run the step in a clone of it, as CI's checkout makes it."""
import json
import os
import re
import subprocess
from pathlib import Path

import pytest

import ci_tree as tree
from ci_registry import event, started_by
from ci_tree import AGENT, BROKER, BUILT_ON, CI, CODE, COMMON, EVERY, EXAMPLES, PAGES, PLUGIN, RUNS_ASKED, gh_of_runs
from test_ci_pull_request import condition, env_of, mapping, run_script, scalar, steps
from test_ci_pull_request import jobs as jobs_of

REPO = Path(__file__).resolve().parents[3]
WORKFLOW = REPO / ".github/workflows/tests.yml"
# Every component's unit tests there (CI-17), pytest's and the page test runner's, and the tests across components'.
ALL_PYTEST = {f"{c}/tests/unit" for c in EVERY - {PAGES}} | {"tests/unit"}
ALL_VITEST = {f"{PLUGIN}/tests/unit", f"{PAGES}/tests/unit"}


ZERO = ""  # no commit of the branch has a finished run


def push_step() -> tuple[str, dict]:
    """The push step's script and its env, as the workflow names them."""
    [step] = [s for s in steps(jobs_of(WORKFLOW.read_text())["changes"]) if (keys := mapping(s)) and "id" in keys and scalar(s, keys["id"]) == "push"]
    keys = mapping(step)
    return run_script(step), env_of(step, dict(github={"event": {"before": "BEFORE"}, "token": "TOKEN"}))


def git(root, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
                           *args], cwd=root, check=True, capture_output=True, text=True, env=_env()).stdout.strip()


def _env(**extra):
    """The environment without the caller's git config (a run's hooks), plus these."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "GITHUB_"))}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", **extra)
    return env


def push(tmp_path, changed=(), added=(), removed=()) -> dict:
    """What a push runs whose branch changes these files, adds and removes those:
    each output's folders, as the push step writes them to GITHUB_OUTPUT."""
    root = history(tmp_path)
    base = git(root, "rev-parse", "HEAD")
    git(root, "update-ref", "refs/remotes/origin/main", base)
    git(root, "checkout", "-q", "-b", "feature")
    for f in [*changed, *added]:
        (root / f).parent.mkdir(parents=True, exist_ok=True)
        with open(root / f, "a") as out:
            out.write("# changed\n")
    for f in removed:
        (root / f).unlink()
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "the push")
    return run_step(tmp_path, root, "feature", base)


def run_step(tmp_path, root, branch, finished, runs=()) -> dict:
    """What the push step writes for a push to `branch` of `root` (checked out at the pushed commit, the
    branches as remote-tracking refs, as CI's checkout has them), whose last commit with a finished run is `finished` (ZERO: none), or whose
    `runs` are these, newest first (gh_of_runs()): `unit`, `vitest`, `spec`, `image`: lists; and as one, `acceptance`, what the parts of the
    jobs `tests` and `pages` and the image's are given; `asked`, what GitHub was asked."""
    runs = [(finished, "success")] if runs == () and finished != ZERO else runs
    script, env = push_step()
    assert env == {"GH_TOKEN": "TOKEN"}, env
    output = tmp_path / "github_output"
    output.write_text("")
    bin_ = tmp_path / "bin"
    given = gh_of_runs(bin_, runs, "tests.yml", branch)
    done = subprocess.run(["bash", "-eo", "pipefail", "-c", script], cwd=root, capture_output=True, text=True,
                          env=_env(GITHUB_OUTPUT=str(output), GITHUB_REF_NAME=branch, PATH=f"{bin_}:{os.environ.get('PATH', '/usr/bin:/bin')}", **given))
    assert done.returncode == 0, done.stdout + done.stderr
    said = dict(line.split("=", 1) for line in output.read_text().splitlines() if "=" in line)
    got = {name: said[name].split() for name in ("unit", "vitest", "spec", "image")}
    assert said["installers"] == "", "a push runs the installers"
    given = [w for name in ("tests", "pages") for part in json.loads(said[name]) for w in part["tests"].split() if not w.startswith("--ignore=")]
    return {**got, "acceptance": given + got["image"], "asked": (bin_ / RUNS_ASKED).read_text().splitlines()}


def test_ci_06_ci_57_what_a_push_changes_is_asked_on_every_branch_but_the_default_one():
    """CI-06, CI-57: on a push to the default branch nothing looks up which runs finished, so that no failed lookup holds the images back."""
    [step] = [s for s in steps(jobs_of(WORKFLOW.read_text())["changes"]) if "ci.py changed" in run_script(s)]
    for name, ref, starts, runs in (("push", "refs/heads/feature", True, True), ("push", "refs/heads/main/x", True, True), ("push", "refs/tags/main", True, True), ("push", "refs/heads/main", False, False),
                                    ("pull_request", "refs/pull/1/merge", True, False), ("schedule", "refs/heads/main", False, False)):
        assert (WORKFLOW.name in started_by(event(name, ref))) is starts, f"on a {name} of {ref}"
        if starts or name == "schedule":  # whose run calls this workflow (CI-47)
            assert condition(scalar(step, mapping(step)["if"]), dict(github=event(name, ref))) is runs, f"on a {name} of {ref}"


# --- CI-03, CI-08: the unit tests of what a push changes, and of nothing else ---------------------------------------------

@pytest.mark.parametrize("c", sorted(EVERY))
def test_ci_03_ci_08_a_push_runs_the_unit_tests_of_the_component_it_changes_alone(tmp_path, c):
    """CI-03: not those of a component built on it, nor those across components (CI-08); CI-10: no integration or acceptance tests."""
    got = push(tmp_path, changed=[CODE[c]])
    assert got["unit"] == [f"{c}/tests/unit"] * (c != PAGES), f"{sorted(BUILT_ON[c])} are built on it: {got}"
    assert got["vitest"] == [f"{c}/tests/unit"] * (c in (PAGES, PLUGIN)), got
    assert got["acceptance"] == []


@pytest.mark.parametrize("changed", [
    [CODE[BROKER], f"{PLUGIN}/tests/acceptance/test_acceptance.py"],
    [f"{BROKER}/tests/integration/test_integration.py"], [f"{BROKER}/README.md"],
], ids=["a component and another's acceptance folder", "its integration tests", "its README"])
def test_ci_03_each_file_of_a_component_s_outside_acceptance_and_spec_counts(tmp_path, changed):
    got = push(tmp_path, changed=changed)
    assert (got["unit"], got["vitest"]) == ([f"{BROKER}/tests/unit"], []), got


def test_ci_08_a_component_s_own_conftest_is_no_shared_harness(tmp_path):
    got = push(tmp_path, changed=[f"{PLUGIN}/tests/conftest.py"])
    assert (got["unit"], got["vitest"]) == ([f"{PLUGIN}/tests/unit"], [f"{PLUGIN}/tests/unit"]), got


@pytest.mark.parametrize("path", [f"{PLUGIN}/spec/REQUIREMENTS.md", f"{BROKER}/spec/SECURITY.md", f"{PAGES}/spec/models/its/its.smt2"])
def test_ci_03_a_push_changing_a_component_s_spec_alone_runs_no_tests(tmp_path, path):
    """CI-03, CI-18: it is a component's file, so none across components either; the model check looks at it (SPEC-10)."""
    got = push(tmp_path, changed=[path])
    assert (got["unit"], got["vitest"], got["acceptance"]) == ([], [], []) and got["spec"], got


@pytest.mark.parametrize("c, path", [(CI, ".github/workflows/tests.yml"), (CI, ".github/workflows/new.yml"), (CI, ".github/CODEOWNERS"), (CI, ".github/tests/unit/test_unit.py"), (EXAMPLES, "examples/README.md"), (EXAMPLES, "examples/groups/new.json")])
def test_ci_03_ci_08_ci_18_a_push_of_ci_s_files_or_of_the_examples_alone_runs_that_one_s_unit_tests(tmp_path, c, path):
    """CI-03, CI-08, CI-18: `.github` and `examples` are components (CMP-01): no unit test across components, no other's, and no model check (SPEC-10)."""
    got = push(tmp_path, added=[path])
    assert (got["unit"], got["vitest"], got["acceptance"], got["spec"]) == ([f"{c}/tests/unit"], [], [], []), got


# --- CI-17: a push changing the shared test harness runs every component's unit tests -----------------

@pytest.mark.parametrize("harness", ["conftest.py", "tests/support/harness.py", "tests/stubs/fake.py", "tests/support/README.md"])
def test_ci_17_a_push_changing_the_shared_harness_runs_the_unit_tests_of_every_component(tmp_path, harness):
    """CI-17: pytest's unit folders and the page test runner's, of every component and across them."""
    got = push(tmp_path, changed=[harness, CODE[BROKER]])
    assert set(got["unit"]) == ALL_PYTEST and len(got["unit"]) == len(ALL_PYTEST), f"a push changing {harness} runs these unit tests: {got['unit']}"
    assert set(got["vitest"]) == ALL_VITEST, f"a push changing {harness} runs these page unit tests: {got['vitest']}"


# --- CI-18: a push changing a file of no component runs the unit tests across components --------------

@pytest.mark.parametrize("path", ["spec/check.py", "pyproject.toml",
                                  "run.sh", "install.sh", "lab/001-x/run.sh", "tests/unit/test_links.py", "tests/integration/test_i.py"])
def test_ci_18_a_push_changing_a_file_of_no_component_runs_the_unit_tests_across_components(tmp_path, path):
    """CI-18: tests/unit, and (CI-08) no component's unit tests; whatever Markdown file it changes with it."""
    got = push(tmp_path, changed=[path, "README.md"])
    assert (got["unit"], got["vitest"], got["acceptance"]) == (["tests/unit"], [], []), got


def test_ci_18_with_a_component_s_file_it_runs_that_component_s_too_and_no_other_s(tmp_path):
    got = push(tmp_path, changed=["run.sh", CODE[BROKER]])
    assert (set(got["unit"]), got["vitest"]) == ({f"{BROKER}/tests/unit", "tests/unit"}, []), got


# --- CMP-20, SPEC-10: the model check's tests run on no push but in its own job ------------------------------------------

@pytest.mark.parametrize("changed", [
    ["spec/tests/acceptance/test_coverage.py"],
    ["spec/tests/test_check.py", "spec/tests/acceptance/test_coverage.py", "spec/check.py", "spec/REQUIREMENTS.md"],
], ids=["its acceptance folder", "the check and all its tests"])
def test_spec_10_a_push_changing_spec_runs_none_of_its_tests(tmp_path, changed):
    """SPEC-10: the model check's tests in spec/tests/ run in no unit or acceptance job of a push (its own job runs them, SPEC-10)."""
    got = push(tmp_path, changed=changed)
    assert not [f for key in ("unit", "vitest", "acceptance") for f in got[key] if f.startswith("spec")], got
    assert set(got["unit"]) <= {"tests/unit"} and got["spec"] == ["all"], got  # CI-18 runs tests/unit


# --- CI-09, CI-10: no push runs an acceptance test --------------------------------------------------------------------

ACCEPTANCE = [*(f"{c}/tests/acceptance/test_acceptance.py" for c in sorted(EVERY - {PAGES})), f"{PAGES}/tests/e2e/acceptance/test_acceptance.py",
              "tests/acceptance/test_t.py", "tests/real/acceptance/test_r.py", "tests/e2e/acceptance/test_e.py"]


@pytest.mark.parametrize("path", ACCEPTANCE)
def test_ci_10_ci_09_a_push_changing_an_acceptance_folder_runs_no_tests(tmp_path, path):
    """CI-10: not that folder's, a component's, the root's or the image's, and no other's; CI-09: no unit tests, those across components (CI-18) among them."""
    got = push(tmp_path, added=[path])
    assert (got["acceptance"], got["unit"], got["vitest"]) == ([], [], []), got


@pytest.mark.parametrize("paths", [["CLAUDE.md"], ["README.md"], ["spec/REQUIREMENTS.md"], ["lab/001-x/README.md"], ["plugins/README.md"], ["tests/README.md"], ["CLAUDE.md", ACCEPTANCE[0]]], ids=" and ".join)
def test_ci_09_ci_18_a_push_changing_markdown_files_of_no_component_runs_no_unit_tests(tmp_path, paths):
    """CI-09, CI-18: such files alone, or with an `acceptance/` folder's."""
    got = push(tmp_path, changed=paths)
    assert (got["acceptance"], got["unit"], got["vitest"]) == ([], [], []), got


def test_ci_10_a_push_changing_code_and_every_acceptance_folder_runs_the_unit_tests_alone(tmp_path):
    """CI-10, CI-03."""
    got = push(tmp_path, changed=[CODE[BROKER], *ACCEPTANCE])
    assert (got["acceptance"], got["unit"], got["vitest"]) == ([], [f"{BROKER}/tests/unit"], []), got


# --- CI-06: what a push changes, against the branch's last commit whose run finished ------------------------------
# A small history of branches: `main` the default branch, `integ` another branch, `feature` (or `pages`)
# the branch pushed. Each commit changes one component's file; which components' unit tests the push runs
# (CI-03) shows what the step took as the push's change. The branches are pushed to a bare repository,
# `origin`, before the push and again with it (forced where the test says): a branch's head a force-push
# left behind stays in it as GitHub keeps it, reachable from no branch, and absent from the CI's clone.

INTEG = "integ"

BROKERS, COMMONS, AGENTS = CODE[BROKER], CODE[COMMON], CODE[AGENT]
UNIT = {CODE[c]: f"{c}/tests/unit" for c in (BROKER, COMMON, AGENT)}


def history(tmp_path) -> Path:
    """The small repository on `main`, its one commit the base every branch starts from."""
    root = tmp_path / "repo"
    tree.write(root)
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    return root


def on(root, branch, start=None):
    """Check out `branch`, made at `start` where it is new."""
    if start is None:
        git(root, "checkout", "-q", branch)
    else:
        git(root, "checkout", "-q", "-b", branch, start)


def change(root, *files) -> str:
    """A commit on the checked-out branch changing these files; its sha."""
    for f in files:
        with open(root / f, "a") as out:
            out.write("# changed\n")
    git(root, "commit", "-q", "-am", f"change {' '.join(files)}")
    return git(root, "rev-parse", "HEAD")


def publish(tmp_path, root) -> Path:
    """Push every branch of `root` to the bare `origin` (forced: a branch's old head stays there as an
    object no branch reaches, as GitHub keeps it, and may be fetched by its sha)."""
    bare = tmp_path / "origin.git"
    if not bare.exists():
        git(tmp_path, "init", "-q", "--bare", str(bare))
        git(bare, "config", "uploadpack.allowAnySHA1InWant", "true")
    git(root, "push", "-q", "--force", f"file://{bare}", "refs/heads/*:refs/heads/*")
    return bare


def ci_push(tmp_path, root, branch, finished, runs=()) -> dict:
    """What the push step writes for the push to `branch` just published: run in a clone of `origin` as
    actions/checkout (fetch-depth 0) makes it, every branch a remote-tracking ref, the pushed branch the
    one local branch, checked out at its head; `finished` and `runs`: run_step's."""
    bare = publish(tmp_path, root)
    ci = tmp_path / "ci"
    git(tmp_path, "clone", "-q", "--no-checkout", f"file://{bare}", str(ci))
    git(ci, "checkout", "-q", "-B", branch, f"origin/{branch}")
    for ref in git(ci, "for-each-ref", "--format=%(refname:short)", "refs/heads").split():
        if ref != branch:
            git(ci, "branch", "-q", "-D", ref)
    return run_step(tmp_path, ci, branch, finished, runs)


def units(got) -> set:
    """The components' unit folders the push runs (the tests across components' aside: CI-18's)."""
    return set(got.get("unit", [])) - {"tests/unit"}


def test_ci_06_a_later_push_to_a_branch_takes_what_it_changes_against_the_branchs_head_before_it(tmp_path):
    """CI-06: `feature`'s first push changed src/broker, and its run finished; its second src/common
    alone: the second runs src/common's unit tests only."""
    root = history(tmp_path)
    on(root, "feature", "main")
    before = change(root, BROKERS)
    publish(tmp_path, root)
    change(root, COMMONS)
    got = ci_push(tmp_path, root, "feature", before)
    assert units(got) == {UNIT[COMMONS]}, f"a later push changing {COMMONS} alone runs the unit tests of {units(got)}"


def test_ci_06_a_push_to_another_branch_than_the_default_takes_what_it_changes_against_its_head_before_it(tmp_path):
    """CI-06: on every branch but the default one: `integ` changed src/common before, this push src/broker; integ is no pull
    request's base and its merge base with main is main's head."""
    root = history(tmp_path)
    on(root, INTEG, "main")
    before = change(root, COMMONS)
    publish(tmp_path, root)
    change(root, BROKERS)
    got = ci_push(tmp_path, root, INTEG, before)
    assert units(got) == {UNIT[BROKERS]}, f"a push to {INTEG} changing {BROKERS} runs the unit tests of {units(got)}"


@pytest.mark.parametrize("commits", [2, 25], ids=["two commits", "25 commits, more than the push event lists"])
def test_ci_06_a_new_branchs_push_takes_every_file_its_commits_change(tmp_path, commits):
    """CI-06: a new branch (no run of it yet), cut from `integ` (which changed
    src/common, already pushed): its commits are those no branch head reaches, the first changing
    src/broker, the others the agent; integ's commit is none of them, whatever number the push brings."""
    root = history(tmp_path)
    on(root, INTEG, "main")
    change(root, COMMONS)
    publish(tmp_path, root)
    on(root, "feature", INTEG)
    change(root, BROKERS)
    for _ in range(commits - 1):
        change(root, AGENTS)
    got = ci_push(tmp_path, root, "feature", ZERO)
    assert units(got) == {UNIT[BROKERS], UNIT[AGENTS]}, \
        f"a new branch off {INTEG} whose commits change {BROKERS} and {AGENTS} runs the unit tests of {units(got)}"


def test_ci_06_a_new_branch_with_no_commit_of_its_own_changes_nothing(tmp_path):
    """CI-06 with CI-09: a new branch at `integ`'s head brings no commit no branch head reached: it changes
    nothing, and runs no unit tests."""
    root = history(tmp_path)
    on(root, INTEG, "main")
    change(root, COMMONS)
    publish(tmp_path, root)
    on(root, "feature", INTEG)
    got = ci_push(tmp_path, root, "feature", ZERO)
    assert got.get("unit") == [] and got.get("vitest") == [], f"a new branch with no commit of its own runs {got}"


def test_ci_06_a_new_branchs_merge_commit_counts_what_it_changes_against_its_first_parent(tmp_path):
    """CI-06: `feature`, new, off `integ` (src/common), changes src/broker, then merges main, which changed
    the agent after it: the merge changes the agent against its first parent; main's and integ's
    own commits are no commit of the push."""
    root = history(tmp_path)
    on(root, INTEG, "main")
    change(root, COMMONS)
    on(root, "main")
    change(root, AGENTS)
    publish(tmp_path, root)
    on(root, "feature", INTEG)
    change(root, BROKERS)
    git(root, "merge", "-q", "--no-ff", "-m", "merge main", "main")
    got = ci_push(tmp_path, root, "feature", ZERO)
    assert units(got) == {UNIT[BROKERS], UNIT[AGENTS]}, \
        f"a new branch with a merge of main (first parent: its own commit) runs the unit tests of {units(got)}"


def test_ci_06_a_force_push_takes_the_commits_its_old_head_does_not_reach(tmp_path):
    """CI-06: `feature` was pushed with two commits (src/broker, then the agent); the force-push
    replaces the second with one changing src/common. The old head, reachable from no branch any more and
    absent from CI's clone, still counts, its run finished: src/broker's commit is no commit of
    this push."""
    root = history(tmp_path)
    on(root, "feature", "main")
    change(root, BROKERS)
    before = change(root, AGENTS)
    publish(tmp_path, root)
    git(root, "reset", "-q", "--hard", "HEAD~1")
    change(root, COMMONS)
    got = ci_push(tmp_path, root, "feature", before)
    assert units(got) == {UNIT[COMMONS]}, f"a force-push replacing one commit with one changing {COMMONS} runs {units(got)}"


def test_ci_06_a_force_push_after_a_rebase_takes_the_rebased_commits_alone(tmp_path):
    """CI-06: `feature` (src/broker, off main) is rebased onto `integ` (src/common, already pushed) and
    force-pushed: its old head is no ancestor; integ's commit is reached by integ's head, so the push
    changes src/broker alone."""
    root = history(tmp_path)
    on(root, INTEG, "main")
    change(root, COMMONS)
    on(root, "feature", "main")
    before = change(root, BROKERS)
    publish(tmp_path, root)
    git(root, "rebase", "-q", INTEG)
    got = ci_push(tmp_path, root, "feature", before)
    assert units(got) == {UNIT[BROKERS]}, f"a force-push of feature rebased onto {INTEG} runs the unit tests of {units(got)}"


@pytest.mark.parametrize("ended", ["cancelled", None, "skipped", "startup_failure"], ids=["cancelled", "still running", "skipped", "not started"])
def test_ci_06_what_a_push_changed_whose_run_did_not_finish_the_next_one_takes_too(tmp_path, ended):
    """CI-06 (CI-19): `feature`'s first push's run finished; its second changed src/broker, and its run was cancelled by the third, which changes src/common alone: the third runs what both changed."""
    root = history(tmp_path)
    on(root, "feature", "main")
    first = change(root, AGENTS)
    second = change(root, BROKERS)
    publish(tmp_path, root)
    change(root, COMMONS)
    got = ci_push(tmp_path, root, "feature", ZERO, runs=[(second, ended), (first, "success")])
    assert units(got) == {UNIT[BROKERS], UNIT[COMMONS]}, f"after a run that ended {ended}: {units(got)}"


def test_ci_06_a_run_that_failed_has_finished(tmp_path):
    """CI-06: what a push changed whose run failed is not run again by one that leaves it alone."""
    root = history(tmp_path)
    on(root, "feature", "main")
    first = change(root, BROKERS)
    publish(tmp_path, root)
    change(root, COMMONS)
    assert units(ci_push(tmp_path, root, "feature", ZERO, runs=[(first, "failure")])) == {UNIT[COMMONS]}


def test_ci_06_github_is_asked_for_the_runs_of_this_workflow_for_pushes_to_this_branch_alone(tmp_path):
    """CI-06: neither another workflow's run nor a pull request's or another branch's says that a push's tests have run."""
    root = history(tmp_path)
    on(root, "feature/x", "main")
    first = change(root, BROKERS)
    publish(tmp_path, root)
    change(root, COMMONS)
    asked, *_ = ci_push(tmp_path, root, "feature/x", first)["asked"]
    assert "actions/workflows/tests.yml/runs" in asked and "event=push" in asked and re.search(r"branch=feature(/|%2F)x\b", asked), asked


def test_ci_06_a_force_push_takes_the_commits_of_an_old_head_whose_run_did_not_finish(tmp_path):
    """CI-06: `feature` was pushed with src/broker, then the agent, whose run was cancelled; the force-push replaces the second with src/common: nothing of the branch was ever run, so src/broker counts too."""
    root = history(tmp_path)
    on(root, "feature", "main")
    change(root, BROKERS)
    before = change(root, AGENTS)
    publish(tmp_path, root)
    git(root, "reset", "-q", "--hard", "HEAD~1")
    change(root, COMMONS)
    got = ci_push(tmp_path, root, "feature", ZERO, runs=[(before, "cancelled")])
    assert units(got) == {UNIT[BROKERS], UNIT[COMMONS]}, units(got)


def test_ci_06_a_force_push_onto_an_earlier_commit_takes_what_the_last_finished_one_does_not_have(tmp_path):
    """CI-06: `feature`'s first push (src/broker) and its second (the agent) both finished; the force-push replaces the second: the last, no ancestor, has the first, so src/common alone is new."""
    root = history(tmp_path)
    on(root, "feature", "main")
    first = change(root, BROKERS)
    second = change(root, AGENTS)
    publish(tmp_path, root)
    git(root, "reset", "-q", "--hard", first)
    change(root, COMMONS)
    got = ci_push(tmp_path, root, "feature", ZERO, runs=[(second, "success"), (first, "success")])
    assert units(got) == {UNIT[COMMONS]}, units(got)


def test_ci_06_a_run_that_failed_before_it_knew_what_to_test_has_not_finished(tmp_path):
    """CI-06: the second push's run (src/broker) failed in its job "What changed", so it tested nothing: the third, changing src/common, takes both, against the first's."""
    root = history(tmp_path)
    on(root, "feature", "main")
    first = change(root, AGENTS)
    second = change(root, BROKERS)
    publish(tmp_path, root)
    change(root, COMMONS)
    got = ci_push(tmp_path, root, "feature", ZERO, runs=[(second, "failure", False), (first, "failure")])
    assert units(got) == {UNIT[BROKERS], UNIT[COMMONS]}, units(got)


def test_ci_06_where_github_does_not_say_which_runs_finished_the_run_fails_saying_so(tmp_path):
    """CI-06: no silent fallback, which could leave out what nobody has tested."""
    root = history(tmp_path)
    on(root, "feature", "main")
    change(root, BROKERS)
    with pytest.raises(AssertionError, match=r"(?s)CI-06.*HTTP 503"):
        ci_push(tmp_path, root, "feature", ZERO, runs=None)


@pytest.mark.parametrize("workflow", ["tests.yml", "mermaid.yml"])
def test_ci_06_the_job_that_asks_may_read_the_runs_and_write_nothing(workflow):
    text = (WORKFLOW.parent / workflow).read_text()
    [job] = [job for job in jobs_of(text).values() if "ci.py changed" in job]
    given = re.search(r"^    permissions:\n((?:      .*\n)+)", job, re.M)
    its = dict(line.split("#")[0].strip().split(": ") for line in given[1].splitlines()) if given else {}
    assert its.get("actions") == "read" and set(its.values()) == {"read"}, its


def test_ci_06_a_new_branchs_root_commit_counts_every_file_of_it(tmp_path):
    """CI-06: `pages`, a new branch whose one commit has no parent (src/broker, its unit tests, the CI
    script): every file of it is what the push changes."""
    root = history(tmp_path)
    publish(tmp_path, root)
    git(root, "checkout", "-q", "--orphan", "pages")
    git(root, "rm", "-q", "-r", "--cached", ".")
    git(root, "add", BROKERS, f"{BROKER}/tests/unit/test_unit.py", ".github/ci.py")
    git(root, "commit", "-q", "-m", "root")
    git(root, "clean", "-q", "-fdx")
    got = ci_push(tmp_path, root, "pages", ZERO)
    assert units(got) == {UNIT[BROKERS]}, f"a new branch whose root commit holds {BROKERS} runs the unit tests of {units(got)}"
