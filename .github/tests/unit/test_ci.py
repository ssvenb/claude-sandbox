"""The tests in CI (.github/spec/REQUIREMENTS.md, "Tests in CI"): .github/ci.py, which picks what a push and a pull request run. On small trees of their own, whose components are
called after nobody's; what the workflows make of it is the acceptance tests' (../acceptance/test_ci_*.py)."""
import importlib.util
import json
import os
import subprocess
import sys

import pytest

from support.harness import REPO

SCRIPT = REPO / ".github/ci.py"
_spec = importlib.util.spec_from_file_location("ci", SCRIPT)
ci = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ci)


def tree(tmp_path, *files, **manifests):
    """A repository of these files, empty but for the manifests, with this one's rules of who may use whom."""
    (tmp_path / "tests/unit").mkdir(parents=True, exist_ok=True)
    (tmp_path / ci.RULES).write_text((REPO / ci.RULES).read_text())
    for f in files:
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / f).write_text(json.dumps(manifests.get(f.split("/")[1], {})) if f.endswith(".json") else "")
    return tmp_path


@pytest.mark.parametrize("path, folder", [
    ("src/broker/tests/acceptance/test_a.py", "src/broker/tests/acceptance"),
    ("tests/acceptance/deep/test_b.py", "tests/acceptance"),
    ("plugins/x/tests/unit/test_acceptance.py", None),  # a file named so is no folder
    ("acceptance", None),
])
def test_a_path_lies_in_its_acceptance_folder(path, folder):
    assert ci.folder(path) == folder


@pytest.mark.parametrize("path, component", [
    ("src/broker/x.py", "src/broker"), ("src/services/a/host/x.py", "src/services/a"), ("src/interfaces/plugin/host/x.py", "src/interfaces/plugin"),
    ("plugins/x/page/a.tsx", "plugins/x"), ("agents/y/agent.py", "agents/y"), ("drivers/z/main.py", "drivers/z"), (f"{ci.PAGES}/src/App.tsx", ci.PAGES),
    ("tests/support/harness.py", None), ("pyproject.toml", None), ("run.sh", None), ("spec/REQUIREMENTS.md", None), ("plugins/README.md", None),
    (".github/ci.py", ".github"), (".github/workflows/tests.yml", ".github"), ("examples/roles/r.json", "examples"), ("examples/README.md", "examples"), (".gitignore", None),
])
def test_each_path_belongs_to_its_component(path, component):
    """CMP-01; None: the root's."""
    assert ci.component(path) == component


@pytest.mark.parametrize("path, shared", [
    ("conftest.py", True), ("tests/support/harness.py", True), ("tests/stubs/fake_docker.py", True),
    ("src/broker/tests/conftest.py", False), ("tests/unit/test_a.py", False), ("tests/supporting.py", False),
])
def test_the_shared_test_harness_is_the_root_conftest_and_tests_support_and_stubs(path, shared):
    """CI-08, CI-17."""
    assert ci.harness(path) is shared


def test_a_push_runs_the_unit_tests_of_the_components_it_changes_and_no_others(tmp_path):
    """CI-03: pytest's and the page test runner's folders; none for a component's documents."""
    root = tree(tmp_path, "src/broker/tests/unit/test_a.py", "src/common/tests/unit/test_b.py", "plugins/a/tests/unit/test_c.py", "plugins/a/tests/unit/page.test.tsx",
                "plugins/b/tests/integration/test_d.py", "tests/unit/test_e.py")
    got = ci.push(["src/broker/x.py\n", "plugins/a/page/X.tsx\n", "plugins/b/plugin.py\n", "src/common/spec/REQUIREMENTS.md\n"], root)
    assert (got["unit"], got["vitest"]) == (["src/broker/tests/unit", "plugins/a/tests/unit"], ["plugins/a/tests/unit"])  # b has none


