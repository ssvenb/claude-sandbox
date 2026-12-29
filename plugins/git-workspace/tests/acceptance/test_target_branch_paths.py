"""Acceptance tests of REQUIREMENTS.md's GW-14, the run's target branch (`TARGET_BRANCH`; issue #531): what
that branch already has does not count as changed by a push, the branch guard fetching it from origin
itself; a fetch that fails rejects no push. The branch guard as git runs it (core.hooksPath at the
plugin's hooks), a push's exit status and message, origin a bare repository of the test's own that
another clone pushes to as well."""
import json

import pytest
from support.harness import load

# The guard's environment and git's, test_update_paths.py's beside this.
paths = load("plugins/git-workspace/tests/acceptance/test_update_paths.py")
BRANCH, GUARDED, CI, APP, g, commit = paths.BRANCH, paths.GUARDED, paths.CI, paths.APP, paths.g, paths.commit

TARGET = f"integration/{BRANCH}"
CODERS = {"PUSH_DENIED_PATHS": json.dumps(["**/acceptance/**", ".github/**"]), "BASE_BRANCH": "main"}  # denied push paths such as a coder's


def merged(tmp_path, seen):
    """Issue #531's clone: the run's branch, cut from main, holds a quality engineer's commit on
    .github/workflows/ci.yml and a coder's on src/app.py. Another clone has merged it into the target
    branch and deleted it on origin. Of the target branch this clone has what `seen` says: "nothing", an
    "older" commit (main's, which it was cut from) or the "newest". One more commit of the coder's,
    on src/app.py, waits to be pushed."""
    origin, work, other = tmp_path / "origin.git", tmp_path / "work", tmp_path / "other"
    g("init", "-q", "--bare", "-b", "main", origin, cwd=tmp_path)
    g("clone", "-q", origin, work, cwd=tmp_path)
    commit(work, "base", **{CI: ["ci\n"], APP: ["app\n"]})
    g("push", "-q", "origin", "HEAD:main", cwd=work)
    g("clone", "-q", origin, other, cwd=tmp_path)
    g("push", "-q", "origin", f"HEAD:refs/heads/{TARGET}", cwd=other)
    if seen != "nothing":
        g("fetch", "-q", "origin", cwd=work)
    g("remote", "set-head", "origin", "main", cwd=work)
    g("switch", "-q", "-c", BRANCH, "origin/main", cwd=work)
    commit(work, "quality engineer: ci", **{CI: ["qe's ci\n"]})
    commit(work, "coder: app", **{APP: ["coder's app\n"]})
    g("push", "-q", "origin", BRANCH, cwd=work)
    g("fetch", "-q", "origin", cwd=other)
    g("switch", "-q", "--detach", f"origin/{TARGET}", cwd=other)
    g("merge", "-q", "--no-ff", "-m", "the pull request", f"origin/{BRANCH}", cwd=other)
    g("push", "-q", "origin", f"HEAD:refs/heads/{TARGET}", cwd=other)
    g("push", "-q", "origin", "--delete", BRANCH, cwd=other)
    if seen == "newest":
        g("fetch", "-q", "origin", cwd=work)
    commit(work, "coder: fix", **{APP: ["coder's fix\n"]})
    has = g("rev-parse", "-q", "--verify", f"origin/{TARGET}", cwd=work, check=False).returncode == 0
    assert has is (seen != "nothing")
    return work


def push(work, target=TARGET, **env):
    return g("push", "origin", BRANCH, cwd=work, env={**GUARDED, **CODERS, **({"TARGET_BRANCH": target} if target else {}), **env}, check=False)


@pytest.mark.parametrize("seen", ["nothing", "older", "newest"])
def test_GW_14_commits_the_target_branch_already_has_do_not_count(tmp_path, seen):
    """GW-14 (issue #531): the branch was merged into TARGET_BRANCH and deleted; a further commit on
    src/app.py is pushed, .github/** denied. The quality engineer's change to .github/workflows/ci.yml is
    the target branch's already, so the push passes, whatever of that branch the clone had fetched:
    the guard fetches it itself."""
    done = push(merged(tmp_path, seen))
    assert done.returncode == 0, done.stderr


@pytest.mark.parametrize("seen", ["nothing", "newest"])
def test_GW_14_what_the_branch_changes_beyond_the_target_branch_still_counts(tmp_path, seen):
    """GW-14, GW-16, GW-17: as above, and a commit of the branch's own on .github/own.yml, which the
    target branch lacks: refused, naming that file and not ci.yml, which the target branch has."""
    work = merged(tmp_path, seen)
    commit(work, "own", **{".github/own.yml": ["own\n"]})
    done = push(work)
    assert done.returncode and ".github/own.yml" in done.stderr, done.stderr
    assert CI not in done.stderr, done.stderr


def test_GW_14_without_a_target_branch_its_commits_count(tmp_path):
    """GW-14: the same push with no TARGET_BRANCH set: against the merge base with main alone, the change
    to .github/workflows/ci.yml counts, so it is refused, though the clone has that branch."""
    done = push(merged(tmp_path, "newest"), target=None)
    assert done.returncode and CI in done.stderr, done.stderr


def test_GW_14_where_the_fetch_fails_the_target_branch_counts_as_last_fetched(tmp_path):
    """GW-14: origin no longer has the target branch, so fetching it fails: the guard goes on with it as
    the clone last fetched it, which has the change to ci.yml, and the push passes."""
    work = merged(tmp_path, "newest")
    g("push", "-q", "origin", "--delete", TARGET, cwd=tmp_path / "other")
    done = push(work)
    assert done.returncode == 0, done.stderr


def test_GW_14_where_the_fetch_fails_and_the_clone_has_no_target_branch_it_goes_on_without(tmp_path):
    """GW-14: TARGET_BRANCH names a branch that neither origin nor the clone has: the push is not rejected
    for the failed fetch. It is judged against main alone: allowed where every changed path may be
    pushed, and refused for .github/workflows/ci.yml where that is denied."""
    work = merged(tmp_path, "nothing")
    refused = push(work, target="integration/nowhere")
    assert refused.returncode and CI in refused.stderr, refused.stderr
    done = push(work, target="integration/nowhere", PUSH_DENIED_PATHS=json.dumps(["lab/**"]))
    assert done.returncode == 0, done.stderr


@pytest.mark.parametrize("how", ["merge", "rebase"])
def test_GW_14_changes_a_merge_of_or_rebase_onto_the_target_branch_brings_in_do_not_count(tmp_path, how):
    """GW-14: a branch the remote has, cut from main; the target branch has gained .github/other.yml, which
    main lacks. After a merge of it (or a rebase onto it) the push passes with .github/** denied."""
    work = merged(tmp_path, "newest")
    g("switch", "-q", "-C", BRANCH, "origin/main", cwd=work)
    commit(work, "coder: other", **{"src/other.py": ["other\n"]})
    g("push", "-q", "origin", BRANCH, cwd=work)
    other = tmp_path / "other"
    commit(other, "target moves", **{".github/other.yml": ["other\n"]})
    g("push", "-q", "origin", f"HEAD:refs/heads/{TARGET}", cwd=other)
    g("fetch", "-q", "origin", cwd=work)
    g(*(["merge", "-q", "--no-edit"] if how == "merge" else ["rebase", "-q"]), f"origin/{TARGET}", cwd=work)
    done = push(work, PUSH_DENIED_PATHS=json.dumps([".github/**"])) if how == "merge" else \
        g("push", "--force", "origin", BRANCH, cwd=work, env={**GUARDED, **CODERS, "TARGET_BRANCH": TARGET}, check=False)
    assert done.returncode == 0, done.stderr
