"""The tests in CI (CI-01..CI-06): .github/ci.py, which picks what a push and a pull request run, and
the jobs of .github/workflows/tests.yml that run it."""
import importlib.util
import os
import re
import subprocess
import sys

import pytest

from support.harness import REPO

SCRIPT = REPO / ".github/ci.py"
WORKFLOW = (REPO / ".github/workflows/tests.yml").read_text()
_spec = importlib.util.spec_from_file_location("ci", SCRIPT)
ci = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ci)

# A folder of each acceptance place CI-01 and CI-02 name, the job that runs it, and the roots that job's
# integration stage takes (None: the whole e2e folder).
PLACES = [
    ("src/broker/tests/acceptance", "core", "src/* drivers/orchestrator"),
    ("drivers/orchestrator/tests/acceptance", "core", "src/* drivers/orchestrator"),
    ("plugins/github/tests/acceptance", "plugins", "plugins/* agents/*"),
    ("agents/claude/tests/acceptance", "plugins", "plugins/* agents/*"),
    ("drivers/web/tests/acceptance", "server", "drivers/web"),
    ("tests/acceptance", "cross", ". drivers/cli"),
    ("drivers/cli/tests/acceptance", "cross", ". drivers/cli"),
    ("tests/e2e/acceptance", "image", None),
    ("web/tests/e2e/acceptance", "browser", None),
]
JOB_KEYS = {"core": "core", "plugins": "plugins-agents", "cross": "cross", "server": "web", "browser": "web", "image": "image"}


def job_text(name):
    """A job of the workflow, from its key to the next job's."""
    rest = WORKFLOW[WORKFLOW.index(f"\n  {name}:\n") + 1:]
    following = re.search(r"\n(  #.*\n)*  [a-z-]+:\n", rest)
    return rest[:following.start()] if following else rest


def tree(tmp_path, *files):
    for f in files:
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / f).write_text("")
    return tmp_path


# --- the script --------------------------------------------------------------------------------------

@pytest.mark.parametrize("path, folder", [
    ("src/broker/tests/acceptance/test_a.py", "src/broker/tests/acceptance"),
    ("tests/acceptance/deep/test_b.py", "tests/acceptance"),
    ("plugins/x/tests/unit/test_acceptance.py", None),  # a file named so is no folder
    ("acceptance", None),
])
def test_a_path_lies_in_its_acceptance_folder(path, folder):
    assert ci.folder(path) == folder


@pytest.mark.parametrize("path, component", [
    ("src/broker/x.py", "src/broker"), ("plugins/github/web/a.tsx", "plugins/github"), ("agents/claude/agent.py", "agents/claude"),
    ("drivers/cli/main.py", "drivers/cli"), ("web/src/App.tsx", "web"), ("tests/support/harness.py", "tests"),
    ("pyproject.toml", None), ("run.sh", None), ("spec/REQUIREMENTS.md", None), ("plugins/README.md", None),
])
def test_each_path_belongs_to_its_component(path, component):
    """CI-01."""
    assert ci.component(path) == component


@pytest.mark.parametrize("folder, job, _", PLACES)
def test_each_acceptance_place_goes_to_the_job_of_its_component(folder, job, _):
    """CI-01, CI-02."""
    assert ci.job(folder) == job


def test_a_push_runs_the_unit_tests_of_the_components_it_changes_and_no_others(tmp_path):
    """CI-03: pytest's and the page test runner's folders; the tests across components with any."""
    root = tree(tmp_path, "src/broker/tests/unit/test_a.py", "src/common/tests/unit/test_b.py",
                "plugins/a/tests/unit/test_c.py", "plugins/a/tests/unit/web.test.tsx", "web/tests/unit/app.test.ts",
                "tests/unit/test_architecture.py", "plugins/b/tests/integration/test_d.py")
    got = ci.push(["src/broker/x.py\n", "plugins/a/web/X.tsx\n", "plugins/b/plugin.py\n", "web/src/App.tsx\n"], root)
    assert got["unit"] == ["src/broker/tests/unit", "plugins/a/tests/unit", "tests/unit"]  # b has none
    assert got["vitest"] == ["plugins/a/tests/unit", "web/tests/unit"]