def test_every_component_is_found_the_folders_of_the_root_s_that_are_one_too(tmp_path):
    """CMP-01."""
    root = tree(tmp_path, ".github/ci.py", "examples/README.md", "plugins/a/plugin.py", "src/services/s/x.py", "src/common/x.py", "docs/x.md", ".hidden/x")
    assert sorted(ci.every_component(root)) == [".github", "examples", "plugins/a", "src/common", "src/services/s"]


@pytest.mark.parametrize("c", [".github", "examples"])
def test_a_change_of_ci_s_files_or_the_examples_alone_runs_their_own_tests_alone(tmp_path, c):
    """CI-03, CI-05, CI-54, CI-60, SPEC-10."""
    root = tree(tmp_path, "tests/unit/test_e.py", "tests/acceptance/test_e.py", "src/common/tests/unit/test_c.py", *(f"{one}/tests/{kind}/test_x.py" for one in (".github", "examples") for kind in ("unit", "integration", "acceptance")))
    path = {".github": ".github/workflows/tests.yml", "examples": "examples/roles/r.json"}[c]
    assert ci.push([f"{path}\n"], root)["unit"] == [f"{c}/tests/unit"]
    got = ci.pull([f"{path}\n"], root)
    assert (got["unit"], [p["tests"] for p in json.loads(got["tests"])]) == ([f"{c}/tests/unit"], [f"{c}/tests/integration {c}/tests/acceptance"])
    assert (got["image"], got["installers"], got["commands"], got["spec"]) == ([], [], [], [])


def test_any_other_file_of_a_pull_request_has_the_commands_checked(tmp_path):
    """CI-60: but a Markdown file."""
    root = tree(tmp_path, ".github/ci.py")
    assert ci.pull([".github/ci.py\n", "README.md\n"], root)["commands"] == []
    assert ci.pull([".github/ci.py\n", "run.sh\n"], root)["commands"] == ["true"] and ci.push(["run.sh\n"], root)["commands"] == []


def test_a_push_changing_a_file_of_the_root_runs_the_unit_tests_across_components(tmp_path):
    """CI-18: only those, and no component's (CI-08)."""
    got = ci.push(["install.sh\n"], tree(tmp_path, "src/broker/tests/unit/test_a.py", "tests/unit/test_e.py"))
    assert (got["unit"], got["vitest"]) == (["tests/unit"], [])


def test_a_push_changing_the_shared_harness_runs_every_components_unit_tests(tmp_path):
    """CI-17: over CI-08."""
    root = tree(tmp_path, "src/broker/tests/unit/test_a.py", "plugins/a/tests/unit/test_c.py", "agents/c/tests/unit/test_d.py", "tests/unit/test_e.py", "spec/tests/test_check.py")
    for changed in (["conftest.py\n"], ["tests/stubs/x.py\n", "src/broker/x.py\n"]):
        assert sorted(ci.push(changed, root)["unit"]) == ["agents/c/tests/unit", "plugins/a/tests/unit", "src/broker/tests/unit", "tests/unit"]


def test_a_push_runs_no_acceptance_tests_and_no_unit_tests_for_the_acceptance_folders_it_changes(tmp_path):
    """CI-09, CI-10: a component's, the root's, the model check's and what a component shows in the image."""
    changed = [f"{folder}/test_a.py" for folder in ("src/broker/tests/acceptance", "plugins/a/tests/acceptance/image", "tests/acceptance", "spec/tests/acceptance")]
    got = ci.push([f"{path}\n" for path in changed], tree(tmp_path, *changed, "src/broker/tests/unit/test_u.py", "plugins/a/tests/unit/test_u.py", "tests/unit/test_e.py"))
    assert (got["unit"], got["vitest"], got["tests"], got["pages"], got["image"]) == ([], [], "[]", "[]", [])


@pytest.mark.parametrize("lines", [[], ["\n"], ["CLAUDE.md\n", "spec/REQUIREMENTS.md\n"]])
def test_a_push_changing_nothing_or_markdown_files_of_the_root_runs_no_tests(tmp_path, lines):
    """CI-09, CI-18."""
    got = ci.push(lines, tree(tmp_path, "src/broker/tests/unit/test_a.py", "tests/unit/test_e.py"))
    assert (got["unit"], got["vitest"], got["tests"]) == ([], [], "[]")


