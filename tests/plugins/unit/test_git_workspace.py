"""plugins/git-workspace: its host stage (the repo, its branches, the guard), and the changes a run
made (host/changes.py)."""
import json
import os
import subprocess

from support.harness import REPO

# --- git-workspace -------------------------------------------------------------------------

GIT_ENV = {"PATH": os.environ["PATH"], "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}


def git(*args, cwd):
    return subprocess.run(["git", *map(str, args)], cwd=cwd, env=GIT_ENV, check=True,
                          capture_output=True, text=True).stdout


def checkout_with_origin(sb, branch="main"):
    origin = sb.tmp / "origin.git"
    git("init", "-q", "--bare", "-b", branch, origin, cwd=sb.tmp)
    git("clone", "-q", origin, sb.tmp / "seed", cwd=sb.tmp)
    git("commit", "-q", "--allow-empty", "-m", "init", cwd=sb.tmp / "seed")
    git("push", "-q", "origin", f"HEAD:{branch}", cwd=sb.tmp / "seed")
    git("clone", "-q", origin, sb.cwd, cwd=sb.tmp)
    return origin


def test_git_workspace_needs_a_checkout_with_an_origin(sb):
    sb.plugin("git-workspace").dies("is not a git repository")
    git("init", "-q", sb.cwd, cwd=sb.tmp)
    sb.plugin("git-workspace").dies("has no 'origin' remote")


def test_git_workspace_hands_over_the_repo_and_its_default_branch(sb):
    origin = checkout_with_origin(sb)
    assert sb.plugin("git-workspace").ok().env == {"REPO_URL": str(origin), "BASE_BRANCH": "main", "BRANCH_GUARD": "1"}


def test_git_workspace_takes_a_url_repo_without_a_checkout(sb):
    """A project whose repo is a git URL: no HOST_CWD; the container finds the default branch."""
    url = "git@github.com:acme/w.git"
    assert sb.plugin("git-workspace", HOST_CWD="", REPO_URL=url).ok().env == {"REPO_URL": url, "BRANCH_GUARD": "1"}
    assert sb.plugin("git-workspace", HOST_CWD="", REPO_URL=url, BASE_BRANCH="dev").ok().env == {
        "REPO_URL": url, "BASE_BRANCH": "dev", "BRANCH_GUARD": "1"}


def test_git_workspace_without_a_repo_hands_over_none(sb):
    """A project with no repo: the container starts an empty one."""
    assert sb.plugin("git-workspace", HOST_CWD="").ok().env == {"BRANCH_GUARD": "1"}


def test_git_workspace_branch_guard_can_be_switched_off_and_the_identity_set(sb):
    sb.config({"plugins": {"git-workspace": {"branchGuard": False, "userName": "Bot", "userEmail": "bot@x"}}})
    assert sb.plugin("git-workspace", HOST_CWD="").ok().env == {"GIT_USER_NAME": "Bot", "GIT_USER_EMAIL": "bot@x"}


def test_git_workspace_finds_a_default_branch_not_called_main(sb):
    checkout_with_origin(sb, branch="trunk")
    assert sb.plugin("git-workspace").ok().env["BASE_BRANCH"] == "trunk"
    git("remote", "set-head", "origin", "-d", cwd=sb.cwd)  # no origin/HEAD: ask the remote
    assert sb.plugin("git-workspace").ok().env["BASE_BRANCH"] == "trunk"


def test_git_workspace_base_branch_must_exist_on_origin(sb):
    checkout_with_origin(sb)
    assert sb.plugin("git-workspace", BASE_BRANCH="main").ok().env["BASE_BRANCH"] == "main"
    sb.plugin("git-workspace", BASE_BRANCH="nope").dies("origin has no branch 'nope'")


def test_git_workspace_branch_prefix_comes_from_the_projects_file_alone(sb):
    checkout_with_origin(sb)
    prefix = lambda **env: sb.plugin("git-workspace", **env).ok().env.get("BRANCH_PREFIX")  # noqa: E731
    assert prefix(BRANCH_PREFIX="from-shell") is None
    sb.config({"plugins": {"git-workspace": {"branchPrefix": "from-config"}}})
    assert prefix(BRANCH_PREFIX="from-shell") == "from-config"


def test_git_workspace_lists_the_files_a_run_changed_since_it_left_main(tmp_path):
    git = lambda *a: subprocess.run(["git", "-C", tmp_path, "-c", "user.name=t", "-c", "user.email=t@t", *a],  # noqa: E731
                                    check=True, capture_output=True)
    git("init", "-q", "-b", "main")
    (tmp_path / "keep.txt").write_text("a\nb\n")
    (tmp_path / "gone.txt").write_text("x\n")
    git("add", ".")
    git("commit", "-qm", "base")
    git("switch", "-qc", "work")
    (tmp_path / "keep.txt").write_text("a\nc\nd\n")
    git("commit", "-qam", "edit")  # committed on the branch
    (tmp_path / "gone.txt").unlink()  # not even staged
    (tmp_path / "dir").mkdir()
    (tmp_path / "dir/new.txt").write_text("1\n2")  # untracked, no newline at the end
    (tmp_path / "pic.bin").write_bytes(b"\0\1")
    changes = lambda *a: json.loads(subprocess.run([REPO / "plugins/git-workspace/host/changes.py", *a],  # noqa: E731
                                                   cwd=tmp_path, check=True, capture_output=True).stdout)
    assert changes() == [
        {"path": "dir/new.txt", "status": "A", "added": 2, "removed": 0},
        {"path": "gone.txt", "status": "D", "added": 0, "removed": 1},
        {"path": "keep.txt", "status": "M", "added": 2, "removed": 1},
        {"path": "pic.bin", "status": "A", "added": None, "removed": 0},
    ]
    assert changes("main") == changes()  # the base named, as BASE_BRANCH does


def test_git_workspace_lists_everything_in_a_repo_with_no_branch_to_have_left(tmp_path):
    """A project with no repo: git-workspace starts one of the run's own, no remote, only the run's
    branch. What its agent committed is changed as much as what it did not."""
    git = lambda *a: subprocess.run(["git", "-C", tmp_path, "-c", "user.name=t", "-c", "user.email=t@t", *a],  # noqa: E731
                                    check=True, capture_output=True)
    changes = lambda: json.loads(subprocess.run([REPO / "plugins/git-workspace/host/changes.py"],  # noqa: E731
                                                cwd=tmp_path, check=True, capture_output=True).stdout)
    git("init", "-q", "-b", "claude/20260102-abc123")
    (tmp_path / "staged.txt").write_text("a\n")
    git("add", ".")
    assert changes() == [{"path": "staged.txt", "status": "A", "added": 1, "removed": 0}]  # before any commit
    git("commit", "-qm", "first")
    (tmp_path / "staged.txt").write_text("a\nb\n")
    git("commit", "-qam", "second")
    (tmp_path / "new.txt").write_text("x\n")
    assert changes() == [{"path": "new.txt", "status": "A", "added": 1, "removed": 0},
                         {"path": "staged.txt", "status": "A", "added": 2, "removed": 0}]


def test_git_workspace_says_when_git_fails_rather_than_list_no_changes(tmp_path):
    """Not a repository (or one git refuses: dubious ownership) is no answer, not an empty list."""
    done = subprocess.run([REPO / "plugins/git-workspace/host/changes.py"], cwd=tmp_path,
                          env={**os.environ, "GIT_CEILING_DIRECTORIES": str(tmp_path.parent)},
                          capture_output=True, text=True)
    assert done.returncode != 0 and done.stdout == "" and "not a git repository" in done.stderr.lower()


def test_git_workspace_lists_a_runs_changes_in_its_container_not_on_the_host(sb):
    """The checkout's .git/config is the agent's: git on the host would run its core.fsmonitor as you."""
    checkout = sb.tmp / "checkout"
    checkout.mkdir()
    subprocess.run(["git", "init", "-q", checkout], check=True)
    planted = sb.tmp / "planted"
    subprocess.run(["git", "-C", checkout, "config", "core.fsmonitor", f"touch {planted}; false"], check=True)
    # The agent user by number: the entrypoint renumbers `node`, which `docker exec -u node` misses.
    sb.stub("docker", f'if [ "$3" = 0 ]; then echo 999:1000; exit; fi\n'
                      f'printf "%s\\n" "$@" >"{sb.tmp}/argv"; cat >"{sb.tmp}/stdin"; echo "[]"')
    done = subprocess.run([REPO / "plugins/git-workspace/host/changes.py", "trunk"], cwd=checkout,
                          env=sb._env({"WEB_RUN_ID": "abc123"}), check=True, capture_output=True, text=True)
    assert json.loads(done.stdout) == [] and not planted.exists()
    assert (sb.tmp / "argv").read_text().split() == ["exec", "-i", "-u", "999:1000", "-w", "/workspace",
                                                     "sandbox-abc123", "python3", "-", "trunk"]
    assert (sb.tmp / "stdin").read_text() == (REPO / "plugins/git-workspace/host/changes.py").read_text()


def test_git_workspace_says_when_the_runs_container_has_no_agent_user(sb):
    sb.stub("docker", 'echo "Error: No such container: sandbox-abc123" >&2; exit 1')
    done = subprocess.run([REPO / "plugins/git-workspace/host/changes.py"], cwd=sb.tmp,
                          env=sb._env({"WEB_RUN_ID": "abc123"}), capture_output=True, text=True)
    assert (done.returncode, done.stdout) == (1, "")
    assert done.stderr == "changes.py: no agent user in sandbox-abc123: Error: No such container: sandbox-abc123\n"


def test_git_workspace_leaves_out_a_nested_repository(tmp_path):
    """git lists a repository inside the checkout as one untracked directory: not a file it changed."""
    subprocess.run(["git", "init", "-q", "-b", "main", tmp_path], check=True)
    subprocess.run(["git", "init", "-q", tmp_path / "vendored"], check=True)
    (tmp_path / "vendored/x.txt").write_text("x\n")
    (tmp_path / "new.txt").write_text("y\n")
    done = subprocess.run([REPO / "plugins/git-workspace/host/changes.py"], cwd=tmp_path, check=True,
                          capture_output=True, text=True)
    assert json.loads(done.stdout) == [{"path": "new.txt", "status": "A", "added": 1, "removed": 0}]

def test_git_workspace_tells_the_page_how_to_list_a_runs_changes(sb, described):
    changes = lambda: described("git-workspace")["commands"]["git-workspace"]["changes"]  # noqa: E731
    assert [c.endswith("/plugins/git-workspace/host/changes.py") for c in changes()] == [True]
    sb.config({"plugins": {"git-workspace": {"baseBranch": "trunk"}}})
    assert changes()[1:] == ["trunk"]
