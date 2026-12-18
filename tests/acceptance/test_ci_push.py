"""Acceptance tests of what CI runs on a push (REQUIREMENTS.md, "Tests in CI": CI-01, CI-04, CI-06, CI-08,
CI-17, CI-18), through the "What changed" job's push step of .github/workflows/tests.yml as CI runs it: its
script, and the .github/ci.py it calls, in a small repository of its own whose branch (or default
branch) makes the push's changes; what the step writes to GITHUB_OUTPUT is what the push's jobs run. The
open pull requests the step asks GitHub's API for come from a stand-in `gh` on PATH (none, unless a test
names them)."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
WORKFLOW = REPO / ".github/workflows/tests.yml"
STEP = "- name: The tests this push runs"

# The small repository: a few components of each kind (CI-01), with unit tests pytest's and the page
# test runner's, acceptance folders, the shared test harness, and files of no component.
TREE = [
    "src/broker/x.py", "src/broker/tests/conftest.py", "src/broker/tests/unit/test_a.py",
    "src/broker/tests/acceptance/test_acc.py",
    "src/common/y.py", "src/common/tests/unit/test_b.py",
    "plugins/github/plugin.py", "plugins/github/tests/unit/test_c.py", "plugins/github/tests/unit/w.test.tsx",
    "plugins/github/tests/acceptance/test_p.py",
    "agents/claude/agent.py", "agents/claude/tests/unit/test_d.py",
    "drivers/web/server.py", "drivers/web/tests/unit/test_e.py",
    "web/src/App.tsx", "web/tests/unit/app.test.ts",
    "tests/unit/test_architecture.py", "tests/acceptance/test_t.py",
    "conftest.py", "tests/support/harness.py", "tests/stubs/fake_docker.py",
    "spec/REQUIREMENTS.md", "spec/check.py", "spec/tests/test_check.py", "spec/tests/acceptance/test_coverage.py",
    "examples/roles/r.json", "pyproject.toml",
]
# Every component's unit tests there (CI-17), and the tests across components'.
ALL_PYTEST = {"src/broker/tests/unit", "src/common/tests/unit", "plugins/github/tests/unit",
              "agents/claude/tests/unit", "drivers/web/tests/unit", "tests/unit"}
ALL_VITEST = {"plugins/github/tests/unit", "web/tests/unit"}
ACCEPTANCE = ("core", "plugins", "cross", "server", "browser", "image")


def push_step() -> tuple[str, dict]:
    """The push step's script and its env, as the workflow names them."""
    text = WORKFLOW.read_text()
    lines = text[text.index(STEP):].splitlines()
    indent = len(lines[1]) - len(lines[1].lstrip())  # the step's keys
    env, script, i = {}, [], 1
    while i < len(lines) and (not lines[i].strip() or len(lines[i]) - len(lines[i].lstrip()) >= indent):
        line = lines[i]
        if line.strip() == "env:":
            i += 1
            while len(lines[i]) - len(lines[i].lstrip()) > indent:
                key, value = lines[i].strip().split(":", 1)
                env[key] = value.strip()
                i += 1
            continue
        if line.strip() == "run: |":
            i += 1
            while i < len(lines) and (not lines[i].strip() or len(lines[i]) - len(lines[i].lstrip()) > indent):
                script.append(lines[i][indent + 2:])
                i += 1
            continue
        i += 1
    assert script, "the push step has no script"
    return "\n".join(script) + "\n", env


def git(root, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
                           *args], cwd=root, check=True, capture_output=True, text=True, env=_env()).stdout.strip()


