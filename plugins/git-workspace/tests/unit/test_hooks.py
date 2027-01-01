"""plugins/git-workspace/bin/hooks/: the branch guard, as git runs it for every agent."""
import json
import os
import subprocess

import pytest

from support.harness import REPO

HOOKS = REPO / "plugins/git-workspace/bin/hooks"
BRANCH = "an-agent/20260102-abc123"
BASE = {"PATH": os.environ["PATH"], "HOME": "/nonexistent", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
GUARDED = {**BASE, "AGENT_BRANCH": BRANCH,  # what agent-init.sh exports when branchGuard is on
           "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.hooksPath", "GIT_CONFIG_VALUE_0": str(HOOKS)}


def git(*args, cwd, env=GUARDED, check=True):
    return subprocess.run(["git", *map(str, args)], cwd=cwd, env=env, check=check, capture_output=True, text=True)


def clone(tmp_path):
    origin, work = tmp_path / "origin.git", tmp_path / "work"
    git("init", "-q", "--bare", "-b", "main", origin, cwd=tmp_path, env=BASE)
    git("clone", "-q", origin, work, cwd=tmp_path, env=BASE)
    git("switch", "-q", "-c", BRANCH, cwd=work)
    git("commit", "-q", "--allow-empty", "-m", "work", cwd=work)
    return work


def test_only_the_runs_own_branch_is_pushed(tmp_path):
    work = clone(tmp_path)
    assert git("push", "-q", "origin", BRANCH, cwd=work).returncode == 0
    for ref in ("HEAD:main", f"{BRANCH}:other", "HEAD:refs/heads/main"):
        done = git("push", "origin", ref, cwd=work, check=False)
        assert done.returncode and f"may only push its own branch {BRANCH}" in done.stderr
    done = git("push", "origin", BRANCH, "HEAD:main", cwd=work, check=False)  # one bad ref fails it all
    assert done.returncode
    assert git("ls-remote", "--heads", "origin", cwd=work).stdout.count("refs/heads/") == 1


def test_the_repos_own_hooks_still_run(tmp_path):
    """A repo's core.hooksPath (husky's .husky) is outranked, but its hooks run after ours."""
    work = clone(tmp_path)
    own = work / ".husky"
    own.mkdir()
    (own / "pre-commit").write_text("#!/bin/sh\ntouch ran-pre-commit\n")
    (own / "pre-push").write_text("#!/bin/sh\ncat > pushed-refs\nexit 1\n")
    for hook in own.iterdir():
        hook.chmod(0o755)
    git("config", "core.hooksPath", ".husky", cwd=work)
    git("commit", "-q", "--allow-empty", "-m", "more", cwd=work)
    assert (work / "ran-pre-commit").exists()
    assert git("push", "origin", BRANCH, cwd=work, check=False).returncode  # the repo's own refused it
    assert f"refs/heads/{BRANCH} " in (work / "pushed-refs").read_text()  # handed the same refs


# --- push paths (GW-12..GW-15): what a push may change, where the run has PUSH_PATHS -----------------

def paths_clone(tmp_path, patterns):
    """A clone whose main holds docs/a.md, src/x.py and README; the run's branch is cut from it,
    and its pushes may change only what `patterns` match."""
    origin, work = tmp_path / "origin.git", tmp_path / "work"
    git("init", "-q", "--bare", "-b", "main", origin, cwd=tmp_path, env=BASE)
    git("clone", "-q", origin, work, cwd=tmp_path, env=BASE)
    for f in ("docs/a.md", "src/x.py", "README"):
        (work / f).parent.mkdir(parents=True, exist_ok=True)
        (work / f).write_text(f)
    git("add", ".", cwd=work, env=BASE)
    git("commit", "-q", "-m", "base", cwd=work, env=BASE)
    git("push", "-q", "origin", "main", cwd=work, env=BASE)
    git("switch", "-q", "-c", BRANCH, cwd=work, env=BASE)
    return work, {**GUARDED, "PUSH_PATHS": __import__("json").dumps(patterns), "BASE_BRANCH": "main"}


def commit(work, env, *changes):
    for change in changes:
        if change[0] == "rm":
            git("rm", "-q", change[1], cwd=work, env=env)
        elif change[0] == "mv":
            (work / change[2]).parent.mkdir(parents=True, exist_ok=True)
            git("mv", change[1], change[2], cwd=work, env=env)
        else:
            (work / change[0]).parent.mkdir(parents=True, exist_ok=True)
            (work / change[0]).write_text(change[1])
            git("add", change[0], cwd=work, env=env)
    git("commit", "-q", "-m", "change", cwd=work, env=env)


def push(work, env):
    return git("push", "origin", BRANCH, cwd=work, env=env, check=False)


@pytest.mark.parametrize("change, outside", [
    (("docs/new/deep.md", "x"), None),            # an addition inside, ** any depth
    (("docs/a.md", "edited"), None),              # an edit inside
    (("src/new.py", "x"), "src/new.py"),          # an addition outside
    (("README", "edited"), "README"),             # an edit outside
    (("rm", "src/x.py"), "src/x.py"),             # a deletion outside
    (("mv", "src/x.py", "docs/x.py"), "src/x.py"),  # a rename out of the allowed paths: its old path
    (("mv", "docs/a.md", "b.md"), "b.md"),         # a rename into a path outside: its new path
])
def test_a_push_changes_only_the_allowed_paths(tmp_path, change, outside):
    work, env = paths_clone(tmp_path, ["docs/**"])
    commit(work, env, change)
    done = push(work, env)
    if outside is None:
        assert done.returncode == 0, done.stderr
    else:
        assert done.returncode and f"Outside them: {outside}" in done.stderr


def test_an_existing_branch_is_compared_with_what_the_remote_has(tmp_path):
    """GW-14: once the branch is on the remote, only what is new to it counts."""
    work, env = paths_clone(tmp_path, ["docs/**"])
    commit(work, env, ("src/x.py", "edited"))
    assert push(work, {**env, "PUSH_PATHS": ""}).returncode == 0  # pushed while it could
    commit(work, env, ("docs/b.md", "x"))
    assert push(work, env).returncode == 0  # src/x.py is the remote's already


def others_push_to_the_branch(tmp_path, work, *files):
    """Another party (a clone of its own) pushes a commit adding `files` to the run's branch."""
    other = tmp_path / "other"
    if not other.exists():
        git("clone", "-q", "-b", BRANCH, tmp_path / "origin.git", other, cwd=tmp_path, env=BASE)
    git("pull", "-q", "--ff-only", cwd=other, env=BASE)
    commit(other, BASE, *((f, f) for f in files))
    git("push", "-q", "origin", BRANCH, cwd=other, env=BASE)


@pytest.mark.parametrize("own", [None, "src/mine.py"])
def test_what_others_pushed_to_the_branch_is_not_the_runs_while_the_remote_moved_on(tmp_path, own):
    """GW-14, issue #488: the run fast-forwards to another party's commits outside its push paths
    and commits its own; that party pushes again before the run pushes. The push's remote tip is
    then a commit the clone lacks: what the clone has of the remote branch (origin/<branch>) stands
    for it, so the other party's paths do not count and git itself refuses the stale push (fetch
    first); a change of the run's own outside them still does."""
    work, env = paths_clone(tmp_path, ["docs/**"])
    commit(work, env, ("docs/b.md", "x"))
    assert push(work, env).returncode == 0
    others_push_to_the_branch(tmp_path, work, "research/a.md")
    git("pull", "-q", "--ff-only", "origin", BRANCH, cwd=work, env=BASE)
    commit(work, env, ("docs/c.md", "x"), *([(own, "x")] if own else []))
    others_push_to_the_branch(tmp_path, work, "research/b.md")
    done = push(work, env)
    assert done.returncode and "research/" not in done.stderr
    if own:
        assert f"Outside them: {own}" in done.stderr
    else:
        assert "Blocked" not in done.stderr and "fetch first" in done.stderr, done.stderr
    git("pull", "-q", "--rebase", "origin", BRANCH, cwd=work, env=BASE)
    done = push(work, env)
    if own:
        assert done.returncode and f"Outside them: {own}" in done.stderr and "research/" not in done.stderr
    else:
        assert done.returncode == 0, done.stderr


def test_a_force_push_over_unfetched_commits_counts_what_it_undoes_of_them(tmp_path):
    """GW-14, issue #488: where the remote branch moved on since the clone's last fetch, the push is
    compared with what the remote branch really has, not what the clone last saw of it: a force
    push that undoes another party's unfetched edit outside the push paths is refused."""
    work, env = paths_clone(tmp_path, ["docs/**"])
    commit(work, env, ("docs/b.md", "x"))
    assert push(work, env).returncode == 0
    others_push_to_the_branch(tmp_path, work, "research/a.md")
    git("pull", "-q", "--ff-only", "origin", BRANCH, cwd=work, env=BASE)
    other = tmp_path / "other"
    commit(other, BASE, ("research/a.md", "their edit"))
    git("push", "-q", "origin", BRANCH, cwd=other, env=BASE)
    commit(work, env, ("docs/c.md", "x"))
    done = git("push", "--force", "origin", BRANCH, cwd=work, env=env, check=False)
    assert done.returncode and "Outside them: research/a.md" in done.stderr, done.stderr


@pytest.mark.parametrize("bring_in", ["rebase", "merge"])
def test_what_a_rebase_or_merge_of_the_base_brings_in_does_not_count(tmp_path, bring_in):
    """GW-14: main's own change to a denied path is not the push's; the branch's own still is."""
    work, env = paths_clone(tmp_path, [])
    env = denied(env, ["src/**"])
    commit(work, env, ("docs/b.md", "x"))
    assert push(work, env).returncode == 0
    git("switch", "-q", "main", cwd=work, env=BASE)
    commit(work, BASE, ("src/x.py", "main's edit"))
    git("push", "-q", "origin", "main", cwd=work, env=BASE)
    git("switch", "-q", BRANCH, cwd=work, env=BASE)
    git(bring_in, "-q", "main", cwd=work, env=BASE)
    done = git("push", "-f", "origin", BRANCH, cwd=work, env=env, check=False)
    assert done.returncode == 0, done.stderr
    commit(work, env, ("src/y.py", "x"))
    done = push(work, env)
    assert done.returncode and "Denied: src/y.py" in done.stderr


@pytest.mark.parametrize("pushed_before", [True, False])
def test_what_main_brings_in_does_not_count_while_the_base_branch_lags(tmp_path, pushed_before):
    """GW-14: with $BASE_BRANCH behind main, a rebase onto main brings in nothing either."""
    work, env = paths_clone(tmp_path, [])
    git("push", "-q", "origin", "main:integration", cwd=work, env=BASE)
    git("remote", "set-head", "origin", "main", cwd=work, env=BASE)
    env = denied({**env, "BASE_BRANCH": "integration"}, ["src/**"])
    commit(work, env, ("docs/b.md", "x"))
    if pushed_before:
        assert push(work, env).returncode == 0
    git("switch", "-q", "main", cwd=work, env=BASE)
    commit(work, BASE, ("src/x.py", "main's edit"))
    git("push", "-q", "origin", "main", cwd=work, env=BASE)
    git("switch", "-q", BRANCH, cwd=work, env=BASE)
    git("rebase", "-q", "main", cwd=work, env=BASE)
    done = git("push", "-f", "origin", BRANCH, cwd=work, env=env, check=False)
    assert done.returncode == 0, done.stderr
    commit(work, env, ("src/y.py", "x"))
    done = push(work, env)
    assert done.returncode and "Denied: src/y.py" in done.stderr
    assert "src/x.py" not in done.stderr


def test_every_path_outside_is_named(tmp_path):
    """GW-15."""
    work, env = paths_clone(tmp_path, ["docs/*.md", "*.txt"])
    commit(work, env, ("docs/a.md", "ok"), ("notes.txt", "ok"), ("docs/sub/b.md", "x"), ("README", "x"))
    done = push(work, env)
    assert done.returncode and "Outside them: README, docs/sub/b.md" in done.stderr


def test_without_push_paths_any_path_is_pushed(tmp_path):
    work, env = paths_clone(tmp_path, [])
    commit(work, env, ("README", "x"))
    assert push(work, env).returncode == 0


# --- denied push paths (GW-16, GW-17): what a push may not change, where the run has PUSH_DENIED_PATHS

def denied(env, patterns, allowed=None):
    """The run's env with `patterns` denied, and `allowed` (None: no push paths) allowed."""
    return {**env, "PUSH_PATHS": "" if allowed is None else json.dumps(allowed), "PUSH_DENIED_PATHS": json.dumps(patterns)}


@pytest.mark.parametrize("change, inside", [
    (("src/tests/acceptance/test_a.py", "x"), "src/tests/acceptance/test_a.py"),  # an addition inside, ** any depth
    (("tests/acceptance/test_b.py", "x"), "tests/acceptance/test_b.py"),          # **/ matches no directory too
    (("src/x.py", "edited"), None),                                                # an edit elsewhere
    (("mv", "src/x.py", "acceptance/x.py"), "acceptance/x.py"),                    # a rename into them: its new path
])
def test_a_push_changes_no_denied_path(tmp_path, change, inside):
    """GW-16, GW-13: without push paths, any path but the denied ones."""
    work, env = paths_clone(tmp_path, [])
    env = denied(env, ["**/acceptance/**"])
    commit(work, env, change)
    done = push(work, env)
    if inside is None:
        assert done.returncode == 0, done.stderr
    else:
        assert done.returncode and f"Denied: {inside}" in done.stderr


def test_a_denied_path_wins_over_an_allowed_one(tmp_path):
    """GW-16: a path both allowed and denied is denied."""
    work, env = paths_clone(tmp_path, [])
    env = denied(env, ["docs/secret/**"], allowed=["docs/**"])
    commit(work, env, ("docs/b.md", "x"))
    assert push(work, env).returncode == 0
    commit(work, env, ("docs/secret/c.md", "x"))
    done = push(work, env)
    assert done.returncode and "Denied: docs/secret/c.md" in done.stderr


def test_every_denied_path_is_named_and_those_outside_too(tmp_path):
    """GW-17, GW-15."""
    work, env = paths_clone(tmp_path, [])
    env = denied(env, ["a/**", "*.lock"], allowed=["a/**", "*.lock", "docs/**"])
    commit(work, env, ("a/x", "x"), ("uv.lock", "x"), ("docs/ok.md", "x"), ("README", "x"))
    done = push(work, env)
    assert done.returncode and "Denied: a/x, uv.lock" in done.stderr and "Outside them: README" in done.stderr


def test_denied_paths_alone_run_the_check(tmp_path):
    """GW-16: PUSH_DENIED_PATHS set and PUSH_PATHS not: the hook still checks."""
    work, env = paths_clone(tmp_path, [])
    env = {k: v for k, v in denied(env, ["src/**"]).items() if k != "PUSH_PATHS"}
    commit(work, env, ("src/x.py", "edited"))
    assert push(work, env).returncode


# --- a clean automatic merge with the base (GW-41): what git merges by itself does not count ---------

def diverged(tmp_path, main_edit):
    """src/x.py is 1..4 on main; the branch edits its first line and is pushed; then main edits it
    as `main_edit` says: its last line (merges cleanly) or its first (conflicts). Only docs/** may
    be pushed."""
    work, env = paths_clone(tmp_path, ["docs/**"])
    commit(work, BASE, ("src/x.py", "1\n2\n3\n4\n"))
    git("push", "-q", "--no-verify", "origin", "HEAD:main", cwd=work, env=BASE)
    git("fetch", "-q", "origin", cwd=work, env=BASE)
    git("branch", "-q", "-f", "main", "origin/main", cwd=work, env=BASE)
    commit(work, BASE, ("src/x.py", "branch\n2\n3\n4\n"))
    git("push", "-q", "--no-verify", "origin", BRANCH, cwd=work, env=BASE)
    git("switch", "-q", "main", cwd=work, env=BASE)
    commit(work, BASE, ("src/x.py", "1\n2\n3\nmain\n" if main_edit == "last" else "main\n2\n3\n4\n"))
    git("push", "-q", "origin", "main", cwd=work, env=BASE)
    git("switch", "-q", BRANCH, cwd=work, env=BASE)
    return work, env


@pytest.mark.parametrize("bring_in", ["rebase", "merge"])
def test_a_path_git_merges_by_itself_does_not_count(tmp_path, bring_in):
    """GW-41: src/x.py holds both the branch's and main's edits, as git's clean merge has it."""
    work, env = diverged(tmp_path, "last")
    git(bring_in, "-q", "main", cwd=work, env=BASE)
    done = git("push", "-f", "origin", BRANCH, cwd=work, env=env, check=False)
    assert done.returncode == 0, done.stderr


def test_a_path_whose_content_is_not_the_clean_merges_counts(tmp_path):
    """GW-41: src/x.py merges cleanly, but what is pushed differs from that merge."""
    work, env = diverged(tmp_path, "last")
    git("merge", "-q", "main", cwd=work, env=BASE)
    commit(work, BASE, ("src/x.py", "branch\n2\n3\nother\n"))
    done = git("push", "-f", "origin", BRANCH, cwd=work, env=env, check=False)
    assert done.returncode and "Outside them: src/x.py" in done.stderr


def test_a_conflicted_path_counts_however_it_is_resolved(tmp_path):
    """GW-41: src/x.py conflicts in the merge with main, so it counts once resolved."""
    work, env = diverged(tmp_path, "first")
    git("merge", "-q", "main", cwd=work, env=BASE, check=False)
    commit(work, BASE, ("src/x.py", "both\n2\n3\n4\n"))
    done = git("push", "-f", "origin", BRANCH, cwd=work, env=env, check=False)
    assert done.returncode and "Outside them: src/x.py" in done.stderr


# --- the run's target branch (GW-14, GW-41): what it already has does not count, fetched by the guard ---

TARGET = "integration/x"


def merged_into_target(tmp_path, fetched):
    """The branch, cut from main, changed src/x.py; it was merged into the target branch and is not on
    origin. The clone has the target branch as `fetched` says: "nothing" of it, an "older" commit of it
    (main's), or the "newest". A further commit changes docs/a.md, the only place a push may change."""
    work, env = paths_clone(tmp_path, ["docs/**"])
    if fetched == "older":
        git("push", "-q", "--no-verify", "origin", f"main:refs/heads/{TARGET}", cwd=work, env=BASE)
    commit(work, BASE, ("src/x.py", "reviewed"))
    git("push", "-q", "--no-verify", f"file://{tmp_path}/origin.git", f"HEAD:refs/heads/{TARGET}", cwd=work, env=BASE)  # by a URL not origin's: not tracked
    if fetched == "newest":
        git("fetch", "-q", "origin", cwd=work, env=BASE)
    commit(work, BASE, ("docs/a.md", "edited"))
    return work, {**env, "TARGET_BRANCH": TARGET}


@pytest.mark.parametrize("fetched", ["nothing", "older", "newest"])
def test_what_the_target_branch_has_does_not_count(tmp_path, fetched):
    """GW-14: the guard fetches the target branch itself."""
    work, env = merged_into_target(tmp_path, fetched)
    done = push(work, env)
    assert done.returncode == 0, done.stderr


def test_the_target_branch_is_fetched_where_the_clone_fetches_another_branch_alone(tmp_path):
    """GW-14: a clone of a single branch keeps no other by a plain `git fetch origin <branch>`."""
    work, env = merged_into_target(tmp_path, "nothing")
    git("config", "remote.origin.fetch", "+refs/heads/main:refs/remotes/origin/main", cwd=work, env=BASE)
    done = push(work, env)
    assert done.returncode == 0, done.stderr


def test_what_the_target_branch_lacks_still_counts(tmp_path):
    work, env = merged_into_target(tmp_path, "newest")
    commit(work, BASE, ("README", "edited"))
    done = push(work, env)
    assert done.returncode and done.stderr.splitlines()[0].endswith("Outside them: README"), done.stderr


def test_a_tag_named_as_the_target_branch_stands_for_nothing(tmp_path):
    """GW-14: only origin's branch counts, not a local tag that git would take `origin/<target>` for."""
    work, env = merged_into_target(tmp_path, "newest")
    commit(work, BASE, ("README", "edited"))
    git("tag", f"origin/{TARGET}", cwd=work, env=BASE)
    done = push(work, env)
    assert done.returncode and "Outside them: README" in done.stderr, done.stderr


def test_a_failed_fetch_of_the_target_branch_rejects_no_push(tmp_path):
    """GW-14: the guard goes on with the branch as last fetched."""
    work, env = merged_into_target(tmp_path, "newest")
    git("update-ref", "-d", f"refs/heads/{TARGET}", cwd=tmp_path / "origin.git", env=BASE)
    done = push(work, env)
    assert done.returncode == 0, done.stderr


def test_a_target_branch_neither_origin_nor_the_clone_has_rejects_no_push_by_itself(tmp_path):
    """GW-14: the guard goes on without it: src/x.py, which no branch of origin's the clone has holds, counts."""
    work, env = merged_into_target(tmp_path, "nothing")
    env = {**env, "TARGET_BRANCH": "nowhere"}
    refused = push(work, env)
    assert refused.returncode and "Outside them: src/x.py" in refused.stderr, refused.stderr
    done = push(work, {**env, "PUSH_PATHS": json.dumps(["docs/**", "src/**"])})
    assert done.returncode == 0, done.stderr


# --- a branch origin does not have (GW-14, issue #599): what origin's branches have does not count ---

def deleted_on_origin(tmp_path):
    """The branch, cut from main, changed src/x.py and was pushed; origin deleted it unmerged, the clone
    still having it as last fetched. Only docs/** may be pushed."""
    work, env = paths_clone(tmp_path, ["docs/**"])
    commit(work, BASE, ("src/x.py", "others'"))
    git("push", "-q", "--no-verify", "origin", BRANCH, cwd=work, env=BASE)
    git("update-ref", "-d", f"refs/heads/{BRANCH}", cwd=tmp_path / "origin.git", env=BASE)
    return work, env


@pytest.mark.parametrize("target", [{}, {"TARGET_BRANCH": "main"}], ids=["no target", "target"])
def test_commits_on_a_branch_origin_deleted_do_not_count(tmp_path, target):
    """GW-14: nor where nothing new is pushed; the run's own commits after them do, each of them."""
    work, env = deleted_on_origin(tmp_path)
    env = {**env, **target}
    dry = git("push", "--dry-run", "origin", BRANCH, cwd=work, env=env, check=False)
    assert dry.returncode == 0, dry.stderr
    commit(work, BASE, ("README", "edited"))
    commit(work, BASE, ("docs/a.md", "edited"))
    done = push(work, env)
    assert done.returncode and done.stderr.splitlines()[0].endswith("Outside them: README"), done.stderr


def test_commits_merged_into_another_of_origins_branches_do_not_count(tmp_path):
    """GW-14: the clone knows them by that branch alone, no TARGET_BRANCH set."""
    work, env = merged_into_target(tmp_path, "newest")
    del env["TARGET_BRANCH"]
    done = push(work, env)
    assert done.returncode == 0, done.stderr


def test_the_nearest_commit_origin_has_is_sought_along_first_parents(tmp_path):
    """GW-14: a merge of a branch origin has brings in its commits as the run's: they are on no first parent."""
    work, env = merged_into_target(tmp_path, "newest")
    del env["TARGET_BRANCH"]
    git("switch", "-q", "-C", BRANCH, "origin/main", cwd=work, env=BASE)
    commit(work, BASE, ("docs/a.md", "own"))
    git("merge", "-q", "--no-edit", f"origin/{TARGET}", cwd=work, env=BASE)
    done = push(work, env)
    assert done.returncode and "Outside them: src/x.py" in done.stderr, done.stderr


@pytest.mark.parametrize("bring_in", ["rebase", "merge"])
def test_a_path_git_merges_with_the_target_branch_by_itself_does_not_count(tmp_path, bring_in):
    """GW-41: as test_a_path_git_merges_by_itself_does_not_count, main's edit on the target branch alone."""
    work, env = diverged(tmp_path, "last")
    git("push", "-q", "--no-verify", "origin", f"main:refs/heads/{TARGET}", "+main~1:main", cwd=work, env=BASE)
    git(bring_in, "-q", "main", cwd=work, env=BASE)
    push_it = lambda env: git("push", "-f", "origin", BRANCH, cwd=work, env=env, check=False)  # noqa: E731
    assert "Outside them: src/x.py" in push_it(env).stderr
    done = push_it({**env, "TARGET_BRANCH": TARGET})
    assert done.returncode == 0, done.stderr