def test_a_push_changing_files_of_no_component_runs_the_unit_tests_across_components(tmp_path):
    """CI-18: only those, and no component's (CI-08)."""
    root = tree(tmp_path, "src/broker/tests/unit/test_a.py", "web/tests/unit/app.test.ts", "tests/unit/test_architecture.py")
    got = ci.push(["pyproject.toml\n", "spec/REQUIREMENTS.md\n"], root)
    assert got["unit"] == ["tests/unit"] and got["vitest"] == []


def test_a_push_runs_the_acceptance_folders_it_changes_and_no_unit_tests_for_them(tmp_path):
    """CI-04: each folder once, under its job; a deleted folder runs nothing; nor do its unit tests."""
    root = tree(tmp_path, "src/broker/tests/acceptance/test_a.py", "src/broker/tests/unit/test_u.py",
                "tests/acceptance/test_e.py")
    got = ci.push(["src/broker/tests/acceptance/test_a.py\n", "src/broker/tests/acceptance/test_b.py\n",
                   "plugins/gone/tests/acceptance/test_d.py\n", "tests/acceptance/test_e.py\n"], root)
    assert (got["core_acceptance"], got["cross_acceptance"], got["plugins_acceptance"]) == (
        ["src/broker/tests/acceptance"], ["tests/acceptance"], [])
    assert got["unit"] == [] and got["vitest"] == []


@pytest.mark.parametrize("path, shared", [
    ("conftest.py", True), ("tests/support/harness.py", True), ("tests/stubs/fake_docker.py", True),
    ("src/broker/tests/conftest.py", False), ("tests/unit/test_a.py", False), ("tests/supporting.py", False),
])
def test_the_shared_test_harness_is_the_root_conftest_and_tests_support_and_stubs(path, shared):
    """CI-08, CI-17."""
    assert ci.harness(path) is shared


def test_a_push_changing_the_shared_harness_runs_every_components_unit_tests(tmp_path):
    """CI-17: pytest's and the page test runner's, with the tests across components, over CI-08."""
    root = tree(tmp_path, "src/broker/tests/unit/test_a.py", "plugins/a/tests/unit/test_c.py",
                "plugins/a/tests/unit/w.test.tsx", "agents/c/tests/unit/test_d.py", "drivers/web/tests/unit/test_e.py",
                "web/tests/unit/app.test.ts", "tests/unit/test_architecture.py", "spec/tests/test_check.py")
    for changed in (["conftest.py\n"], ["tests/stubs/x.py\n", "src/broker/x.py\n"]):
        got = ci.push(changed, root)
        assert sorted(got["unit"]) == sorted(["src/broker/tests/unit", "plugins/a/tests/unit", "agents/c/tests/unit",
                                              "drivers/web/tests/unit", "tests/unit"])
        assert sorted(got["vitest"]) == ["plugins/a/tests/unit", "web/tests/unit"]


def test_an_acceptance_folder_of_no_component_runs_on_no_push(tmp_path):
    """CI-01, CI-04: spec/ is no component; the model check's job runs its tests (SPEC-10: spec=true)."""
    root = tree(tmp_path, "spec/tests/acceptance/test_coverage.py")
    got = ci.push(["spec/tests/acceptance/test_coverage.py\n"], root)
    assert got.pop("spec") == ["true"]
    assert all(found == [] for found in got.values())


def test_the_integration_stage_takes_each_roots_integration_and_acceptance_folders_there_are(tmp_path):
    """CI-05: those a job covers; a root without them gives nothing; `.` the repository's tests/."""
    root = tree(tmp_path, "src/a/tests/integration/t.py", "src/a/tests/acceptance/t.py", "src/b/tests/unit/t.py",
                "tests/integration/t.py")
    assert ci.folders(["integration", "acceptance"], ["src/a", "src/b", "."], root) == [
        "src/a/tests/integration", "src/a/tests/acceptance", "tests/integration"]