def test_a_ready_pull_request_runs_what_is_built_on_what_it_changes_and_for_a_plugin_that_alone(tmp_path):
    """CI-05, CI-53, CI-54: by the rules and by the manifests' `builtOn`."""
    root = tree(tmp_path, "plugins/on/plugin.json", "plugins/apart/plugin.json", "drivers/d/driver.json", "tests/unit/test_e.py",
                *(f"{c}/tests/unit/test_x.py" for c in ("plugins/on", "plugins/apart", "drivers/d", "src/orchestration", "src/services/s", "src/interfaces/service", "src/interfaces/plugin", "src/interfaces/driver")), on={"builtOn": "drivers/d"})
    assert ci.pull(["drivers/d/main.py\n"], root)["unit"] == ["drivers/d/tests/unit", "plugins/on/tests/unit"]
    assert ci.pull(["plugins/on/plugin.py\n"], root)["unit"] == ["plugins/on/tests/unit"]
    core = ci.pull(["src/orchestration/host/x.py\n"], root)
    assert {"src/interfaces/driver/tests/unit", "drivers/d/tests/unit", "plugins/apart/tests/unit", "tests/unit"} <= set(core["unit"]) and core["installers"] == ["true"]


def test_the_model_check_is_given_the_components_whose_documents_change_or_all_for_the_roots(tmp_path):
    """SPEC-10."""
    root = tree(tmp_path, "plugins/a/spec/REQUIREMENTS.md", "spec/REQUIREMENTS.md")
    assert ci.push(["plugins/a/spec/REQUIREMENTS.md\n"], root)["spec"] == ["plugins/a"]
    assert ci.push(["spec/tests/acceptance/test_coverage.py\n"], root)["spec"] == ["all"] and ci.push(["run.sh\n"], root)["spec"] == []


@pytest.mark.parametrize("path, lint, trace", [
    ("src/broker/x.py", True, False), ("uv.lock", True, False), (".github/trace.py", True, True), ("lab/001-x/x.py", False, True), ("research/assumptions.md", False, True),
    ("plugins/a/spec/SECURITY.md", False, True), ("spec/REQUIREMENTS.md", False, True), ("plugins/a/REQUIREMENTS.md", False, False), ("CLAUDE.md", False, False),
])
def test_the_lint_and_the_trace_check_run_where_what_they_read_changes(tmp_path, path, lint, trace):
    """CI-13, CI-23: on each event; of a draft nothing else is said (CI-11)."""
    wanted = {"lint": ["true"] * lint, "trace": ["true"] * trace}
    root = tree(tmp_path, "src/broker/x.py")
    assert ci.draft([f"{path}\n"], root) == wanted
    for event in (ci.push, ci.pull):
        assert {name: its for name, its in event([f"{path}\n"], root).items() if name in wanted} == wanted


def test_the_script_writes_github_outputs(tmp_path):
    tree(tmp_path, "plugins/a/tests/acceptance/test_t.py", "plugins/a/tests/unit/test_x.py")
    done = subprocess.run([sys.executable, "-I", str(SCRIPT), "push"], cwd=tmp_path, capture_output=True, text=True, check=True, input="plugins/a/tests/acceptance/test_t.py\nplugins/a/plugin.py\n")
    said = dict(line.split("=", 1) for line in done.stdout.splitlines())
    assert said["unit"] == "plugins/a/tests/unit" and said["vitest"] == "" and said["tests"] == "[]"


def test_units_prints_every_components_unit_folders(tmp_path, monkeypatch, capsys):
    """CI-47."""
    monkeypatch.chdir(tree(tmp_path, "src/broker/tests/unit/test_a.py", "plugins/x/tests/unit/test_b.py", "tests/unit/test_c.py", "src/common/tests/integration/test_d.py"))
    assert ci.main(["units"]) == 0
    out = dict(line.split("=", 1) for line in capsys.readouterr().out.splitlines())
    assert sorted(out["unit"].split()) == ["plugins/x/tests/unit", "src/broker/tests/unit", "tests/unit"] and out["vitest"] == ""


