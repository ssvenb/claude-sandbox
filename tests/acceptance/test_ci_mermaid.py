"""Acceptance tests of the Mermaid check (REQUIREMENTS.md, "Tests in CI": CI-14, CI-15, CI-16), through
.github/workflows/mermaid.yml as GitHub runs it: the job's `if:`, then its steps (a `uses:` step's: none)
up to the one that lists the Markdown files to parse, run in a clone of a small repository of their own as
actions/checkout makes it; which files the parsing step would parse (none where it does not run) is what
the check covers. A push goes to a bare `origin`, as in test_ci_push.py's CI-06 tests (a force-push's old
head stays there, reachable from no branch, absent from the clone)."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from acceptance.ci_tree import gh_of_runs
from acceptance.test_ci_pull_request import condition, env_of, interpolate, jobs, mapping, run_script, scalar, steps

REPO = Path(__file__).resolve().parents[2]
WORKFLOW = REPO / ".github/workflows/mermaid.yml"
ZERO = "0" * 40
DIAGRAM = "# doc\n\n```mermaid\nflowchart LR\n  a --> b\n```\n"
DOCS = ["README.md", "docs/a.md", "docs/b.md", "docs/x.md", "docs/i.md", "spec/models/ci/README.md",
        "spec/models/other/README.md", "plugins/x/spec/models/its/README.md", "src/services/x/spec/models/its/README.md",
        "lab/001-x/spec/models/its/README.md"]
MODELS = {"spec/models/ci/README.md", "spec/models/other/README.md", "plugins/x/spec/models/its/README.md", "src/services/x/spec/models/its/README.md"}


def git(root, *args) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "GITHUB_"))}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args],
                          cwd=root, check=True, capture_output=True, text=True, env=env).stdout.strip()


def history(tmp_path) -> Path:
    """The small repository on `main`: Markdown files with a mermaid block each, the models' READMEs, a
    Python file, the CI script and the Mermaid check's workflow."""
    root = tmp_path / "repo"
    for f in DOCS:
        (root / f).parent.mkdir(parents=True, exist_ok=True)
        (root / f).write_text(DIAGRAM)
    (root / "src").mkdir(exist_ok=True)
    (root / "src/x.py").write_text("# x\n")
    (root / ".github/workflows").mkdir(parents=True)
    shutil.copy(REPO / ".github/ci.py", root / ".github/ci.py")
    shutil.copy(WORKFLOW, root / ".github/workflows/mermaid.yml")
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    return root


def on(root, branch, start=None):
    git(root, "checkout", "-q", *(["-b", branch, start] if start else [branch]))


def change(root, *files) -> str:
    for f in files:
        with open(root / f, "a") as out:
            out.write("\n<!-- changed -->\n")
    git(root, "commit", "-q", "-am", f"change {' '.join(files)}")
    return git(root, "rev-parse", "HEAD")


def publish(tmp_path, root) -> Path:
    bare = tmp_path / "origin.git"
    if not bare.exists():
        git(tmp_path, "init", "-q", "--bare", str(bare))
        git(bare, "config", "uploadpack.allowAnySHA1InWant", "true")
    git(root, "push", "-q", "--force", f"file://{bare}", "refs/heads/*:refs/heads/*")
    return bare


def clone(tmp_path, root, branch) -> Path:
    """CI's checkout (fetch-depth 0): every branch a remote-tracking ref, `branch` the one local branch."""
    bare = publish(tmp_path, root)
    ci = tmp_path / "ci"
    git(tmp_path, "clone", "-q", "--no-checkout", f"file://{bare}", str(ci))
    git(ci, "checkout", "-q", "-B", branch, f"origin/{branch}")
    for ref in git(ci, "for-each-ref", "--format=%(refname:short)", "refs/heads").split():
        if ref != branch:
            git(ci, "branch", "-q", "-D", ref)
    return ci