def test_the_script_writes_github_outputs(tmp_path):
    tree(tmp_path, "plugins/a/tests/acceptance/t.py", "plugins/a/tests/unit/test_x.py", "tests/unit/test_y.py")
    done = subprocess.run([sys.executable, "-I", str(SCRIPT), "push"], cwd=tmp_path, capture_output=True, text=True,
                          check=True, input="plugins/a/tests/acceptance/t.py\nplugins/a/plugin.py\n")
    assert done.stdout.splitlines() == ["unit=plugins/a/tests/unit tests/unit", "vitest=", "core_acceptance=",
                                        "plugins_acceptance=plugins/a/tests/acceptance", "cross_acceptance=",
                                        "server_acceptance=", "browser_acceptance=", "image_acceptance=", "spec="]
    done = subprocess.run([sys.executable, "-I", str(SCRIPT), "folders", "unit", "--", "plugins/a", "."], cwd=tmp_path,
                          capture_output=True, text=True, check=True)
    assert done.stdout.split() == ["plugins/a/tests/unit", "tests/unit"]


# --- the workflow -------------------------------------------------------------------------------------

def test_ci_runs_on_every_push_and_on_pull_requests():
    """CI-03, CI-04, CI-05: no paths filter on the push."""
    on = WORKFLOW[WORKFLOW.index("\non:\n"):WORKFLOW.index("\npermissions:")]
    assert on.split("\n", 2)[2].rstrip() == ("  pull_request:\n    types: [opened, synchronize, reopened, ready_for_review]"
                                             "\n  push:")


def test_a_draft_pull_request_runs_no_integration_stage():
    """CI-05: on a draft the integration jobs' outputs say nothing, so each of them skips; marking it
    ready for review (`ready_for_review`) runs the stage. SPEC-10: nor does the model check."""
    changes = job_text("changes")
    combined = {"image", "cross"}
    for name in set(ci.NAMES) - combined:
        assert f"{name}: ${{{{ !github.event.pull_request.draft && steps.filter.outputs.{name} || '' }}}}" in changes, name
    for name in combined:  # CI-20, CI-21: `broad` only into the default branch; `kept` everywhere
        assert (f"{name}: ${{{{ !github.event.pull_request.draft && (steps.filter.outputs.{name} == 'true'"
                f" || steps.kept.outputs.{name} == 'true' || github.base_ref == github.event.repository.default_branch"
                f" && steps.filter.outputs.broad == 'true') || '' }}}}") in changes, name
    assert "spec: ${{ steps.push.outputs.spec || !github.event.pull_request.draft && steps.filter.outputs.spec || '' }}" in changes
    for key in ("core", "plugins-agents", "cross", "web", "image"):
        assert re.search(r"needs\.changes\.outputs\.\w+ == 'true'", job_text(key)), key


def test_a_push_takes_its_changes_through_ci_changed():
    """CI-06: `ci.py changed` with the branch and its head before the push, piped into `ci.py push`."""
    changes = job_text("changes")
    assert "if: github.event_name == 'push'" in changes
    assert "BEFORE: ${{ github.event.before }}" in changes
    assert 'python3 -I .github/ci.py changed "$GITHUB_REF_NAME" "$BEFORE"' in changes
    assert "python3 -I .github/ci.py push" in changes and '"$GITHUB_OUTPUT"' in changes
    for name in (f"{n}_acceptance" for n in ci.NAMES):
        assert f"{name}: ${{{{ steps.push.outputs.{name} }}}}" in changes
    for name in ("unit", "vitest"):
        assert f"steps.push.outputs.{name}" in changes and f"steps.units.outputs.{name}" in changes


