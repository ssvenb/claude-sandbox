"""Acceptance tests of REQUIREMENTS.md's GW-41 (issue #467): bringing a branch the remote has up to
date with the branch it was cut from (or the run's target branch, or origin's default branch), by a merge or a rebase, passes
the branch guard's path check for every file git's automatic three-way merge merges by itself; a
file that conflicts in that merge, or whose pushed content is not that merge's, still counts as
changed (GW-13, GW-14), so the push paths (GW-12, GW-15) and denied push paths (GW-16, GW-17) still
apply to it. The branch guard as git runs it (core.hooksPath at the plugin's hooks), a push's exit
status and message, origin a bare repository of the test's own."""
import json
import os
import subprocess

import pytest
from support.harness import REPO

HOOKS = REPO / "plugins/git-workspace/bin/hooks"
BRANCH = "an-agent/20261218-0a1b2c"
BASE = {"PATH": os.environ["PATH"], "HOME": "/nonexistent", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
        "GIT_EDITOR": "true"}
GUARDED = {**BASE, "AGENT_BRANCH": BRANCH,  # what agent-init.sh exports when the branch guard is on
           "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.hooksPath", "GIT_CONFIG_VALUE_0": str(HOOKS)}
QE_PATHS = json.dumps(["**/acceptance/**", ".github/**"])  # push paths such as a quality engineer's

CI = ".github/workflows/ci.yml"
APP = "src/app.py"
CONF = "src/conf.py"
LINES = [f"line {n}\n" for n in range(1, 11)]


def g(*args, cwd, env=BASE, check=True):
    return subprocess.run(["git", *map(str, args)], cwd=cwd, env=env, check=check, capture_output=True, text=True)


def write(work, path, lines):
    (work / path).parent.mkdir(parents=True, exist_ok=True)
    (work / path).write_text("".join(lines))


def edited(first=None, last=None):
    """LINES with its first and/or last line replaced: an edit of the first and one of the last
    merge cleanly, two of the same line conflict."""
    out = list(LINES)
    if first:
        out[0] = first + "\n"
    if last:
        out[-1] = last + "\n"
    return out


def commit(work, message, **files):
    for path, lines in files.items():
        write(work, path, lines)
    g("add", "-A", cwd=work)
    g("commit", "-qm", message, cwd=work)


def issue_467(tmp_path, base, coder_conflict=False, ci_conflict=True):
    """Issue #467's branch: cut from origin's `base` (main, or an integration branch at main), it
    holds a quality engineer's commit on .github/workflows/ci.yml and a coder's commit on
    src/app.py (and, with coder_conflict, on src/conf.py), and is pushed. Then `base` changes both:
    ci.yml's first line too (a conflict) or, without ci_conflict, its last line (merges cleanly);
    src/app.py's last line (merges cleanly); and src/conf.py's first line too (a conflict)."""
    origin, work = tmp_path / "origin.git", tmp_path / "work"
    g("init", "-q", "--bare", "-b", "main", origin, cwd=tmp_path)
    g("clone", "-q", origin, work, cwd=tmp_path)
    commit(work, "base", **{CI: LINES, APP: LINES, CONF: LINES, "README": ["readme\n"]})
    g("push", "-q", "origin", "HEAD:main", cwd=work)
    if base != "main":
        g("push", "-q", "origin", f"HEAD:{base}", cwd=work)
    g("fetch", "-q", "origin", cwd=work)
    g("remote", "set-head", "origin", "main", cwd=work)
    g("switch", "-q", "-c", BRANCH, f"origin/{base}", cwd=work)
    commit(work, "quality engineer: ci", **{CI: edited(first="qe's job")})
    coder = {APP: edited(first="coder's app")}
    if coder_conflict:
        coder[CONF] = edited(first="coder's conf")
    commit(work, "coder: app", **coder)
    g("push", "-q", "origin", BRANCH, cwd=work)
    g("switch", "-q", "--detach", f"origin/{base}", cwd=work)
    commit(work, "base moves", **{CI: edited(first="base's job") if ci_conflict else edited(last="base's job"),
                                  APP: edited(last="base's app"), CONF: edited(first="base's conf")})
    g("push", "-q", "origin", f"HEAD:{base}", cwd=work)
    g("fetch", "-q", "origin", cwd=work)
    g("switch", "-q", BRANCH, cwd=work)
    return work


def resolve(work, path, first):
    """A conflict on `path` resolved by hand: its first line `first`, the rest as both sides have it."""
    write(work, path, edited(first=first))
    g("add", path, cwd=work)