# --- ci.changed (CI-06) --------------------------------------------------------------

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


@pytest.fixture
def since(monkeypatch):
    """since(branch, last): what a push to `branch` changes where `last` is its last commit whose run finished, None for none."""
    def ask(branch, last):
        monkeypatch.setattr(ci, "last_finished", lambda branch_, chooses: last)
        return ci.changed(branch, "What changed")
    return ask


def test_changed_takes_the_push_against_the_last_commit_whose_run_finished(repo, since):
    git, commit = repo
    commit("a.txt")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    before = commit("b.txt")
    commit("c.txt")
    assert since("main", before) == ["c.txt"]


def test_changed_on_a_new_branch_takes_the_commits_no_other_head_reaches(repo, since):
    git, commit = repo
    commit("a.txt")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    git("checkout", "-q", "-b", "feature")
    commit("b.txt")
    commit("c.txt")
    assert sorted(since("feature", None)) == ["b.txt", "c.txt"]


def test_changed_after_a_force_push_takes_the_commits_the_old_head_does_not_reach(repo, since):
    git, commit = repo
    commit("a.txt")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    git("checkout", "-q", "-b", "feature")
    old = commit("old.txt")
    git("reset", "-q", "--hard", "main")
    commit("new.txt")
    assert since("feature", old) == ["new.txt"]


def test_changed_keeps_a_non_ascii_file_name_unquoted(repo, since):
    git, commit = repo
    commit("a.txt")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    before = git("rev-parse", "HEAD")
    commit("spec/Übersicht.md")
    assert since("main", before) == ["spec/Übersicht.md"]
    git("checkout", "-q", "-b", "feature")
    assert since("feature", None) == ["spec/Übersicht.md"]


def test_changed_with_no_other_head_takes_every_commit_a_root_one_with_all_its_files(repo, since):
    git, commit = repo
    commit("a.txt", "d/b.txt")
    commit("c.txt")
    assert sorted(since("main", None)) == ["a.txt", "c.txt", "d/b.txt"]


def test_changed_with_an_unreachable_last_commit_warns_and_takes_more_not_fewer(repo, since, capsys):
    git, commit = repo
    commit("a.txt")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    git("checkout", "-q", "-b", "feature")
    commit("b.txt")
    assert since("feature", "1" * 40) == ["b.txt"]
    assert "::warning::" in capsys.readouterr().err


def test_the_last_commit_whose_run_finished_is_none_that_was_cancelled_or_failed_before_it_chose(tmp_path, monkeypatch):
    """CI-06: what a cancelled run left untested the next one tests. Asked of a stand-in `gh`."""
    def run(sha, conclusion, status="completed"):
        return {"id": sha, "head_sha": sha, "status": status, "conclusion": conclusion}
    runs = [run("e", None, "in_progress"), run("d", "cancelled"), run("c", "failure"), run("b", "failure"), run("a", "success")]
    chose = {"c": "failure", "b": "success"}  # how the job that chooses the tests ended
    answers = {"repos/o/r/actions/workflows/tests.yml/runs": {"workflow_runs": runs},
               **{f"repos/o/r/actions/runs/{sha}/jobs": {"jobs": [{"name": "What changed", "conclusion": how, "steps": []}]} for sha, how in chose.items()}}
    gh = tmp_path / "gh"
    gh.write_text(f"#!{sys.executable}\nimport json, sys\nanswers = {answers!r}\nprint(json.dumps(next(answers[a] for a in sys.argv if a in answers)))\n")
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setenv("GITHUB_WORKFLOW_REF", "o/r/.github/workflows/tests.yml@refs/heads/x")
    assert ci.last_finished("x", "What changed") == "b"
