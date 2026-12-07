"""plugins/git-workspace/bin/hooks/: the branch guard, as git runs it for every agent."""
import os
import subprocess

import pytest

from support.harness import REPO

HOOKS = REPO / "plugins/git-workspace/bin/hooks"
BRANCH = "claude-code/20260102-abc123"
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


def test_without_the_guard_git_runs_no_hook_of_ours(tmp_path):
    work = clone(tmp_path)
    assert git("push", "-q", "origin", "HEAD:main", cwd=work, env=BASE).returncode == 0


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


def test_a_repo_without_hooks_of_its_own_commits_as_usual(tmp_path):
    work = clone(tmp_path)
    assert git("commit", "-q", "--allow-empty", "-m", "x", cwd=work).returncode == 0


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
