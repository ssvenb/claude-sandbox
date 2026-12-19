"""Acceptance tests of who owns what lies under `.github/` in the example roles (ORC-135, ORC-138,
ORC-140, ORC-143), through the role files `examples/roles/*.json`: the token's push paths
(`allowedPaths`, `deniedPaths`, globs where `**` spans directories) and the briefing, bullet by bullet."""
import glob
import json
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
GITHUB = re.compile(r"`\.github/(\*\*)?`")  # `.github/` itself, not `.github/workflows/` alone


def role(name) -> dict:
    return json.loads((REPO / f"examples/roles/{name}.json").read_text())[name]


def token(name) -> dict:
    [t] = role(name)["groupSettings"]["personal"]["plugins"]["token-auth"]["tokens"]
    return t


def bullets(name) -> list:
    """The briefing's bullets (and paragraphs), each on one line, continuation lines joined."""
    out = []
    for line in role(name)["briefing"].splitlines():
        if re.match(r"\s*- ", line) or not out or not line.strip() or line.startswith("#"):
            out.append(line.strip())
        else:
            out[-1] += " " + line.strip()
    return [" ".join(b.split()) for b in out if b.strip()]


def matches(pattern, path) -> bool:
    """A push path's glob as git-workspace's push-paths reads it: `*` within a directory, `**` any
    number of them, hidden ones included."""
    return re.match(glob.translate(pattern, recursive=True, include_hidden=True), path) is not None


# --- ORC-135: the quality engineer may push acceptance/ folders and everything under .github/, nothing else

@pytest.mark.parametrize("path, allowed", [
    ("tests/acceptance/test_x.py", True),
    ("src/broker/tests/acceptance/deep/test_y.py", True),
    (".github/workflows/tests.yml", True),
    (".github/ci.py", True),  # a script CI runs
    (".github/actions/setup/action.yml", True),
    ("src/broker/x.py", False),
    ("tests/unit/test_ci.py", False),
    ("spec/REQUIREMENTS.md", False),
    (".githubx/ci.py", False),
])
def test_orc_135_the_quality_engineer_may_push_acceptance_folders_and_github_alone(path, allowed):
    """ORC-135: `allowedPaths` lets a push change this file, or refuses it."""
    globs = token("quality-engineer")["allowedPaths"]
    assert any(matches(g, path) for g in globs) is allowed, f"{path} against {globs}"


def test_orc_135_the_quality_engineer_is_briefed_to_change_acceptance_folders_and_github_alone():
    """ORC-135: the bullet that names the files it changes names `.github/`, and no other file."""
    named = [b for b in bullets("quality-engineer") if "acceptance/" in b and re.search(r"\bchange", b)
             and "other file" in b]
    assert named, "no bullet names the only files the quality engineer changes"
    assert any(GITHUB.search(b) for b in named), f"the files it changes name no `.github/`: {named}"


# --- ORC-143: the quality engineer owns CI, the workflows and everything else under .github/ -----------

def test_orc_143_the_quality_engineer_is_briefed_that_it_owns_everything_under_github():
    """ORC-143: the bullet saying what it owns names `.github/`, not only the workflows."""
    owns = [b for b in bullets("quality-engineer") if re.search(r"\byou own\b", b, re.I)]
    assert owns, "no bullet says what the quality engineer owns"
    assert any(GITHUB.search(b) for b in owns), f"what it owns names no `.github/`: {owns}"


def test_orc_143_the_quality_engineer_is_briefed_that_the_integration_stage_is_a_pull_request_not_a_draft():
    """ORC-143: where the integration stage runs is a pull request that is not a draft (CI-05, CI-11), no
    longer a pull request or a push to an integration branch as the repository has it."""
    stage = [b for b in bullets("quality-engineer") if re.search(r"integration stage", b, re.I)]
    assert stage, "no bullet of the briefing names the integration stage"
    flat = " ".join(stage)
    assert re.search(r"pull request (that is )?not a draft|not a draft pull request|non-draft pull request"
                     r"|pull request (that is )?(marked )?ready for review", flat, re.I), \
        f"the integration stage is not named a pull request that is not a draft: {stage}"
    assert not re.search(r"integration branch", flat, re.I), \
        f"the briefing still lets the integration stage run on a push to an integration branch: {stage}"


# --- ORC-138: the coder changes nothing under .github/ and asks about a file there it finds wrong ------

def test_orc_138_the_coder_may_push_nothing_under_github_or_acceptance():
    """ORC-138: `deniedPaths`."""
    denied = token("coder")["deniedPaths"]
    for path in (".github/ci.py", ".github/workflows/tests.yml", "tests/acceptance/test_x.py",
                 "plugins/a/tests/acceptance/test_y.py"):
        assert any(matches(g, path) for g in denied), f"{path} against {denied}"
    assert not any(matches(g, "src/broker/x.py") for g in denied)


def test_orc_138_the_coder_is_briefed_to_ask_about_a_file_under_github_it_finds_wrong():
    """ORC-138: its briefing names everything under `.github/` as not its own, and to ask, naming the file
    and why, about one it finds wrong."""
    flat = " ".join(bullets("coder"))
    assert GITHUB.search(flat), "the coder's briefing names no `.github/`"
    tests = flat[flat.index("## Tests"):]
    tests = tests[:tests.index("## ", 3)]
    assert GITHUB.search(tests) and "acceptance" in tests, tests
    assert "naming the file and why" in tests, tests


# --- ORC-140: the orchestrator hands a coder's question about a file under .github/ to the QE ----------

def test_orc_140_the_orchestrator_hands_a_question_about_a_file_under_github_to_the_quality_engineer():
    """ORC-140: the bullet that sends a coder's question to the quality engineer covers `.github/`."""
    hand = [b for b in bullets("lead") if "question" in b and "quality engineer" in b and "coder" in b]
    assert hand, "no bullet sends a coder's question to the quality engineer"
    assert any(GITHUB.search(b) and "acceptance test" in b for b in hand), (
        f"a question about a file under `.github/` goes nowhere: {hand}")
    assert any("head commit" in b for b in hand), hand
