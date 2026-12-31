"""Acceptance tests of the trace check between `research/`, `lab/` and the requirements (REQUIREMENTS.md,
"Tests in CI": CI-23; the traces of ORC-261, ORC-263, ORC-264, ORC-266), through the workflow job that runs
it as GitHub runs it: the workflow's triggers, the job's `if:` for each event, then its steps (a `uses:`
step's: none) in a small repository of their own, the job's result whether every step exits 0.

The traced repository: `research/assumptions.md` (`| ID | Page | Assumption | Status | Experiment |`, its
statuses `untested`, `doable`, `not doable`, `inconclusive`), experiments `lab/<NNN>-<slug>/README.md` that
begin with front matter (`tests: [ASM-nn, …]`, `verdict: confirmed | refuted | inconclusive`), and
requirements in the `REQUIREMENTS.md` and `SECURITY.md` of the root's `spec/` and of a component's (CMP-02) that cite `(PoC: lab/<NNN>-<slug>)`."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from ci_tree import PAGES
from test_ci_pull_request import condition, env_of, interpolate, jobs, mapping, run_script, scalar, steps

REPO = Path(__file__).resolve().parents[3]
WORKFLOWS = REPO / ".github/workflows"
JOB = "trace"

HEADER = "| ID | Page | Assumption | Status | Experiment |\n|----|------|------------|--------|------------|\n"


COMPONENTS = ["plugins/a-plugin", PAGES, "src/common", "src/services/a_service"]  # one of each depth that a component lies at (CMP-01)


def the_job() -> tuple[Path, str]:
    """The workflow that has the trace check's job (its key `trace`), and that job's text."""
    found = [(w, jobs(w.read_text())[JOB]) for w in sorted(WORKFLOWS.glob("*.yml")) if JOB in jobs(w.read_text())]
    assert found, f"no workflow under .github/workflows has a `{JOB}` job: CI runs no trace check (CI-23)"
    assert len(found) == 1, f"more than one workflow has a `{JOB}` job: {[str(w) for w, _ in found]}"
    return found[0]


def experiment(tests="[]", verdict="confirmed", front=True) -> str:
    head = f"---\ntests: {tests}\nverdict: {verdict}\n---\n\n" if front else ""
    return head + "# An experiment\n\n## Assumption\n\n> It works.\n"


def row(asm, status, exp="", page="orm.md") -> str:
    link = f"[{exp}](../{exp}/README.md)" if exp else ""
    return f"| {asm} | [{page}]({page}) | The ORM handles {asm}. | {status} | {link} |\n"


def consistent() -> dict:
    """A repository whose traces all hold: every status set by its experiment's verdict, an untested row
    linking none, an experiment on an assumption from elsewhere (`tests: []`), requirements citing only
    confirmed experiments."""
    return {
        "README.md": "# project\n",
        "research/orm.md": "**Feasibility:** open\n\n# ORM\n",
        "research/assumptions.md": "# Assumptions\n\n" + HEADER
        + row("ASM-01", "doable", "lab/001-orm")
        + row("ASM-02", "not doable", "lab/002-cache")
        + row("ASM-03", "inconclusive", "lab/003a-queue")
        + row("ASM-04", "untested"),
        "lab/README.md": "# Lab\n\n- [001-orm](001-orm/README.md)\n",
        "lab/001-orm/README.md": experiment("[ASM-01]", "confirmed"),
        "lab/001-orm/run.sh": "#!/bin/sh\necho ok\n",
        "lab/002-cache/README.md": experiment("[ASM-02]", "refuted"),
        "lab/003a-queue/README.md": experiment("[ASM-03]", "inconclusive"),
        "lab/003b-queue/README.md": experiment("[ASM-03]", "refuted"),
        "lab/004-task/README.md": experiment("[]", "confirmed"),
        "spec/REQUIREMENTS.md": "# Requirements\n\n- **ORM-01** The store shall keep rows. (PoC: lab/001-orm)\n"
                                "- **ORM-02** The store shall keep tables.\n",
        "spec/SECURITY.md": "# Security\n\n- **SEC-01** The task runner shall run alone. (PoC: lab/004-task)\n",
        **{f"{c}/spec/REQUIREMENTS.md": f"# Requirements\n\n- **ITS-0{n}** It shall keep rows. (PoC: lab/001-orm)\n" for n, c in enumerate(COMPONENTS)},
        **{f"{c}/spec/SECURITY.md": "# Security\n" for c in COMPONENTS},
    }


def check(tmp_path, files: dict, event="push", draft=False, branch="feature", ref_type="branch") -> tuple[bool | None, str]:
    """Run the trace job on a repository holding these files (and the repository's own `.github/`): None
    where its `if:` does not hold for the event, else whether it succeeded, and what its steps printed."""
    workflow, job = the_job()
    root = tmp_path / "repo"
    root.mkdir()
    shutil.copytree(REPO / ".github", root / ".github", ignore=shutil.ignore_patterns("spec"))  # whose requirements cite experiments of this repository's
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    github = {"event_name": event, "ref_name": branch if event == "push" else "1/merge", "ref_type": ref_type,
              "base_ref": "" if event == "push" else "main", "head_ref": "" if event == "push" else "feature",
              "event": {"before": "0" * 40, "repository": {"default_branch": "main"},
                        **({"pull_request": {"draft": draft}} if event == "pull_request" else {})}}
    context = {**dict(github=github), "steps": {}, "matrix": {}, "env": {}, "needs": {}}
    lines = job.splitlines()[1:]
    keys = mapping(lines)
    if "if" in keys and not condition(scalar(lines, keys["if"]), context):
        return None, ""
    context["env"] = env_of(lines, context)
    said, ran = "", 0
    for step in steps(job):
        skeys = mapping(step)
        if "run" not in skeys or ("if" in skeys and not condition(scalar(step, skeys["if"]), context)):
            continue
        env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "GITHUB_"))}
        env.update(context["env"], **env_of(step, context), GITHUB_EVENT_NAME=event, GITHUB_REPOSITORY="o/r",
                   GITHUB_WORKSPACE=str(root), GITHUB_OUTPUT=str(tmp_path / "out"), RUNNER_TEMP=str(tmp_path))
        done = subprocess.run(["bash", "-eo", "pipefail", "-c", interpolate(run_script(step), context)], cwd=root,
                              capture_output=True, text=True, env=env)
        said += done.stdout + done.stderr
        ran += 1
        if done.returncode != 0:
            return False, said
    assert ran, f"the `{JOB}` job of {workflow.name} runs no step of its own"
    return True, said


# --- when it runs ----------------------------------------------------------------------------------------------

def test_ci_23_the_trace_check_runs_on_every_push_and_pull_request_event():
    """CI-23: its workflow starts on a push to any branch (on the default one's the job does not run, CI-57: below), and on a pull request opened, reopened, pushed to or marked ready for
    review, with no `paths:` filter (GitHub's own diff would leave a run out)."""
    workflow, _ = the_job()
    text = workflow.read_text()
    on = text[text.index("\non:"):text.index("\njobs:")]
    assert "\n  push:" in on, f"{workflow.name} does not run on a push: {on}"
    assert "\n  pull_request:" in on, f"{workflow.name} does not run on a pull request: {on}"
    for kind in ("opened", "synchronize", "reopened", "ready_for_review"):
        assert kind in on, f"{workflow.name} does not run when a pull request is {kind}: {on}"
    assert "paths" not in on and "branches" not in on, f"{workflow.name} filters its events: {on}"


@pytest.mark.parametrize("event, draft", [("push", False), ("pull_request", False), ("pull_request", True)],
                         ids=["a push", "a ready pull request", "a draft pull request"])
def test_ci_23_the_trace_check_fails_a_broken_trace_on_each_event_a_draft_included(tmp_path, event, draft):
    """CI-23: the job runs, and fails, for each of these events, a draft pull request's included."""
    files = consistent()
    files["lab/001-orm/README.md"] = experiment("[ASM-09]", "confirmed")
    ok, said = check(tmp_path, files, event, draft)
    assert ok is not None, f"the trace check does not run on {event}{' (draft)' if draft else ''}"
    assert ok is False, f"the trace check passes a broken trace on {event}:\n{said}"


@pytest.mark.parametrize("branch, ref_type, runs", [("feature", "branch", True), ("main/x", "branch", True), ("main", "tag", True), ("main", "branch", False)])
def test_ci_23_ci_57_the_trace_check_runs_on_a_push_to_every_branch_but_the_default_one(tmp_path, branch, ref_type, runs):
    files = consistent()
    files["lab/001-orm/README.md"] = experiment("[ASM-09]", "confirmed")
    ok, said = check(tmp_path, files, branch=branch, ref_type=ref_type)
    assert ok is (False if runs else None), f"a push to the {ref_type} {branch}: {ok}\n{said}"


# --- where it passes -----------------------------------------------------------------------------------------

def test_ci_23_passes_on_a_repository_with_no_research_and_no_lab(tmp_path):
    """CI-23: none of the failures holds on a repository with no `research/` and no `lab/` (and no
    `spec/` at all)."""
    ok, said = check(tmp_path, {"README.md": "# project\n", "src/x.py": "x = 1\n"})
    assert ok is True, f"the trace check fails a repository with no research/ and no lab/:\n{said}"


def test_ci_23_passes_on_requirements_that_cite_no_poc(tmp_path):
    """CI-23: requirements and security requirements with no `(PoC: …)`, no `research/`, no `lab/`."""
    ok, said = check(tmp_path, {"spec/REQUIREMENTS.md": "# R\n\n- **A-01** The tool shall run.\n",
                                "spec/SECURITY.md": "# S\n\n- **SEC-01** The tool shall run alone.\n"})
    assert ok is True, f"the trace check fails requirements citing no PoC:\n{said}"


def test_ci_23_passes_where_every_trace_holds(tmp_path):
    """CI-23: every status mapped from its experiment's verdict (`confirmed` → `doable`, `refuted` → `not
    doable`, `inconclusive` → `inconclusive`), an `untested` row linking none, an experiment testing no
    `ASM` (`tests: []`), requirements citing only confirmed experiments."""
    ok, said = check(tmp_path, consistent())
    assert ok is True, f"the trace check fails a repository whose traces all hold:\n{said}"


def test_ci_23_passes_with_research_and_no_lab(tmp_path):
    """CI-23: a wiki whose assumptions are all `untested` (no experiment yet), and no `lab/`."""
    files = {"research/orm.md": "**Feasibility:** open\n",
             "research/assumptions.md": HEADER + row("ASM-01", "untested") + row("ASM-02", "untested")}
    ok, said = check(tmp_path, files)
    assert ok is True, f"the trace check fails a wiki of untested assumptions and no lab/:\n{said}"


def test_ci_23_passes_where_a_number_is_shared_but_names_no_two_experiments_alike(tmp_path):
    """CI-23: `025a-x` and `025b-y` (competing approaches, ORC-248) are no duplicates, nor is a directory
    that is not directly under `lab/`, nor a file there; an `ASM` ID a page names again is no second row."""
    files = consistent()
    files["lab/025a-x/README.md"] = experiment()
    files["lab/025b-y/README.md"] = experiment()
    files["lab/001-orm/001-data/README.md"] = "# Data\n"
    files["lab/001-notes.md"] = "# Notes\n"
    files["research/orm.md"] += "\nIt rests on ASM-01, and ASM-01 is `doable`.\n"
    ok, said = check(tmp_path, files)
    assert ok is True, f"the trace check takes these for duplicates:\n{said}"


def test_ci_23_an_example_citation_in_a_code_span_cites_nothing(tmp_path):
    """CI-23 with ORC-167, ORC-266: a requirement that shows the citation's form in a code span (as
    `spec/REQUIREMENTS.md` does, `(PoC: lab/003-slug)`) cites no experiment."""
    files = {"spec/REQUIREMENTS.md": "- **ORC-266** Cite it as ` (PoC: lab/<NNN>-<slug>)` "
                                     "(such as `- **AREA-nn** <EARS sentence>. (PoC: lab/003-slug)`).\n"}
    ok, said = check(tmp_path, files)
    assert ok is True, f"the trace check takes an example in a code span for a citation:\n{said}"


def test_ci_23_passes_on_this_repository(tmp_path):
    """CI-23: the repository's own `research/`, `lab/` and requirements, as they are."""
    files = {}
    listed = subprocess.run(["git", "ls-files", "research/*.md", "lab/*.md", "spec/*.md", "*/spec/*.md"], cwd=REPO, capture_output=True, text=True, check=True).stdout
    for p in filter(None, listed.splitlines()):
        files[p] = (REPO / p).read_text()
    ok, said = check(tmp_path, files)
    assert ok is True, f"the trace check fails on this repository:\n{said}"


# --- where it fails -----------------------------------------------------------------------------------------

def broken(name):
    """The consistent repository with one trace broken."""
    files = consistent()
    if name == "an experiment tests an ASM no row has":
        files["lab/004-task/README.md"] = experiment("[ASM-09]", "confirmed")
    elif name == "one of an experiment's ASMs has no row":
        files["lab/001-orm/README.md"] = experiment("[ASM-01, ASM-09]", "confirmed")
    elif name == "an experiment tests an ASM and there is no assumptions table":
        del files["research/assumptions.md"]
    elif name == "a row links an experiment that does not exist":
        files["research/assumptions.md"] = files["research/assumptions.md"].replace(
            row("ASM-01", "doable", "lab/001-orm"), row("ASM-01", "doable", "lab/009-gone"))
    elif name == "doable from a refuted experiment":
        files["lab/001-orm/README.md"] = experiment("[ASM-01]", "refuted")
    elif name == "not doable from a confirmed experiment":
        files["lab/002-cache/README.md"] = experiment("[ASM-02]", "confirmed")
    elif name == "inconclusive from a confirmed experiment":
        files["lab/003a-queue/README.md"] = experiment("[ASM-03]", "confirmed")
    elif name == "a row's experiment has no verdict":
        files["lab/001-orm/README.md"] = experiment(front=False)
    elif name == "an untested row links an experiment":
        files["research/assumptions.md"] = files["research/assumptions.md"].replace(
            row("ASM-04", "untested"), row("ASM-04", "untested", "lab/004-task"))
    elif name == "a doable row links no experiment":
        files["research/assumptions.md"] = files["research/assumptions.md"].replace(
            row("ASM-01", "doable", "lab/001-orm"), row("ASM-01", "doable"))
    elif name == "a not doable row links no experiment":
        files["research/assumptions.md"] = files["research/assumptions.md"].replace(
            row("ASM-02", "not doable", "lab/002-cache"), row("ASM-02", "not doable"))
    elif name == "an inconclusive row links no experiment":
        files["research/assumptions.md"] = files["research/assumptions.md"].replace(
            row("ASM-03", "inconclusive", "lab/003a-queue"), row("ASM-03", "inconclusive"))
    elif name == "a requirement cites an experiment that does not exist":
        files["spec/REQUIREMENTS.md"] += "- **ORM-03** The store shall shard. (PoC: lab/009-gone)\n"
    elif name == "a requirement cites a refuted experiment":
        files["spec/REQUIREMENTS.md"] += "- **ORM-03** The store shall cache. (PoC: lab/002-cache)\n"
    elif name == "a requirement cites an inconclusive experiment":
        files["spec/REQUIREMENTS.md"] += "- **ORM-03** The store shall queue. (PoC: lab/003a-queue)\n"
    elif name == "a requirement cites an experiment with no verdict":
        files["lab/005-raw/README.md"] = experiment(front=False)
        files["spec/REQUIREMENTS.md"] += "- **ORM-03** The store shall be raw. (PoC: lab/005-raw)\n"
    elif name == "a security requirement cites a refuted experiment":
        files["spec/SECURITY.md"] += "- **SEC-02** The cache shall be private. (PoC: lab/003b-queue)\n"
    elif name == "a security requirement cites an experiment that does not exist":
        files["spec/SECURITY.md"] += "- **SEC-02** The cache shall be private. (PoC: lab/009-gone)\n"
    elif name == "two rows have the same ASM ID":
        files["research/assumptions.md"] += row("ASM-04", "untested", page="cache.md")
    elif name in SAME_NUMBER:
        for d in SAME_NUMBER[name]:
            files[f"lab/{d}/README.md"] = experiment()
    else:
        raise AssertionError(name)
    return files


SAME_NUMBER = {
    "two experiments have the same number and no suffix": ("025-x", "025-y"),
    "two experiments have the same number and one a suffix": ("025-x", "025a-y"),
    "two experiments have the same number and the same suffix": ("025a-x", "025a-y"),
}

BROKEN = [
    "an experiment tests an ASM no row has",
    "one of an experiment's ASMs has no row",
    "an experiment tests an ASM and there is no assumptions table",
    "a row links an experiment that does not exist",
    "doable from a refuted experiment",
    "not doable from a confirmed experiment",
    "inconclusive from a confirmed experiment",
    "a row's experiment has no verdict",
    "an untested row links an experiment",
    "a doable row links no experiment",
    "a not doable row links no experiment",
    "an inconclusive row links no experiment",
    "a requirement cites an experiment that does not exist",
    "a requirement cites a refuted experiment",
    "a requirement cites an inconclusive experiment",
    "a requirement cites an experiment with no verdict",
    "a security requirement cites a refuted experiment",
    "a security requirement cites an experiment that does not exist",
    "two rows have the same ASM ID",
    *SAME_NUMBER,
]


@pytest.mark.parametrize("cited", ["lab/009-gone", "lab/002-cache"], ids=["one that does not exist", "a refuted one"])
@pytest.mark.parametrize("doc", ["REQUIREMENTS.md", "SECURITY.md"])
@pytest.mark.parametrize("component", COMPONENTS)
def test_ci_23_fails_where_a_component_s_requirement_cites_an_experiment_that_does_not_confirm_it(tmp_path, component, doc, cited):
    """CI-23, CMP-02: as the root's do, naming the file."""
    files = consistent()
    files[f"{component}/spec/{doc}"] += f"- **ITS-09** It shall cache. (PoC: {cited})\n"
    ok, said = check(tmp_path, files)
    assert ok is False and f"{component}/spec/{doc}" in said and cited in said, f"the trace check says of {component}/spec/{doc}:\n{said}"


@pytest.mark.parametrize("name", BROKEN)
def test_ci_23_fails_where_a_trace_is_broken(tmp_path, name):
    """CI-23: an `ASM` an experiment's front matter names that is no row's ID (ORC-264, ORC-261); a row
    linking an experiment that does not exist or whose verdict does not map to its status (ORC-263); a row
    not `untested` linking no experiment; a requirement (`spec/REQUIREMENTS.md`, `spec/SECURITY.md`) citing
    an experiment that does not exist or whose verdict is not `confirmed` (ORC-266); an `ASM` ID of more than
    one row; two directories under `lab/` with the same number, unless their suffixes differ (ORC-248). The same repository
    with that one trace whole passes (test_ci_23_passes_where_every_trace_holds)."""
    ok, said = check(tmp_path, broken(name))
    assert ok is False, f"the trace check passes where {name}:\n{said}"