def _env(**extra):
    """The environment without the caller's git config (a run's hooks), plus these."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "GITHUB_"))}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", **extra)
    return env


def push(tmp_path, changed=(), added=(), default_branch=False) -> dict:
    """What a push runs whose branch (or the default branch itself) changes these files and adds those:
    each output's folders, as the push step writes them to GITHUB_OUTPUT."""
    root = tmp_path / "repo"
    for f in [*TREE, ".github/ci.py"]:
        (root / f).parent.mkdir(parents=True, exist_ok=True)
        (root / f).write_text("# base\n")
    shutil.copy(REPO / ".github/ci.py", root / ".github/ci.py")
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    base = git(root, "rev-parse", "HEAD")
    git(root, "update-ref", "refs/remotes/origin/main", base)
    if not default_branch:
        git(root, "checkout", "-q", "-b", "feature")
    for f in changed:
        with open(root / f, "a") as out:
            out.write("# changed\n")
    for f in added:
        (root / f).parent.mkdir(parents=True, exist_ok=True)
        (root / f).write_text("# added\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "the push")
    return run_step(tmp_path, root, "main" if default_branch else "feature", base)


def fake_gh(tmp_path, pulls) -> Path:
    """A directory with a `gh` that answers GitHub's API for the repository's open pull requests (REST's
    /repos/OWNER/NAME/pulls) with these, each (head branch, base branch); any other call fails."""
    bin_ = tmp_path / "bin"
    bin_.mkdir(exist_ok=True)
    data = tmp_path / "pulls.json"
    data.write_text(json.dumps([
        {"number": n, "state": "open", "draft": False,
         "head": {"ref": head, "repo": {"full_name": "o/r"}}, "base": {"ref": base, "repo": {"full_name": "o/r"}}}
        for n, (head, base) in enumerate(pulls, 1)]))
    gh = bin_ / "gh"
    gh.write_text(f"""#!/bin/sh
case "$*" in
  *api*repos/o/r/pulls*) cat '{data}' ;;
  *) echo "gh: unexpected call: $*" >&2; exit 1 ;;
esac
""")
    gh.chmod(0o755)
    return bin_


def run_step(tmp_path, root, branch, before, pulls=()) -> dict:
    """What the push step writes for a push to `branch` of `root` (checked out at the pushed commit, the
    branches as remote-tracking refs, as CI's checkout has them), its head before the push `before`, while
    these pull requests (head, base) are open."""
    script, env = push_step()
    assert env.get("DEFAULT") == "${{ github.event.repository.default_branch }}", env
    assert env.get("BEFORE") == "${{ github.event.before }}", env
    output = tmp_path / "github_output"
    output.write_text("")
    path = f"{fake_gh(tmp_path, pulls)}:{os.environ.get('PATH', '/usr/bin:/bin')}"
    done = subprocess.run(["bash", "-eo", "pipefail", "-c", script], cwd=root, capture_output=True, text=True,
                          env=_env(DEFAULT="main", BEFORE=before, GITHUB_OUTPUT=str(output), GITHUB_REF_NAME=branch,
                                   GITHUB_REPOSITORY="o/r", GH_TOKEN="t", PATH=path))
    assert done.returncode == 0, done.stdout + done.stderr
    got = {}
    for line in output.read_text().splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            got[key] = value.split()
    return got


def acceptance_folders(got) -> list:
    return [f for name in ACCEPTANCE for f in got.get(f"{name}_acceptance", [])]


# --- CI-17: a push changing the shared test harness runs every component's unit tests -----------------

@pytest.mark.parametrize("default_branch", [False, True], ids=["a branch", "the default branch"])
@pytest.mark.parametrize("harness", ["conftest.py", "tests/support/harness.py", "tests/stubs/fake_docker.py"])
def test_ci_17_a_push_changing_the_shared_harness_runs_the_unit_tests_of_every_component(tmp_path, harness,
                                                                                       default_branch):
    """CI-17: pytest's unit folders and the page test runner's, of every component and across them."""
    got = push(tmp_path, changed=[harness], default_branch=default_branch)
    assert set(got["unit"]) == ALL_PYTEST, f"a push changing {harness} runs these unit tests: {got['unit']}"
    assert set(got["vitest"]) == ALL_VITEST, f"a push changing {harness} runs these page unit tests: {got['vitest']}"


def test_ci_17_a_push_changing_the_harness_and_one_component_runs_every_components_unit_tests(tmp_path):
    """CI-17 over CI-08: the harness in the push, CI-08 does not hold back the other components'."""
    got = push(tmp_path, changed=["tests/support/harness.py", "src/broker/x.py"])
    assert set(got["unit"]) == ALL_PYTEST, got["unit"]
    assert set(got["vitest"]) == ALL_VITEST, got["vitest"]


# --- CI-08: no harness in the push, no unit tests of a component it leaves unchanged ------------------

@pytest.mark.parametrize("changed", [
    ["src/broker/x.py"],
    ["src/broker/x.py", "plugins/github/tests/acceptance/test_p.py"],
    ["src/broker/tests/conftest.py"],  # a component's own conftest.py is no shared harness
], ids=["a component", "a component and another's acceptance folder", "a component's own conftest.py"])
def test_ci_08_a_push_changing_only_components_runs_no_unit_tests_of_the_others(tmp_path, changed):
    """CI-08: the broker's unit tests and the tests across components', nobody else's."""
    got = push(tmp_path, changed=changed)
    assert set(got["unit"]) == {"src/broker/tests/unit", "tests/unit"}, got["unit"]
    assert got["vitest"] == [], got["vitest"]


@pytest.mark.parametrize("changed, added", [
    (["examples/roles/r.json", "src/broker/x.py"], []),
    (["spec/REQUIREMENTS.md", "src/broker/x.py"], []),
    (["src/broker/x.py"], ["run.sh"]),
], ids=["examples/", "spec/", "run.sh"])
def test_ci_08_a_push_changing_a_component_and_a_file_of_no_component_runs_no_unit_tests_of_the_others(
        tmp_path, changed, added):
    """CI-08 (changed): a file of no component outside the harness does not open the other components'."""
    got = push(tmp_path, changed=changed, added=added)
    assert set(got["unit"]) == {"src/broker/tests/unit", "tests/unit"}, got["unit"]
    assert got["vitest"] == [], got["vitest"]


# --- CI-18: a push changing a file of no component runs the unit tests across components --------------

@pytest.mark.parametrize("default_branch", [False, True], ids=["a branch", "the default branch"])
@pytest.mark.parametrize("changed, added", [
    (["examples/roles/r.json"], []),
    (["spec/REQUIREMENTS.md"], []),
    (["spec/check.py"], []),
    (["pyproject.toml"], []),
    ([".github/ci.py"], []),
    ([], [".github/workflows/x.yml"]),
    ([], ["run.sh"]),
    ([], ["install.sh"]),
    ([], ["README.md"]),
], ids=["examples/", "spec/REQUIREMENTS.md", "spec/check.py", "pyproject.toml", ".github/ci.py",
        ".github/workflows/", "run.sh", "install.sh", "README.md"])
def test_ci_18_a_push_changing_a_file_of_no_component_runs_the_unit_tests_across_components(
        tmp_path, changed, added, default_branch):
    """CI-18: tests/unit, and (CI-08) no component's unit tests."""
    got = push(tmp_path, changed=changed, added=added, default_branch=default_branch)
    assert got["unit"] == ["tests/unit"], f"a push changing {changed + added} runs these unit tests: {got['unit']}"
    assert got["vitest"] == [], got["vitest"]


# --- CI-01: spec/ is no component; its tests run on no push --------------------------------------------

@pytest.mark.parametrize("changed", [
    ["spec/tests/acceptance/test_coverage.py"],
    ["spec/tests/test_check.py"],
    ["spec/tests/test_check.py", "spec/tests/acceptance/test_coverage.py", "spec/check.py", "spec/REQUIREMENTS.md"],
], ids=["its acceptance folder", "its tests", "the check and all its tests"])
def test_ci_01_a_push_changing_spec_runs_none_of_its_tests(tmp_path, changed):
    """CI-01 (SPEC-10): the model check's tests in spec/tests/ run on no push, in no job."""
    got = push(tmp_path, changed=changed)
    named = {key: folders for key, folders in got.items() if any(f.startswith("spec") for f in folders)}
    assert not named, f"a push changing {changed} runs the model check's tests: {named}"
    assert set(got["unit"]) <= {"tests/unit"} and got["vitest"] == [], got  # CI-18 runs tests/unit


def test_ci_01_a_push_changing_spec_and_a_component_runs_only_the_components_tests(tmp_path):
    """CI-01: spec/ adds nothing to what the component's change runs (CI-03)."""
    got = push(tmp_path, changed=["spec/tests/acceptance/test_coverage.py", "src/broker/x.py"])
    assert set(got["unit"]) == {"src/broker/tests/unit", "tests/unit"}, got["unit"]
    assert acceptance_folders(got) == [], acceptance_folders(got)


# --- CI-04: only a component's acceptance/ folder runs on a push -------------------------------------

@pytest.mark.parametrize("path, job, folder", [
    ("src/broker/tests/acceptance/test_acc.py", "core", "src/broker/tests/acceptance"),
    ("plugins/github/tests/acceptance/test_p.py", "plugins", "plugins/github/tests/acceptance"),
    ("tests/acceptance/test_t.py", "cross", "tests/acceptance"),
])
def test_ci_04_a_push_changing_a_components_acceptance_folder_runs_it(tmp_path, path, job, folder):
    """CI-04: the folder, in the job of its component, and no other."""
    got = push(tmp_path, changed=[path])
    assert got[f"{job}_acceptance"] == [folder], got
    assert acceptance_folders(got) == [folder], got


@pytest.mark.parametrize("changed, added", [
    (["spec/tests/acceptance/test_coverage.py"], []),
    ([], ["examples/tests/acceptance/test_x.py"]),
    ([], ["docs/acceptance/test_y.py"]),
], ids=["spec's", "under examples/", "under a folder of no component"])
def test_ci_04_a_push_changing_an_acceptance_folder_of_no_component_runs_none(tmp_path, changed, added):
    """CI-04: an acceptance/ folder outside every component (CI-01) is no component's: no job runs it."""
    got = push(tmp_path, changed=changed, added=added)
    assert acceptance_folders(got) == [], f"a push changing {changed + added} runs: {acceptance_folders(got)}"


# --- CI-06: what a push changes, against the branch it is based on ------------------------------------
# A small history of branches: `main` the default branch, `integ` (and `integ-a`, `integ-b`) integration
# branches, `feature` the branch pushed. Each commit changes one component's file; which components' unit
# tests the push runs (CI-03) shows what the step took as the push's change.

INTEG = "claude-code/integ"
BROKER, COMMON, AGENT = "src/broker/x.py", "src/common/y.py", "agents/claude/agent.py"
UNIT = {BROKER: "src/broker/tests/unit", COMMON: "src/common/tests/unit", AGENT: "agents/claude/tests/unit"}


def history(tmp_path) -> Path:
    """The small repository on `main`, its one commit the base every branch starts from."""
    root = tmp_path / "repo"
    for f in [*TREE, ".github/ci.py"]:
        (root / f).parent.mkdir(parents=True, exist_ok=True)
        (root / f).write_text("# base\n")
    shutil.copy(REPO / ".github/ci.py", root / ".github/ci.py")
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


def change(root, f) -> str:
    """A commit on the checked-out branch changing file f; its sha."""
    with open(root / f, "a") as out:
        out.write("# changed\n")
    git(root, "commit", "-q", "-am", f"change {f}")
    return git(root, "rev-parse", "HEAD")


def push_of(tmp_path, root, branch, pulls, before=None) -> set:
    """The unit folders a push to `branch` (checked out at its head, every branch pushed: a
    remote-tracking ref each) runs while these pull requests are open; `before` the branch's head before
    the push (by default the commit before its head)."""
    for ref in git(root, "for-each-ref", "--format=%(refname:short)", "refs/heads").split():
        git(root, "update-ref", f"refs/remotes/origin/{ref}", ref)
    on(root, branch)
    got = run_step(tmp_path, root, branch, before or git(root, "rev-parse", "HEAD~1"), pulls)
    return set(got["unit"]) - {"tests/unit"}


def test_ci_06_the_push_step_may_ask_githubs_api_for_the_open_pull_requests():
    """CI-06: the run's token reaches the step, which asks the API for the open pull requests' branches."""
    _, env = push_step()
    assert env.get("GH_TOKEN") == "${{ github.token }}", f"the push step has no token for the API: {env}"


def stacked(tmp_path) -> Path:
    """`integ` off main, changing src/common; `feature` off integ, changing src/broker."""
    root = history(tmp_path)
    on(root, INTEG, "main")
    change(root, COMMON)
    on(root, "feature", INTEG)
    change(root, BROKER)
    return root


@pytest.mark.parametrize("pulls", [
    [("feature", INTEG), (INTEG, "main")],
    [("feature", INTEG)],
], ids=["its base's own pull request open", "its pull request alone"])
def test_ci_06_a_stacked_branchs_push_compares_with_the_base_branch_of_its_pull_request(tmp_path, pulls):
    """CI-06: a branch with an open pull request into the integration branch changes only what it adds to
    that branch, not the integration branch's own changes against the default branch."""
    got = push_of(tmp_path, stacked(tmp_path), "feature", pulls)
    assert got == {UNIT[BROKER]}, f"a push to a branch with a pull request into {INTEG} runs the unit tests of {got}"


def test_ci_06_a_branch_with_pull_requests_into_two_branches_compares_with_the_nearer(tmp_path):
    """CI-06: of its pull requests' bases, the one whose merge base has the fewest commits to the push."""
    got = push_of(tmp_path, stacked(tmp_path), "feature", [("feature", "main"), ("feature", INTEG), (INTEG, "main")])
    assert got == {UNIT[BROKER]}, f"a push to a branch with pull requests into main and {INTEG} runs {got}"


def test_ci_06_a_branch_with_a_pull_request_compares_with_its_base_even_where_another_is_nearer(tmp_path):
    """CI-06: its own pull request's base, not the nearest base of the others' pull requests. `feature`
    off main after main changed agents/claude, its pull request into `integ` (off main before that)."""
    root = history(tmp_path)
    on(root, INTEG, "main")
    change(root, COMMON)
    on(root, "main")
    change(root, AGENT)
    on(root, "feature", "main")
    change(root, BROKER)
    got = push_of(tmp_path, root, "feature", [("feature", INTEG), (INTEG, "main")])
    assert got == {UNIT[AGENT], UNIT[BROKER]}, f"a push to a branch with a pull request into {INTEG} runs {got}"


def test_ci_06_a_branch_without_a_pull_request_compares_with_the_nearest_base_of_an_open_pull_request(tmp_path):
    """CI-06: no pull request of its own, the nearest branch that is an open pull request's base: here the
    integration branch it was cut from (another branch's pull request goes into it), not the default branch."""
    got = push_of(tmp_path, stacked(tmp_path), "feature", [(INTEG, "main"), ("other", INTEG)])
    assert got == {UNIT[BROKER]}, f"a push to a branch cut from {INTEG}, no pull request of its own, runs {got}"


def test_ci_06_a_branch_with_no_open_pull_request_anywhere_compares_with_the_default_branch(tmp_path):
    """CI-06: no open pull request at all, the default branch."""
    got = push_of(tmp_path, stacked(tmp_path), "feature", [])
    assert got == {UNIT[COMMON], UNIT[BROKER]}, f"a push with no pull request open runs {got}"


def test_ci_06_of_two_bases_as_near_the_default_branch(tmp_path):
    """CI-06: `feature` is main's head merged with `integ`'s, then its own commit: three commits from
    either merge base. The default branch is the nearer, so the push changes integ's src/common, not
    main's agents/claude."""
    root = history(tmp_path)
    on(root, INTEG, "main")
    change(root, COMMON)
    on(root, "main")
    change(root, AGENT)
    on(root, "feature", "main")
    git(root, "merge", "-q", "--no-ff", "-m", "merge integ", INTEG)
    change(root, BROKER)
    got = push_of(tmp_path, root, "feature", [(INTEG, "main"), ("other", INTEG)])
    assert got == {UNIT[COMMON], UNIT[BROKER]}, f"a push as near to main as to {INTEG} runs {got}"


def test_ci_06_of_two_bases_as_near_neither_the_default_branch_the_first_by_name(tmp_path):
    """CI-06: `feature` merges integ-a's head (agents/claude) with integ-b's (src/common), then its own
    commit; both three commits away, main four. integ-a is the first by name, so the push changes
    integ-b's src/common, not integ-a's agents/claude."""
    root = history(tmp_path)
    on(root, "integ-b", "main")
    change(root, COMMON)
    on(root, "integ-a", "main")
    change(root, AGENT)
    on(root, "feature", "integ-a")
    git(root, "merge", "-q", "--no-ff", "-m", "merge integ-b", "integ-b")
    change(root, BROKER)
    got = push_of(tmp_path, root, "feature", [("integ-b", "main"), ("integ-a", "main"), ("x", "integ-b"), ("y", "integ-a")])
    assert got == {UNIT[COMMON], UNIT[BROKER]}, f"a push as near to integ-a as to integ-b runs {got}"


@pytest.mark.parametrize("pulls", [
    [("feature", INTEG), (INTEG, "main")],
    [("feature", INTEG)],
], ids=["with its own pull request", "without one"])
def test_ci_06_an_integration_branchs_push_compares_with_its_head_before_the_push(tmp_path, pulls):
    """CI-06: a branch that is an open pull request's base compares with its head before the push, as the
    default branch does: integ changed src/common before, this push src/broker."""
    root = stacked(tmp_path)
    on(root, INTEG)
    before = git(root, "rev-parse", "HEAD")
    change(root, BROKER)
    got = push_of(tmp_path, root, INTEG, pulls, before=before)
    assert got == {UNIT[BROKER]}, f"a push to the integration branch {INTEG} runs {got}"