def test_a_ready_pull_request_runs_every_unit_test_through_ci_units():
    """CI-05."""
    changes = job_text("changes")
    assert "python3 -I .github/ci.py units" in changes
    assert "github.event_name == 'pull_request' && !github.event.pull_request.draft" in changes


def test_on_a_push_the_unit_job_runs_the_unit_folders():
    """CI-03."""
    unit = job_text("unit")
    assert "if: needs.changes.outputs.unit != '' || needs.changes.outputs.vitest != ''" in unit
    assert "run: uv run pytest -q -rs $UNIT $XDIST\n" in unit and "npm test --prefix web -- $VITEST" in unit


def test_on_a_push_the_path_filters_say_nothing_so_no_integration_test_runs():
    """CI-03, CI-04: the pull request's filter step is a pull request's alone."""
    changes = job_text("changes")
    step = changes[changes.index("dorny/paths-filter"):]
    assert step.splitlines()[2].strip() == "if: github.event_name == 'pull_request'"
    web = job_text("web")
    broker = web[web.index("- name: Docker through the broker"):]
    assert broker.splitlines()[1].strip() == "if: github.event_name == 'pull_request'"


@pytest.mark.parametrize("folder, job, roots", PLACES)
def test_each_job_runs_its_acceptance_folders_on_a_push_and_its_integration_and_acceptance_tests_on_a_pr(folder, job, roots):
    """CI-04, CI-05: the job runs on either; on a pull request no unit folder."""
    text = job_text(JOB_KEYS[job])
    assert f"needs.changes.outputs.{job}_acceptance != ''" in text, job
    if roots is None:
        whole = {"image": "tests/e2e", "browser": "web/tests/e2e"}[job]
        assert f"${{{{ needs.changes.outputs.{job}_acceptance || '{whole}' }}}}" in text
        assert folder.startswith(whole + "/")
    else:
        assert f"ACCEPTANCE: ${{{{ needs.changes.outputs.{job}_acceptance }}}}" in text
        if job == "core":  # side by side, a part per matrix entry: together its roots, each the part's share of the folders
            assert sorted(ci.ROOTS["core"]) == sorted(roots.split())
            assert "include: ${{ fromJSON(needs.changes.outputs.core_parts) }}" in text
            assert 'set -- $(python3 -I .github/ci.py share core "$PART" $ACCEPTANCE)' in text
        else:
            assert f"set -- ${{ACCEPTANCE:-$(python3 -I .github/ci.py folders integration acceptance -- {roots})}}" in text
        assert any(folder.startswith(r.rstrip("*")) for r in roots.split()) or "." in roots.split()
    assert "tests/unit" not in text


@pytest.mark.parametrize("folder, job, _", PLACES)
def test_a_pull_request_changing_an_acceptance_folder_runs_its_job(folder, job, _):
    """CI-05: the job's path filter sees the folder change."""
    probe = f"{folder}/test_x.py"
    assert any(re.fullmatch(_glob(p), probe) for p in filter_patterns(job)), job


def filter_patterns(name):
    """A path filter's patterns, its YAML aliases (- *shared) resolved from their anchors (&shared)."""
    filters = WORKFLOW[WORKFLOW.index("          filters: |"):WORKFLOW.index("\n  lint:")]
    found = re.search(rf"\n            {name}:( &\w+)?\n((?:              .*\n|\s*#.*\n)*)", filters)
    patterns = []
    for item in re.findall(r"^              - (\S+)", found[2], re.M):
        patterns += filter_patterns(re.search(rf"\n            (\w+): &{item[1:]}\n", filters)[1]) if item.startswith("*") else [item]
    return patterns


def _glob(pattern):
    """paths-filter's picomatch, as far as tests.yml uses it: ** any depth, * within a directory."""
    return re.escape(pattern).replace(r"\*\*", "\0").replace(r"\*", "[^/]*").replace("\0", ".*")


