"""Acceptance tests of what CI runs on a push (REQUIREMENTS.md, "Tests in CI": CI-01, CI-04, CI-08,
CI-17, CI-18), through the "What changed" job's push step of .github/workflows/tests.yml as CI runs it: its
script, and the .github/ci.py it calls, in a small repository of its own whose branch (or default
branch) makes the push's changes; what the step writes to GITHUB_OUTPUT is what the push's jobs run."""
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
    script, env = push_step()
    assert env.get("DEFAULT") == "${{ github.event.repository.default_branch }}", env
    assert env.get("BEFORE") == "${{ github.event.before }}", env
    output = tmp_path / "github_output"
    output.write_text("")
    done = subprocess.run(["bash", "-eo", "pipefail", "-c", script], cwd=root, capture_output=True, text=True,
                          env=_env(DEFAULT="main", BEFORE=base, GITHUB_OUTPUT=str(output),
                                   GITHUB_REF_NAME="main" if default_branch else "feature"))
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