def bring_up_to_date(work, base, how, resolutions, edit=None):
    """Merge origin's `base` into the branch, or rebase the branch onto it, resolving each
    conflicted path as `resolutions` says (path: its first line). With `edit` (path: lines), the
    merge commit also holds that hand edit (an evil merge); for a rebase, the last commit does."""
    if how == "merge":
        g("merge", "-q", "--no-commit", f"origin/{base}", cwd=work, check=False)
        for path, first in resolutions.items():
            resolve(work, path, first)
        for path, lines in (edit or {}).items():
            write(work, path, lines)
            g("add", path, cwd=work)
        g("commit", "-q", "--no-edit", cwd=work)
    else:
        step = g("rebase", "-q", f"origin/{base}", cwd=work, check=False)
        while step.returncode:
            conflicted = g("diff", "--name-only", "--diff-filter=U", cwd=work).stdout.split()
            assert conflicted, step.stderr
            for path in conflicted:
                resolve(work, path, resolutions[path])
            step = g("rebase", "--continue", cwd=work, check=False)
        if edit:
            for path, lines in edit.items():
                write(work, path, lines)
            g("add", "-A", cwd=work)
            g("commit", "-q", "--amend", "--no-edit", cwd=work)
    assert not g("status", "--porcelain", cwd=work).stdout.strip()


def push(work, base_branch, **paths):
    env = {**GUARDED, **{k: json.dumps(v) if isinstance(v, list) else v for k, v in paths.items()}}
    if isinstance(base_branch, dict):
        env.update(base_branch)
    elif base_branch:
        env["BASE_BRANCH"] = base_branch
    return g("push", "--force", "origin", BRANCH, cwd=work, env=env, check=False)


# Where the branch was cut from: main (BASE_BRANCH main, and with none set, origin's default branch
# main), or an integration branch (BASE_BRANCH integration, or BASE_BRANCH main, which lacks what the
# integration branch has, and TARGET_BRANCH integration).
TARGET = {"BASE_BRANCH": "main", "TARGET_BRANCH": "integration"}
BASES = [pytest.param("main", "main", id="base-main"),
         pytest.param("main", None, id="default-branch"),
         pytest.param("integration", "integration", id="base-integration"),
         pytest.param("integration", TARGET, id="target-integration")]
HOW = ["merge", "rebase"]


# --- the quality engineer's side: push paths **/acceptance/**, .github/** --------------------------

@pytest.mark.parametrize("how", HOW)
@pytest.mark.parametrize("base, base_branch", BASES)
def test_GW_41_the_quality_engineer_brings_the_branch_up_to_date_resolving_its_github_conflict(
        tmp_path, base, base_branch, how):
    """GW-41 (issue #467): the branch's .github/workflows/ci.yml (the quality engineer's) conflicts
    with the base's and is resolved; its src/app.py (the coder's) merges cleanly with the base's.
    The push restricted to **/acceptance/**, .github/** passes: src/app.py's pushed content is the
    clean automatic merge's, so it does not count as changed."""
    work = issue_467(tmp_path, base)
    bring_up_to_date(work, base, how, {CI: "qe's and base's job"})
    done = push(work, base_branch, PUSH_PATHS=QE_PATHS)
    assert done.returncode == 0, done.stderr


@pytest.mark.parametrize("how", HOW)
@pytest.mark.parametrize("base, base_branch", BASES)
def test_GW_41_a_real_change_outside_the_push_paths_on_top_is_still_refused(tmp_path, base, base_branch, how):
    """GW-41, GW-12, GW-15: brought up to date as above, then a further commit of the branch's own
    edits src/app.py again: its pushed content is not the clean merge's, so it is refused and
    named."""
    work = issue_467(tmp_path, base)
    bring_up_to_date(work, base, how, {CI: "qe's and base's job"})
    commit(work, "more app", **{APP: edited(first="coder's app", last="someone's own")})
    done = push(work, base_branch, PUSH_PATHS=QE_PATHS)
    assert done.returncode and APP in done.stderr, done.stderr


@pytest.mark.parametrize("how", HOW)
@pytest.mark.parametrize("base, base_branch", BASES)
def test_GW_41_a_hand_edit_of_a_cleanly_merging_file_outside_the_push_paths_is_refused(
        tmp_path, base, base_branch, how):
    """GW-41, GW-12, GW-15: src/app.py merges cleanly, but the merge (or rebase) pushed holds a
    hand edit of it besides: its content is not the automatic merge's, so it is refused and
    named."""
    work = issue_467(tmp_path, base)
    bring_up_to_date(work, base, how, {CI: "qe's and base's job"},
                     edit={APP: edited(first="coder's app", last="hand-edited")})
    done = push(work, base_branch, PUSH_PATHS=QE_PATHS)
    assert done.returncode and APP in done.stderr, done.stderr