def parsed(tmp_path, ci, github, more=None) -> set:
    """The Markdown files the check parses for this event, run in the clone `ci`: none where its job's or
    its parsing step's `if:` does not hold."""
    [(name, job)] = jobs(WORKFLOW.read_text()).items()
    lines = job.splitlines()[1:]
    keys = mapping(lines)
    context = {**dict(github=github), "steps": {}, "matrix": {}, "env": {}, "needs": {}}
    if "if" in keys and not condition(scalar(lines, keys["if"]), context):
        return set()
    temp = tmp_path / "runner_temp"
    temp.mkdir()
    for step in steps(job):
        skeys = mapping(step)
        sid = scalar(step, skeys["id"]) if "id" in skeys else None
        name_ = scalar(step, skeys["name"]) if "name" in skeys else ""
        if "if" in skeys and not condition(scalar(step, skeys["if"]), context):
            if sid:
                context["steps"][sid] = {"outputs": {}}
            continue
        if "run" not in skeys:
            continue
        if "parse" in name_.lower():  # the parsing step itself runs: what it is given
            listed = context["steps"].get("files", {}).get("outputs", {}).get("list", "")
            return set(filter(None, Path(listed).read_text().split("\0"))) if listed else set()
        if "install" in name_.lower():
            continue  # npm, from the network
        output = tmp_path / "github_output"
        output.write_text("")
        env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "GITHUB_"))}
        env.update(env_of(step, context), GITHUB_OUTPUT=str(output), RUNNER_TEMP=str(temp),
                   GITHUB_EVENT_NAME=github["event_name"], GITHUB_REF_NAME=github["ref_name"],
                   GITHUB_REPOSITORY="o/r", PATH=f"{tmp_path / 'bin'}:{os.environ['PATH']}", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        env.update(more or {})
        done = subprocess.run(["bash", "-eo", "pipefail", "-c", interpolate(run_script(step), context)], cwd=ci,
                              capture_output=True, text=True, env=env)
        assert done.returncode == 0, done.stdout + done.stderr
        if sid:
            context["steps"][sid] = {"outputs": dict(line.split("=", 1) for line in output.read_text().splitlines()
                                                     if "=" in line)}
    return set()


def push(tmp_path, root, branch, before, runs=()) -> set:
    ci = clone(tmp_path, root, branch)
    github = {"event_name": "push", "ref_name": branch, "base_ref": "",
              "event": {"repository": {"default_branch": "main"}}, "token": "t"}
    return parsed(tmp_path, ci, github, gh_of_runs(tmp_path / "bin", runs or ([(before, "success")] if before.strip("0") else []), "mermaid.yml", branch))


def pull_request(tmp_path, root, draft) -> set:
    """A pull request from `feature` (checked out) into main."""
    ci = clone(tmp_path, root, "feature")
    github = {"event_name": "pull_request", "ref_name": "1/merge", "base_ref": "main", "head_ref": "feature",
              "event": {"before": None, "repository": {"default_branch": "main"},
                        "pull_request": {"draft": draft, "base": {"sha": git(ci, "rev-parse", "origin/main"),
                                                                  "ref": "main"}}}}
    return parsed(tmp_path, ci, github)


# --- CI-14: on a push and on a pull request that is not a draft; on no draft's event ----------------------

@pytest.mark.parametrize("draft", [False, True], ids=["ready", "a draft"])
def test_ci_14_a_pull_request_parses_its_markdown_files_unless_a_draft(tmp_path, draft):
    """CI-14 (with CI-15: against its base, CI-07): a ready pull request parses the Markdown files it
    changes; a draft's event parses no Mermaid block."""
    root = history(tmp_path)
    on(root, "feature", "main")
    change(root, "docs/a.md", "src/x.py")
    got = pull_request(tmp_path, root, draft)
    if draft:
        assert got == set(), f"a draft pull request's event parses {got}"
    else:
        assert got == {"docs/a.md"}, f"a ready pull request changing docs/a.md parses {got}"


def test_ci_14_a_push_parses_the_markdown_files_it_changes_and_leaves_in_place(tmp_path):
    """CI-14: a later push to a branch changing docs/a.md and deleting docs/b.md parses docs/a.md alone."""
    root = history(tmp_path)
    on(root, "feature", "main")
    before = change(root, "src/x.py")
    publish(tmp_path, root)
    change(root, "docs/a.md")
    git(root, "rm", "-q", "docs/b.md")
    git(root, "commit", "-q", "-m", "delete b")
    got = push(tmp_path, root, "feature", before)
    assert got == {"docs/a.md"}, f"a push changing docs/a.md and deleting docs/b.md parses {got}"


# --- CI-15: what a push changes, as CI-06 takes it --------------------------------------------------------

def test_ci_15_a_later_push_parses_only_what_it_changes_against_the_branchs_head_before_it(tmp_path):
    """CI-15 (CI-06): the branch's earlier push changed docs/x.md; this one docs/a.md alone."""
    root = history(tmp_path)
    on(root, "feature", "main")
    before = change(root, "docs/x.md")
    publish(tmp_path, root)
    change(root, "docs/a.md")
    got = push(tmp_path, root, "feature", before)
    assert got == {"docs/a.md"}, f"a later push changing docs/a.md parses {got}"


def test_ci_15_a_new_branchs_push_parses_only_what_its_own_commits_change(tmp_path):
    """CI-15 (CI-06): a new branch cut from `integ` (which changed docs/i.md, already pushed) changing
    docs/a.md: integ's commit is no commit of the push, not merged into main though it is."""
    root = history(tmp_path)
    on(root, "integ", "main")
    change(root, "docs/i.md")
    publish(tmp_path, root)
    on(root, "feature", "integ")
    change(root, "docs/a.md")
    got = push(tmp_path, root, "feature", ZERO)
    assert got == {"docs/a.md"}, f"a new branch off integ changing docs/a.md parses {got}"


@pytest.mark.parametrize("ended, takes", [(("cancelled",), True), (("failure", False), True), (("failure",), False)], ids=["cancelled", "failed before it knew which files", "a block did not parse"])
def test_ci_15_what_a_push_changed_whose_run_did_not_finish_the_next_one_parses_too(tmp_path, ended, takes):
    """CI-15 (CI-06): the earlier push changed docs/b.md; this one docs/a.md."""
    root = history(tmp_path)
    on(root, "feature", "main")
    first = change(root, "src/x.py")
    second = change(root, "docs/b.md")
    publish(tmp_path, root)
    change(root, "docs/a.md")
    got = push(tmp_path, root, "feature", "", runs=[(second, *ended), (first, "success")])
    assert got == ({"docs/a.md", "docs/b.md"} if takes else {"docs/a.md"}), got


def test_ci_15_a_force_push_parses_only_the_commits_its_old_head_does_not_reach(tmp_path):
    """CI-15 (CI-06): `feature` was pushed changing docs/x.md, then docs/b.md; the force-push replaces the
    second commit with one changing docs/a.md. Its old head, absent from CI's clone, still counts."""
    root = history(tmp_path)
    on(root, "feature", "main")
    change(root, "docs/x.md")
    before = change(root, "docs/b.md")
    publish(tmp_path, root)
    git(root, "reset", "-q", "--hard", "HEAD~1")
    change(root, "docs/a.md")
    got = push(tmp_path, root, "feature", before)
    assert got == {"docs/a.md"}, f"a force-push replacing a commit with one changing docs/a.md parses {got}"


# --- CI-16: a change to the check's workflow re-parses every model's README -------------------------------

def test_ci_16_a_push_changing_the_mermaid_workflow_parses_every_models_readme(tmp_path):
    """CI-16: the root's and each component's (CMP-02), on a later push changing .github/workflows/mermaid.yml (and docs/a.md)."""
    root = history(tmp_path)
    on(root, "feature", "main")
    before = change(root, "src/x.py")
    publish(tmp_path, root)
    change(root, ".github/workflows/mermaid.yml", "docs/a.md")
    got = push(tmp_path, root, "feature", before)
    assert got == MODELS | {"docs/a.md"}, f"a push changing the Mermaid check's workflow parses {got}"


@pytest.mark.parametrize("draft", [False, True], ids=["ready", "a draft"])
def test_ci_16_a_pull_request_changing_the_mermaid_workflow_parses_every_models_readme_unless_a_draft(tmp_path, draft):
    """CI-16: a pull request that is not a draft changing the workflow; a draft's event parses nothing."""
    root = history(tmp_path)
    on(root, "feature", "main")
    change(root, ".github/workflows/mermaid.yml")
    got = pull_request(tmp_path, root, draft)
    assert got == (set() if draft else MODELS), f"a {'draft' if draft else 'ready'} pull request changing the workflow parses {got}"


def test_ci_16_a_new_branch_off_a_branch_that_changed_the_workflow_parses_no_models_readme(tmp_path):
    """CI-16 with CI-15: a new branch cut from `integ`, which changed the workflow (already pushed), whose
    own commit changes src/x.py: the push does not change the workflow."""
    root = history(tmp_path)
    on(root, "integ", "main")
    change(root, ".github/workflows/mermaid.yml")
    publish(tmp_path, root)
    on(root, "feature", "integ")
    change(root, "src/x.py")
    got = push(tmp_path, root, "feature", ZERO)
    assert got == set(), f"a new branch whose own commit changes src/x.py parses {got}"


def test_ci_15_an_amended_commit_force_pushed_with_the_same_files_is_parsed(tmp_path):
    """CI-15 (CI-06): `feature`'s one commit changed docs/a.md; amended (its message alone) and
    force-pushed, the new commit still changes docs/a.md against its parent, though the old and new heads
    hold the same files. The workflow runs for the push at all (no `paths:` filter on GitHub's own diff
    leaves it out) and parses docs/a.md."""
    root = history(tmp_path)
    on(root, "feature", "main")
    before = change(root, "docs/a.md")
    publish(tmp_path, root)
    git(root, "commit", "-q", "--amend", "-m", "amended")
    text = WORKFLOW.read_text()
    on_ = text[text.index("\non:\n"):text.index("\njobs:\n")]
    assert "paths" not in on_, f"the workflow's triggers filter on GitHub's own diff, not CI-06's: {on_}"
    got = push(tmp_path, root, "feature", before)
    assert got == {"docs/a.md"}, f"an amended commit changing docs/a.md, force-pushed, parses {got}"
