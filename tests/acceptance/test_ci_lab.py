"""Acceptance tests of how CI treats the PoC engineer's `lab/` (REQUIREMENTS.md, "Tests in CI": CI-13,
CI-22), through the workflows as CI runs them, in small repositories of their own: the lint job's
command (CI-13), the "What changed" job's push step and its `.github/ci.py units` (CI-22: no test kept
under `lab/` in any stage), each job's `if:` on a pull request changing `lab/` alone, and the Mermaid
check's file list (CI-22: CI reads `lab/`'s files only for the trace check, CI-23)."""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from acceptance import test_ci_mermaid as mermaid
from acceptance.test_ci_pull_request import Event, jobs, run_script, steps
from acceptance.test_ci_push import push

REPO = Path(__file__).resolve().parents[2]
TESTS = REPO / ".github/workflows/tests.yml"
LAB_FILES = ["lab/README.md", "lab/001-orm/README.md", "lab/001-orm/run.sh", "lab/001-orm/test_orm.py",
             "lab/001-orm/tests/unit/test_unit.py", "lab/001-orm/tests/integration/test_integ.py",
             "lab/001-orm/tests/acceptance/test_acc.py", "lab/002a-cache/src/web/tests/unit/x.test.ts"]
INTEGRATION_JOBS = ("core", "plugins-agents", "cross", "web", "image")


def under_lab(folders) -> list:
    return [f for f in folders if f == "lab" or f.startswith(("lab/", "./lab/"))]


# --- CI-13: lint the Python code outside lab/ -------------------------------------------------------------

def ruff() -> str:
    found = shutil.which("ruff") or str(Path(sys.executable).parent / "ruff")
    assert Path(found).exists(), "no ruff in the test environment"
    return found


def lint(tmp_path, files: dict) -> subprocess.CompletedProcess:
    """The lint job's command run in a small repository with the repository's pyproject.toml (its lint
    rules) and these files; `uv run … ruff` stands for the ruff of the test environment (the dev group's
    pin)."""
    root = tmp_path / "repo"
    root.mkdir()
    shutil.copy(REPO / "pyproject.toml", root / "pyproject.toml")
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    [script] = [run_script(s) for s in steps(jobs(TESTS.read_text())["lint"]) if run_script(s)]
    assert re.search(r"\bruff check\b", script), script
    script = re.sub(r"\buv run\b[^\n]*?\bruff\b", ruff(), script)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GITHUB_", "RUFF_"))}
    return subprocess.run(["bash", "-eo", "pipefail", "-c", script], cwd=root, capture_output=True, text=True, env=env)


UNUSED = "import os\n"  # F401 in ruff's default rule set, which pyproject.toml spells out
CLEAN = "x = 1\n"


def test_ci_13_lint_skips_python_code_under_lab(tmp_path):
    """CI-13: an experiment's code that breaks a lint rule (an unused import), with a dependency file of its
    own (ORC-249: its own pyproject.toml), fails no lint check."""
    done = lint(tmp_path, {"src/x.py": CLEAN, "lab/001-orm/orm.py": UNUSED, "lab/001-orm/pyproject.toml":
                           '[project]\nname = "orm"\nversion = "0"\n', "lab/tool.py": UNUSED})
    assert done.returncode == 0, f"lint fails on code under lab/:\n{done.stdout}{done.stderr}"


@pytest.mark.parametrize("path", ["src/x.py", "src/lab/x.py", "tests/lab/x.py", "labs/x.py"])
def test_ci_13_lint_still_checks_python_code_outside_lab(tmp_path, path):
    """CI-13: code outside the repository's `lab/` (a `lab` directory elsewhere included) still fails the
    lint check where a rule finds something."""
    done = lint(tmp_path, {path: UNUSED, "lab/001-orm/orm.py": CLEAN})
    assert done.returncode != 0, f"lint passes on an unused import in {path}:\n{done.stdout}{done.stderr}"


# --- CI-22: no test under lab/ in any stage -----------------------------------------------------------------