@pytest.mark.parametrize("lines", [[], ["\n"]])
def test_a_push_changing_nothing_runs_no_unit_tests(tmp_path, lines):
    """CI-09: a blank line from an empty diff is no file of no component (CI-18)."""
    root = tree(tmp_path, "src/broker/tests/unit/test_a.py", "tests/unit/test_architecture.py")
    got = ci.push(lines, root)
    assert got["unit"] == [] and got["vitest"] == []


# --- ci.changed (CI-06), ci.units (CI-05) --------------------------------------------------------------

@pytest.fixture
def repo(tmp_path, monkeypatch):
    """An empty repository in tmp_path, the cwd; returns a git runner and a commit helper."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    monkeypatch.setattr(os, "environ", env)

    def git(*a):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *a],
                              cwd=tmp_path, check=True, capture_output=True, text=True, env=env).stdout.strip()

    def commit(*files):
        for f in files:
            (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / f).write_text(f)
        git("add", "-A")
        git("commit", "-q", "--allow-empty", "-m", "c")
        return git("rev-parse", "HEAD")
    git("init", "-q", "-b", "main")
    monkeypatch.chdir(tmp_path)
    return git, commit


def test_changed_takes_the_push_against_the_head_before_it(repo):
    git, commit = repo
    commit("a.txt")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    before = commit("b.txt")
    commit("c.txt")
    assert ci.changed("main", before) == ["c.txt"]


def test_changed_on_a_new_branch_takes_the_commits_no_other_head_reaches(repo):
    git, commit = repo
    commit("a.txt")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    git("checkout", "-q", "-b", "feature")
    commit("b.txt")
    commit("c.txt")
    assert sorted(ci.changed("feature", "0" * 40)) == ["b.txt", "c.txt"]


def test_changed_after_a_force_push_takes_the_commits_the_old_head_does_not_reach(repo):
    git, commit = repo
    commit("a.txt")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    git("checkout", "-q", "-b", "feature")
    old = commit("old.txt")
    git("reset", "-q", "--hard", "main")
    commit("new.txt")
    assert ci.changed("feature", old) == ["new.txt"]


def test_changed_keeps_a_non_ascii_file_name_unquoted(repo):
    git, commit = repo
    commit("a.txt")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    before = git("rev-parse", "HEAD")
    commit("spec/Übersicht.md")
    assert ci.changed("main", before) == ["spec/Übersicht.md"]
    git("checkout", "-q", "-b", "feature")
    assert ci.changed("feature", "") == ["spec/Übersicht.md"]


def test_changed_with_no_other_head_takes_every_commit_a_root_one_with_all_its_files(repo):
    git, commit = repo
    commit("a.txt", "d/b.txt")
    commit("c.txt")
    assert sorted(ci.changed("main", "")) == ["a.txt", "c.txt", "d/b.txt"]


def test_changed_with_an_unreachable_old_head_warns_and_takes_more_not_fewer(repo, capsys):
    git, commit = repo
    commit("a.txt")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    git("checkout", "-q", "-b", "feature")
    commit("b.txt")
    assert ci.changed("feature", "1" * 40) == ["b.txt"]
    assert "::warning::" in capsys.readouterr().err


def test_units_prints_every_components_unit_folders(tmp_path, monkeypatch, capsys):
    tree(tmp_path, "src/broker/tests/unit/test_a.py", "plugins/x/tests/unit/test_b.py",
         "tests/unit/test_c.py", "src/other/tests/integration/test_d.py")
    monkeypatch.chdir(tmp_path)
    assert ci.main(["units"]) == 0
    out = dict(line.split("=", 1) for line in capsys.readouterr().out.splitlines())
    assert set(out) == {"unit", "vitest"}
    unit = out["unit"].split()
    for folder in ("src/broker/tests/unit", "plugins/x/tests/unit", "tests/unit"):
        assert folder in unit
    assert "src/other/tests/integration" not in out["unit"]