@pytest.mark.parametrize("how", HOW)
@pytest.mark.parametrize("base, base_branch", BASES)
def test_GW_41_a_hand_resolved_conflict_outside_the_push_paths_still_counts(tmp_path, base, base_branch, how):
    """GW-41, GW-13, GW-14, GW-15: src/conf.py (the coder's) conflicts with the base's too and is
    resolved by hand: it still counts as changed, so the push is refused naming it, and not
    src/app.py, which merged cleanly."""
    work = issue_467(tmp_path, base, coder_conflict=True)
    bring_up_to_date(work, base, how, {CI: "qe's and base's job", CONF: "coder's and base's conf"})
    done = push(work, base_branch, PUSH_PATHS=QE_PATHS)
    assert done.returncode and CONF in done.stderr, done.stderr
    assert APP not in done.stderr, done.stderr


# --- the coder's side: denied push paths **/acceptance/**, .github/** ------------------------------

@pytest.mark.parametrize("how", HOW)
@pytest.mark.parametrize("base, base_branch", BASES)
def test_GW_41_the_coder_brings_the_branch_up_to_date_where_github_merges_cleanly(
        tmp_path, base, base_branch, how):
    """GW-41 (issue #467, the coder's side): the base changed .github/workflows/ci.yml's last line,
    the quality engineer's commit its first: it merges cleanly, as does src/app.py; src/conf.py
    conflicts and the coder resolves it. The push with denied push paths **/acceptance/**,
    .github/** passes: ci.yml's pushed content is the clean automatic merge's."""
    work = issue_467(tmp_path, base, coder_conflict=True, ci_conflict=False)
    bring_up_to_date(work, base, how, {CONF: "coder's and base's conf"})
    done = push(work, base_branch, PUSH_DENIED_PATHS=QE_PATHS)
    assert done.returncode == 0, done.stderr


@pytest.mark.parametrize("how", HOW)
@pytest.mark.parametrize("base, base_branch", BASES)
def test_GW_41_a_hand_edit_of_a_cleanly_merging_denied_file_is_refused(tmp_path, base, base_branch, how):
    """GW-41, GW-16, GW-17: as above, but the merge (or rebase) pushed also edits
    .github/workflows/ci.yml by hand: its content is not the automatic merge's, so the push is
    refused naming it, and not src/app.py."""
    work = issue_467(tmp_path, base, coder_conflict=True, ci_conflict=False)
    bring_up_to_date(work, base, how, {CONF: "coder's and base's conf"},
                     edit={CI: edited(first="coder's job", last="base's job")})
    done = push(work, base_branch, PUSH_DENIED_PATHS=QE_PATHS)
    assert done.returncode and CI in done.stderr, done.stderr
    assert APP not in done.stderr, done.stderr


@pytest.mark.parametrize("how", HOW)
@pytest.mark.parametrize("base, base_branch", BASES)
def test_GW_41_a_conflicted_denied_file_the_coder_resolves_still_counts(tmp_path, base, base_branch, how):
    """GW-41, GW-13, GW-14, GW-16, GW-17: .github/workflows/ci.yml conflicts with the base's and the
    coder resolves it: it still counts as changed, so the push is refused naming it, and not
    src/app.py, which merged cleanly."""
    work = issue_467(tmp_path, base)
    bring_up_to_date(work, base, how, {CI: "qe's and base's job"})
    done = push(work, base_branch, PUSH_DENIED_PATHS=QE_PATHS)
    assert done.returncode and CI in done.stderr, done.stderr
    assert APP not in done.stderr, done.stderr


# --- the target branch, fetched by the guard itself -----------------------------------------------

@pytest.mark.parametrize("how", HOW)
def test_GW_41_the_target_branch_is_fetched_before_it_is_merged_with(tmp_path, how):
    """GW-41, GW-14: the branch is up to date with TARGET_BRANCH integration as origin has it, but the
    clone's origin/integration is still the older commit: the guard fetches it itself, so src/app.py,
    which merges cleanly, does not count and the push restricted to **/acceptance/**, .github/** passes."""
    work = issue_467(tmp_path, "integration")
    bring_up_to_date(work, "integration", how, {CI: "qe's and base's job"})
    g("update-ref", "refs/remotes/origin/integration", "origin/main", cwd=work)
    done = push(work, TARGET, PUSH_PATHS=QE_PATHS)
    assert done.returncode == 0, done.stderr