def test_ci_22_a_push_changing_lab_runs_no_test_kept_there(tmp_path):
    """CI-22: a push adding an experiment, with test files and `unit/`, `integration/` and `acceptance/`
    folders of its own, runs none of them: no unit or acceptance folder under `lab/`."""
    got = push(tmp_path, added=LAB_FILES)
    found = {k: under_lab(v) for k, v in got.items() if under_lab(v)}
    assert not found, f"a push changing lab/ runs tests kept there: {found}"


def test_ci_22_a_ready_pull_request_runs_no_unit_folder_under_lab(tmp_path):
    """CI-22: the unit tests a pull request that is not a draft runs (`.github/ci.py units`, every
    component's, CI-05) hold no folder under `lab/`, in a repository that keeps test folders there."""
    root = tmp_path / "repo"
    for f in ["src/broker/x.py", "src/broker/tests/unit/test_a.py", "tests/unit/test_t.py", *LAB_FILES]:
        (root / f).parent.mkdir(parents=True, exist_ok=True)
        (root / f).write_text("# x\n")
    (root / ".github").mkdir()
    shutil.copy(REPO / ".github/ci.py", root / ".github/ci.py")
    done = subprocess.run([sys.executable, "-I", ".github/ci.py", "units"], cwd=root, capture_output=True,
                          text=True, check=True)
    folders = [w for line in done.stdout.splitlines() for w in line.split("=", 1)[-1].split()]
    assert "src/broker/tests/unit" in folders, done.stdout
    assert not under_lab(folders), f"a ready pull request runs unit folders under lab/: {done.stdout}"


@pytest.mark.parametrize("draft", [False, True], ids=["ready", "a draft"])
def test_ci_22_a_pull_request_changing_lab_alone_runs_no_integration_or_acceptance_tests(tmp_path, draft):
    """CI-22: `lab/` is no component (CI-01): a pull request changing files under it alone starts none of the
    jobs that run integration and acceptance tests."""
    event = Event(tmp_path, LAB_FILES, draft=draft)
    running = [name for name in INTEGRATION_JOBS if event.runs(name)]
    assert not running, f"a pull request changing lab/ alone runs {running}"


def test_ci_22_a_push_changing_a_markdown_file_under_lab_parses_no_mermaid_block_there(tmp_path):
    """CI-22: CI reads `lab/`'s files only for the trace check: a push changing `lab/001-orm/README.md`
    (with a mermaid block) and `docs/a.md` parses `docs/a.md` alone."""
    root = mermaid.history(tmp_path)
    mermaid.on(root, "feature", "main")
    before = mermaid.change(root, "src/x.py")
    mermaid.publish(tmp_path, root)
    for f in ("lab/README.md", "lab/001-orm/README.md"):
        (root / f).parent.mkdir(parents=True, exist_ok=True)
        (root / f).write_text(mermaid.DIAGRAM)
    mermaid.git(root, "add", "-A")
    mermaid.git(root, "commit", "-q", "-m", "an experiment")
    mermaid.change(root, "docs/a.md")
    got = mermaid.push(tmp_path, root, "feature", before)
    assert got == {"docs/a.md"}, f"a push changing lab/ and docs/a.md parses {got}"


def test_ci_22_a_ready_pull_request_changing_a_markdown_file_under_lab_parses_no_mermaid_block_there(tmp_path):
    """CI-22: a pull request that is not a draft changing `lab/001-orm/README.md` and `docs/a.md` parses
    `docs/a.md` alone."""
    root = mermaid.history(tmp_path)
    mermaid.on(root, "feature", "main")
    (root / "lab/001-orm").mkdir(parents=True)
    (root / "lab/001-orm/README.md").write_text(mermaid.DIAGRAM)
    mermaid.git(root, "add", "-A")
    mermaid.git(root, "commit", "-q", "-m", "an experiment")
    mermaid.change(root, "docs/a.md")
    got = mermaid.pull_request(tmp_path, root, draft=False)
    assert got == {"docs/a.md"}, f"a pull request changing lab/ and docs/a.md parses {got}"
