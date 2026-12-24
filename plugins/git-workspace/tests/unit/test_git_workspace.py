"""plugins/git-workspace: its host stage (the repo, its branches, the guard), the changes a run
made (host/changes.py), and its container stage (the clone and the run's branch)."""
import json
import os
import shutil
import subprocess

import pytest
from support.harness import GIT_ENV, REPO, checkout_with_origin, git

from interfaces.driver.host import sessions

OWN = "claude-code/20260102-abc123"  # the run's own branch, as the core names it and hands every stage (RUN_BRANCH, SET-80)


@pytest.fixture
def relocated(relocated):
    """The agent stage as the boot sources it, with the run's branch the core hands every stage
    (RUN_BRANCH: OWN, unless a test hands another)."""
    def run(plugin, paths, **env):
        return relocated(plugin, paths, **{"RUN_BRANCH": OWN, **env})
    return run


@pytest.fixture
def passed(hosted):
    """`passed(**env)`: git-workspace's host stage (plugin.py) in a run's: what it hands the container's
    environment."""
    def run(**env):
        return dict(e[len("env:"):].split("=", 1) for e in hosted("git-workspace", **env).spec.entries if e.startswith("env:"))
    return run


def test_git_workspace_hands_over_the_core_repo_url_and_clones_nothing_here(sb, passed):
    """GW-02, CFG-09: the repo is the core's REPO_URL, the project's; the directory run.sh was
    started in is nothing to it, a checkout with an origin even."""
    checkout_with_origin(sb)
    url = "https://example.com/core.git"
    assert passed(REPO_URL=url) == {"REPO_URL": url, "BRANCH_GUARD": "1"}
    assert passed() == {"BRANCH_GUARD": "1"}


def test_git_workspace_takes_a_url_repo_without_a_checkout(sb, passed):
    """A project whose repo is a git URL: the container finds the default branch."""
    url = "git@github.com:acme/w.git"
    assert passed(REPO_URL=url) == {"REPO_URL": url, "BRANCH_GUARD": "1"}
    assert passed(REPO_URL=url, BASE_BRANCH="dev") == {
        "REPO_URL": url, "BASE_BRANCH": "dev", "BRANCH_GUARD": "1"}


def test_git_workspace_without_a_repo_hands_over_none(sb, passed):
    """A project with no repo: the container starts an empty one."""
    assert passed() == {"BRANCH_GUARD": "1"}


def test_git_workspace_branch_guard_can_be_switched_off_and_the_identity_set(sb, passed):
    sb.config({"plugins": {"git-workspace": {"branchGuard": False, "userName": "Bot", "userEmail": "bot@x"}}})
    assert passed() == {"GIT_USER_NAME": "Bot", "GIT_USER_EMAIL": "bot@x"}


def test_git_workspace_cuts_from_the_target_branch_unless_the_project_names_a_base(sb, passed):
    """TARGET_BRANCH, the core's (the role's targetBranch for the project's group): where the work
    lands. A run's branch is cut from it unless the project names its own base branch; whether origin
    has it, the clone in the container finds out."""
    url = "git@github.com:acme/w.git"
    assert passed(REPO_URL=url, TARGET_BRANCH="develop") == {
        "REPO_URL": url, "BASE_BRANCH": "develop", "BRANCH_GUARD": "1"}
    assert passed(REPO_URL=url, TARGET_BRANCH="develop", BASE_BRANCH="main")["BASE_BRANCH"] == "main"


def test_git_workspace_neither_cuts_from_nor_requires_a_target_of_the_runs_own_branch(sb, passed):
    """A target naming {branch} (integration/{branch}) is made later, from the run's branch: the run
    is cut from the project's base branch, else the default one, and origin need not have it yet (#199)."""
    target = "integration/{branch}"
    url = "git@github.com:acme/w.git"
    assert passed(REPO_URL=url, TARGET_BRANCH=target) == {
        "REPO_URL": url, "BRANCH_GUARD": "1"}
    assert passed(REPO_URL=url, TARGET_BRANCH=target, BASE_BRANCH="main")["BASE_BRANCH"] == "main"


def test_git_workspace_asks_the_page_for_a_runs_changes_since_the_runs_own_base(sb, viewed):
    """The view names no base (it has no role, so no targetBranch): each run's is its own,
    BASE_BRANCH in its container (WEB-126, WEB-196)."""
    for config in ({}, {"targetBranch": "develop"}, {"plugins": {"git-workspace": {"baseBranch": "trunk"}}}):
        gw = {"enabled": True, **config.get("plugins", {}).get("git-workspace", {})}
        sb.config({**config, "repo": "https://example.com/w.git", "plugins": {"git-workspace": gw}})
        commands = viewed()["commands"]["git-workspace"]
        assert commands["changes"][1:] == [] and commands["diff"][1:] == ["--diff", "", "{arg}"]


def test_a_runs_base_is_the_target_its_role_cut_it_from_else_its_projects_base(sb, passed):
    """What its host stage hands the run's container as BASE_BRANCH, which changes.py reads there."""
    url = "https://github.com/acme/w.git"
    base = lambda **env: passed(REPO_URL=url, **env).get("BASE_BRANCH")  # noqa: E731
    assert base(TARGET_BRANCH="develop") == "develop"
    assert base(TARGET_BRANCH="develop", BASE_BRANCH="trunk") == "trunk"
    assert base(TARGET_BRANCH="integration/{branch}") is None and base() is None


def test_a_run_cut_from_its_roles_target_branch_shows_only_its_own_changes(tmp_path, sb, passed):
    """Regression (WEB-126, WEB-196; #274 review): the view has no role, so it named origin's
    default branch as the base, and a run cut from develop listed develop's own commits too."""
    origin, work = tmp_path / "origin.git", tmp_path / "work"
    git("init", "-q", "--bare", "-b", "main", origin, cwd=tmp_path)
    git("clone", "-q", origin, work, cwd=tmp_path)
    for branch, file in (("main", "main.txt"), ("develop", "develop.txt")):
        if branch != "main":
            git("switch", "-qc", branch, cwd=work)
        (work / file).write_text("x\n")
        git("add", ".", cwd=work)
        git("commit", "-qm", file, cwd=work)
        git("push", "-q", "origin", f"HEAD:{branch}", cwd=work)
    git("remote", "set-head", "origin", "main", cwd=work)
    git("switch", "-qc", "claude-code/20261211-abc123", cwd=work)  # the run's branch, cut from its role's target
    (work / "run.txt").write_text("r\n")
    git("add", ".", cwd=work)
    git("commit", "-qm", "the run's", cwd=work)
    # The run's container's BASE_BRANCH, as its host stage handed it for a role whose targetBranch is develop.
    base = passed(REPO_URL=str(origin), TARGET_BRANCH="develop")["BASE_BRANCH"]
    env = {k: v for k, v in GIT_ENV.items()}
    run = lambda *a, **more: subprocess.run([REPO / "plugins/git-workspace/host/changes.py", *a], cwd=work,  # noqa: E731
                                            env={**env, **more}, check=True, capture_output=True, text=True).stdout
    # What the page's command (no base of its own) gives in that container: the run's own changes.
    assert [f["path"] for f in json.loads(run(BASE_BRANCH=base))] == ["run.txt"]
    assert json.loads(run("--diff", "", "run.txt", BASE_BRANCH=base)).endswith("+r\n")
    with pytest.raises(subprocess.CalledProcessError):
        run("--diff", "", "develop.txt", BASE_BRANCH=base)  # not the run's
    assert [f["path"] for f in json.loads(run())] == ["develop.txt", "run.txt"]  # the bug: origin's default branch


def test_git_workspace_hands_no_branch_prefix_of_its_own(sb, passed):
    """SET-23: the group's branchPrefix is the sandbox's own (BRANCH_PREFIX, which the core hands every
    stage): git-workspace declares none and hands none over."""
    checkout_with_origin(sb)
    assert "BRANCH_PREFIX" not in passed(BRANCH_PREFIX="from-the-core")


def test_git_workspace_lists_the_files_a_run_changed_since_it_left_main(tmp_path, monkeypatch):
    monkeypatch.delenv("BASE_BRANCH", raising=False)  # this process's own, where the tests run in a sandbox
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


def test_git_workspace_gives_a_changed_files_diff_since_the_same_base(tmp_path, monkeypatch):
    monkeypatch.delenv("BASE_BRANCH", raising=False)
    git = lambda *a: subprocess.run(["git", "-C", tmp_path, "-c", "user.name=t", "-c", "user.email=t@t", *a],  # noqa: E731
                                    check=True, capture_output=True)
    git("init", "-q", "-b", "main")
    (tmp_path / "keep.txt").write_text("".join(f"{n}\n" for n in range(1, 11)))
    (tmp_path / "gone.txt").write_text("x\n")
    (tmp_path / "same.txt").write_text("s\n")
    git("add", ".")
    git("commit", "-qm", "base")
    git("switch", "-qc", "work")
    (tmp_path / "keep.txt").write_text((tmp_path / "keep.txt").read_text().replace("5\n", "five\n"))
    git("commit", "-qam", "edit")  # committed on the branch: the base is main, not HEAD
    (tmp_path / "gone.txt").unlink()
    (tmp_path / "new file.txt").write_text("1\n")  # untracked
    diff = lambda *a: subprocess.run([REPO / "plugins/git-workspace/host/changes.py", "--diff", *a],  # noqa: E731
                                     cwd=tmp_path, capture_output=True, text=True)
    keep = json.loads(diff("", "keep.txt").stdout)
    assert keep.split("@@", 1)[1] == " -2,7 +2,7 @@\n 2\n 3\n 4\n-5\n+five\n 6\n 7\n 8\n"  # 3 lines around it
    assert json.loads(diff("main", "keep.txt").stdout) == keep
    assert json.loads(diff("", "gone.txt").stdout).endswith("@@ -1 +0,0 @@\n-x\n")
    assert json.loads(diff("", "new file.txt").stdout).endswith("@@ -0,0 +1 @@\n+1\n")


def test_git_workspace_refuses_the_diff_of_a_path_it_did_not_list(tmp_path):
    """SEC-27: only a changed file's: not an unchanged one, one outside, nor a flag or pathspec git would read."""
    subprocess.run(["git", "init", "-q", "-b", "main", tmp_path], check=True)
    (tmp_path / "same.txt").write_text("s\n")
    subprocess.run(["git", "-C", tmp_path, "add", "."], check=True)
    subprocess.run(["git", "-C", tmp_path, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "s"], check=True)
    (tmp_path / "new.txt").write_text("n\n")
    for path in ["same.txt", "/etc/passwd", "../x", "--output=planted", ":(glob)*", "*"]:
        done = subprocess.run([REPO / "plugins/git-workspace/host/changes.py", "--diff", "main", path],
                              cwd=tmp_path, capture_output=True, text=True)
        assert (done.returncode, done.stdout, done.stderr) == (1, "", "changes.py: not a changed file\n"), path
    assert not (tmp_path / "planted").exists()


def test_git_workspace_lists_everything_in_a_repo_with_no_branch_to_have_left(tmp_path):
    """A project with no repo: the core starts one of the run's own, no remote, git-workspace only the run's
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


@pytest.fixture
def in_run(sb):
    """`in_run(**docker)`: the run abc123 open on a sandbox service in the test's HOME, over a stand-in docker so
    made: (that docker, `changes(*args)`: changes.py as the run's page command's job runs it, SBX-22, SVC-67)."""
    from acceptance.services import open_run
    from support.stages import ensure_daemon, signed
    started = []

    def go(**how):
        docker = sb.docker(**how)
        env = sb._env({"WEB_RUN_ID": "abc123"})
        started.append(ensure_daemon(env, "sandbox"))
        assert "ok" in open_run(sb.home, "abc123-0f0f0f0f", env, name="sandbox")
        env["SANDBOX_SERVICE_TOKEN"] = signed("plugin:git-workspace@abc123-0f0f0f0f", env)
        return docker, lambda *args, cwd: subprocess.run([REPO / "plugins/git-workspace/host/changes.py", *args], cwd=cwd,
                                                         env=env, capture_output=True, text=True)
    yield go
    for daemon in started:
        if daemon is not None:
            daemon.stop()


def test_git_workspace_lists_a_runs_changes_in_its_container_not_on_the_host(sb, in_run):
    """The checkout's .git/config is the agent's: git on the host would run its core.fsmonitor as you."""
    checkout = sb.tmp / "checkout"
    checkout.mkdir()
    subprocess.run(["git", "init", "-q", checkout], check=True)
    planted = sb.tmp / "planted"
    subprocess.run(["git", "-C", checkout, "config", "core.fsmonitor", f"touch {planted}; false"], check=True)
    # The agent user by number: the entrypoint renumbers `node`, which a command started as `node` misses.
    docker, changes = in_run(on_exec='if [ "$3" = 0 ]; then echo 999:1000; exit; fi\n'
                                     f'cat >"{sb.tmp}/stdin"; echo "[]"\n')
    docker.running("sandbox-abc123")
    done = changes("trunk", cwd=checkout)
    assert done.returncode == 0 and json.loads(done.stdout) == [] and not planted.exists(), done.stderr
    who, asked = docker.calls("exec")
    assert who[1:3] == ["--user", "0"] and who[-3:] == ["sh", "-c", 'echo "$(id -u node):$(id -g node)"']
    assert asked[1:6] == ["--user", "999:1000", "--workdir", "/workspace", "--interactive"] and asked[-3:] == ["python3", "-", "trunk"]
    assert (sb.tmp / "stdin").read_text() == (REPO / "plugins/git-workspace/host/changes.py").read_text()
    assert changes("--diff", "", "a.txt", cwd=checkout).returncode == 0  # SEC-26: a diff too
    assert docker.calls("exec")[-1][-5:] == ["python3", "-", "--diff", "", "a.txt"] and not planted.exists()


def test_git_workspace_says_when_the_runs_container_has_no_agent_user_or_is_not_there(sb, in_run):
    docker, changes = in_run(on_exec="echo no such user >&2; exit 1\n")
    gone = changes(cwd=sb.tmp)
    assert (gone.returncode, gone.stdout) == (1, "") and "changes.py: sandbox-abc123: " in gone.stderr and "No such container" in gone.stderr
    docker.running("sandbox-abc123")
    done = changes(cwd=sb.tmp)
    assert (done.returncode, done.stdout) == (1, "")
    assert done.stderr == "changes.py: no agent user in sandbox-abc123: no such user\n"


def test_git_workspace_leaves_out_a_nested_repository(tmp_path):
    """git lists a repository inside the checkout as one untracked directory: not a file it changed."""
    subprocess.run(["git", "init", "-q", "-b", "main", tmp_path], check=True)
    subprocess.run(["git", "init", "-q", tmp_path / "vendored"], check=True)
    (tmp_path / "vendored/x.txt").write_text("x\n")
    (tmp_path / "new.txt").write_text("y\n")
    done = subprocess.run([REPO / "plugins/git-workspace/host/changes.py"], cwd=tmp_path, check=True,
                          capture_output=True, text=True)
    assert json.loads(done.stdout) == [{"path": "new.txt", "status": "A", "added": 1, "removed": 0}]

def test_git_workspace_tells_the_page_how_to_list_a_runs_changes(sb, viewed):
    """MIR-07: commands the web UI runs in a run's mirror, the view's `checkout`."""
    sb.config({"repo": "https://example.com/w.git", "plugins": {"git-workspace": {"enabled": True}}})
    said = viewed()
    assert said["commands"]["git-workspace"] == {"changes": [str(REPO / "plugins/git-workspace/host/changes.py")],
                                                 "diff": [str(REPO / "plugins/git-workspace/host/changes.py"), "--diff", "", "{arg}"]}
    assert said["checkout"] == f"{sb.home}/.agent-workspaces/*-{{run_id}}"
    sb.config({"targetBranch": "develop", "plugins": {"git-workspace": {"enabled": True, "baseBranch": "trunk"}}})
    assert viewed()["commands"]["git-workspace"]["changes"][1:] == []  # the run's own base, in its container


def test_git_workspace_hands_no_pull_request_to_a_run(sb, viewed, polled):
    """PLG-67: no tie: a pull request on a per-run branch <prefix>/<yyyymmdd>-<RUN_ID> is listed as it
    is, handed to no run (the runs' records say which run works on a branch, SET-82)."""
    (polled.root / "git-workspace").symlink_to(REPO / "plugins/git-workspace")
    sb.config({"repo": "https://example.com/w.git", "plugins": {"lister": {"enabled": True}, "git-workspace": {"enabled": True}}})
    [item] = viewed()["run_items"]
    assert item["branch"] == "claude-code/20261112-09fc4c" and "run_id" not in item


# --- agent-init.sh: the run's clone and branch, in /workspace (here a directory of the test's) ---

SHOW = 'printf "%s\\n" "$AGENT_BRANCH" "$AGENT_BRANCH_PREFIX" "$(git symbolic-ref --short HEAD)" ' \
       '"$(git config user.name)" "$(git config user.email)" "${GIT_CONFIG_COUNT:-}"'


def provision(sb, relocated, **env):
    """git-workspace's agent-init.sh in a fresh /workspace (with no REPO_URL, the empty repo the
    core starts there, as agent-stage.sh does); what it exported and made:
    (Run, [branch, prefix, HEAD, name, email, count])."""
    shutil.rmtree(sb.tmp / "ws", ignore_errors=True)
    if not env.get("REPO_URL"):
        git("init", "-q", "-b", "main", sb.tmp / "ws", cwd=sb.tmp)
    run = relocated("git-workspace", {"/workspace": sb.tmp / "ws"}, after=SHOW, **env).ok()
    return run, run.out.splitlines()[-6:]


def origin_with(sb, *branches):
    """A bare origin whose default branch is the first of branches, each with a commit of its own name."""
    origin = sb.tmp / "origin.git"
    git("init", "-q", "--bare", "-b", branches[0], origin, cwd=sb.tmp)
    git("clone", "-q", origin, sb.tmp / "seed", cwd=sb.tmp)
    for b in branches:
        git("switch", "-q", "--orphan", b, cwd=sb.tmp / "seed")
        git("commit", "-q", "--allow-empty", "-m", b, cwd=sb.tmp / "seed")
        git("push", "-q", "origin", b, cwd=sb.tmp / "seed")
    return origin


def test_git_workspace_without_a_repo_puts_the_cores_empty_one_on_the_runs_branch(sb, relocated):
    run, said = provision(sb, relocated, BRANCH_GUARD="1")
    assert said == ["claude-code/20260102-abc123", "claude-code", "claude-code/20260102-abc123",
                    "Claude Code", "claude@sandbox.local", "1"]
    assert git("remote", cwd=sb.tmp / "ws") == ""
    assert run.prompt.startswith(f"You are working in a new git repository at {sb.tmp}/ws, with no remote, "
                                 "on the branch claude-code/20260102-abc123")
    assert run.prompt.endswith(" Stay on this branch for all of your work.\n")  # no remote: nothing to guard


def test_git_workspace_clones_and_branches_off_the_default_branch(sb, relocated):
    origin = origin_with(sb, "trunk", "main")
    run, said = provision(sb, relocated, REPO_URL=origin)
    assert said[2] == "claude-code/20260102-abc123" and said[5] == ""  # no guard asked for
    assert git("log", "-1", "--format=%s", cwd=sb.tmp / "ws") == "trunk\n"
    assert "created for this sandbox run (RUN_ID=abc123) off trunk." in run.prompt
    _, said = provision(sb, relocated, REPO_URL=origin, BASE_BRANCH="main")  # into a fresh /workspace
    assert git("log", "-1", "--format=%s", cwd=sb.tmp / "ws") == "main\n"


def test_the_branch_a_run_works_on_of_its_own_carries_its_run_id_as_the_core_finds_it(sb, relocated):
    """DEV-82: the core takes a per-run branch for its run's (sessions.PER_RUN), and so for its demo
    lock: the branch git-workspace works on, the core's RUN_BRANCH under the agent's prefix or an
    explicit one, is one."""
    origin = origin_with(sb, "main")
    for branch in (OWN, "feature/20260102-abc123", "team/bots/20260102-abc123"):
        assert provision(sb, relocated, REPO_URL=origin, RUN_BRANCH=branch)[1][2] == branch
        found = sessions.PER_RUN.fullmatch(branch)
        assert found and found[1] == "abc123", branch
        assert set(sessions.demo_locks("app", "ffffff", branch)) == {f"demo app branch {branch}", "demo app run abc123"}


def test_git_workspace_guards_the_branch_after_hooks_already_configured(sb, relocated):
    run = relocated("git-workspace", {"/workspace": sb.tmp / "ws"}, REPO_URL=origin_with(sb, "main"), BRANCH_GUARD="1",
                    GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="safe.directory", GIT_CONFIG_VALUE_0="*",
                    after='echo "$GIT_CONFIG_COUNT $GIT_CONFIG_KEY_1=$GIT_CONFIG_VALUE_1"').ok()
    assert run.out.splitlines()[-1] == f"2 core.hooksPath={REPO}/plugins/git-workspace/bin/hooks"
    assert run.prompt.endswith(" Only this branch can be pushed: a pre-push hook rejects any other ref.\n")


def test_git_workspace_names_a_runs_identity_after_its_explicit_prefix_unless_the_project_does(sb, relocated):
    origin = origin_with(sb, "main")
    assert provision(sb, relocated, REPO_URL=origin, BRANCH_PREFIX="feature", RUN_BRANCH="feature/20260102-abc123")[1][:5] == [
        "feature/20260102-abc123", "feature", "feature/20260102-abc123", "feature", "feature@sandbox.local"]
    assert provision(sb, relocated, BRANCH_PREFIX="feature", GIT_USER_NAME="Bot", GIT_USER_EMAIL="bot@x")[1][3:5] == [
        "Bot", "bot@x"]
    assert provision(sb, relocated, AGENT="copilot", RUN_BRANCH="copilot/20260102-abc123")[1][:2] == [
        "copilot/20260102-abc123", "copilot"]


def test_git_workspace_resumes_the_runs_branch_and_points_at_its_pull_request(sb, relocated):
    origin = origin_with(sb, "main", "claude-code/20251231-abc123")
    sb.stub("gh", 'echo "$*" >>"$HOME/gh-calls"; echo "#7 https://github.com/o/r/pull/7"')
    run, said = provision(sb, relocated, REPO_URL=origin, BASE_BRANCH="main", RESUME="1", RUN_BRANCH="claude-code/20251231-abc123")
    assert said[0] == said[2] == "claude-code/20251231-abc123"  # the name the core kept: the day it was created
    assert git("log", "-1", "--format=%s", cwd=sb.tmp / "ws") == "claude-code/20251231-abc123\n"
    assert run.prompt.startswith("You are resuming an existing sandbox run (RUN_ID=abc123) on its existing branch "
                                 "claude-code/20251231-abc123. A pull request is already open for this branch: "
                                 "#7 https://github.com/o/r/pull/7.")
    assert (sb.home / "gh-calls").read_text().startswith("pr view claude-code/20251231-abc123 --json number,url,state")
    sb.stub("gh", "exit 1")  # none open, or no gh at all
    run, _ = provision(sb, relocated, REPO_URL=origin, BASE_BRANCH="main", RESUME="1", RUN_BRANCH="claude-code/20251231-abc123")
    assert "pull request" not in run.prompt


def test_git_workspace_resuming_a_run_that_never_pushed_starts_its_branch_afresh(sb, relocated):
    run, said = provision(sb, relocated, REPO_URL=origin_with(sb, "main"), BASE_BRANCH="main", RESUME="1")
    assert said[2] == "claude-code/20260102-abc123" and "off main" in run.prompt


def test_git_workspace_tells_no_run_to_commit_push_or_open_a_pull_request(sb, relocated):
    """Where the clone is and on which branch is git-workspace's to say; what to do with it is the
    role's briefing's: a reviewer's token cannot push (#185)."""
    origin = origin_with(sb, "main", "claude-code/20251231-abc123")
    sb.stub("gh", 'echo "#7 https://github.com/o/r/pull/7"')
    for env in ({}, {"REPO_URL": origin, "BRANCH_GUARD": "1"},
                {"REPO_URL": origin, "RESUME": "1", "RUN_BRANCH": "claude-code/20251231-abc123"}):
        prompt = provision(sb, relocated, BASE_BRANCH="main", **env)[0].prompt.lower()
        assert "commit" not in prompt and "push it" not in prompt and "push your" not in prompt
        assert "push follow-up" not in prompt and "open a new pr" not in prompt


def test_git_workspace_puts_a_run_started_on_a_branch_on_that_branch_and_guards_it(sb, relocated):
    """run.sh --branch (a pull request's): the run works on that existing branch, fresh or resumed,
    and it is the one branch the guard lets it push."""
    origin = origin_with(sb, "main", "fix/login", "claude-code/20251231-abc123")
    sb.stub("gh", 'echo "$*" >>"$HOME/gh-calls"; echo "#9 https://github.com/o/r/pull/9"')
    for resume in ("0", "1"):
        run, said = provision(sb, relocated, REPO_URL=origin, BASE_BRANCH="main", RUN_BRANCH="fix/login",
                              BRANCH_GUARD="1", RESUME=resume)
        assert said[0] == said[2] == "fix/login"
        assert git("log", "-1", "--format=%s", cwd=sb.tmp / "ws") == "fix/login\n"
        assert git("rev-parse", "--abbrev-ref", "@{upstream}", cwd=sb.tmp / "ws") == "origin/fix/login\n"
        if resume == "0":
            assert run.prompt.startswith(f"You are working in an isolated clone at {sb.tmp}/ws on the existing branch fix/login, "
                                         "which this sandbox run (RUN_ID=abc123) was started on. It is the branch of the open "
                                         "pull request #9 https://github.com/o/r/pull/9.")
        else:  # GW-07: a resumed run is told it resumes, on the branch origin has
            assert run.prompt.startswith("You are resuming an existing sandbox run (RUN_ID=abc123) on its existing branch "
                                         "fix/login. A pull request is already open for this branch: #9 https://github.com/o/r/pull/9.")
        assert run.prompt.endswith(" Only this branch can be pushed: a pre-push hook rejects any other ref.\n")
    assert (sb.home / "gh-calls").read_text().startswith("pr view fix/login --json number,url,state")


def test_git_workspace_cuts_a_branch_origin_does_not_have(sb, relocated):
    """GW-20: a run's branch origin does not have (run.sh --branch's among them) is cut afresh."""
    shutil.rmtree(sb.tmp / "ws", ignore_errors=True)
    run = relocated("git-workspace", {"/workspace": sb.tmp / "ws"}, REPO_URL=origin_with(sb, "main"), BASE_BRANCH="main",
                    RUN_BRANCH="from-a-fork").ok()
    assert git("symbolic-ref", "--short", "HEAD", cwd=sb.tmp / "ws") == "from-a-fork\n"
    assert "off main" in run.prompt


def test_git_workspace_puts_the_empty_repo_on_a_branch_run_sh_names(sb, relocated):
    """GW-03: no repo, and run.sh --branch names one: the core's empty repo is put on it."""
    _, said = provision(sb, relocated, RUN_BRANCH="fix/login")
    assert said[2] == "fix/login"


def test_git_workspace_stops_a_run_the_core_named_no_branch_for(sb, relocated):
    """GW-04: the run's branch is the core's RUN_BRANCH alone; without one there is nothing to work on."""
    relocated("git-workspace", {"/workspace": sb.tmp / "ws"}, RUN_BRANCH="").dies("the run has no branch (RUN_BRANCH)")


def test_git_workspace_tells_the_run_where_its_work_lands(sb, relocated):
    """The target branch (the core's TARGET_BRANCH): the run's branch is cut from it (the host stage hands it over as
    BASE_BRANCH too), and the agent hears where a pull request of it goes. Forge-neutral: no gh."""
    origin = origin_with(sb, "main", "develop", "claude-code/20251231-abc123")
    sb.stub("gh", "exit 1")
    run, _ = provision(sb, relocated, REPO_URL=origin, BASE_BRANCH="develop", TARGET_BRANCH="develop")
    assert git("log", "-1", "--format=%s", cwd=sb.tmp / "ws") == "develop\n"
    assert ("off develop. Its work lands on develop: a pull or merge request for it targets develop, "
            "not the repository's default branch.") in run.prompt
    run, _ = provision(sb, relocated, REPO_URL=origin, BASE_BRANCH="main", TARGET_BRANCH="develop", RESUME="1")
    assert "Its work lands on develop" in run.prompt
    run, _ = provision(sb, relocated, REPO_URL=origin, BASE_BRANCH="main")
    assert "lands on" not in run.prompt
    run, _ = provision(sb, relocated, TARGET_BRANCH="develop")  # no remote
    assert "lands on" not in run.prompt


def test_git_workspace_expands_a_target_of_the_runs_own_branch(sb, relocated):
    """integration/{branch}: {branch} is the run's branch, and TARGET_BRANCH the expanded name for the
    agent's tools (token-auth's gh), the agent told it does not exist yet (#199)."""
    origin = origin_with(sb, "main", "fix/login")
    sb.stub("gh", "exit 1")
    shutil.rmtree(sb.tmp / "ws", ignore_errors=True)
    run = relocated("git-workspace", {"/workspace": sb.tmp / "ws"}, after='sh -c \'echo "$TARGET_BRANCH"\'',
                    REPO_URL=origin, BASE_BRANCH="main", TARGET_BRANCH="integration/{branch}").ok()
    assert run.out.endswith("integration/claude-code/20260102-abc123\n")  # exported
    assert git("log", "-1", "--format=%s", cwd=sb.tmp / "ws") == "main\n"  # cut from the base
    assert (" Its work lands on integration/claude-code/20260102-abc123: a pull or merge request for it targets "
            "integration/claude-code/20260102-abc123, not the repository's default branch. "
            "integration/claude-code/20260102-abc123 does not exist yet: it is created once this branch's unit "
            "tests pass, so open the pull request after that.") in run.prompt
    shutil.rmtree(sb.tmp / "ws", ignore_errors=True)
    run = relocated("git-workspace", {"/workspace": sb.tmp / "ws"}, after='echo "$TARGET_BRANCH"', REPO_URL=origin,
                    BASE_BRANCH="main", RUN_BRANCH="fix/login", TARGET_BRANCH="{branch}-a/{branch}").ok()
    assert run.out.endswith("fix/login-a/fix/login\n")  # every {branch}, on a branch it was started on too
    run, _ = provision(sb, relocated, REPO_URL=origin, BASE_BRANCH="main", TARGET_BRANCH="develop")
    assert "does not exist yet" not in run.prompt


def test_git_workspace_refuses_a_base_branch_a_url_repo_does_not_have(sb, relocated):
    shutil.rmtree(sb.tmp / "ws", ignore_errors=True)
    relocated("git-workspace", {"/workspace": sb.tmp / "ws"}, REPO_URL=origin_with(sb, "main"),
              BASE_BRANCH="develop").dies("origin has no branch 'develop' to cut from")


@pytest.mark.parametrize("resume", ["0", "1"])
def test_git_workspace_stops_a_run_on_origins_default_branch(sb, relocated, resume):
    """GW-42: the run's branch is origin's default branch (trunk): the run stops, new or resumed,
    naming it, whatever the role; origin's other branches are still worked on (GW-05)."""
    origin = origin_with(sb, "trunk", "main")
    shutil.rmtree(sb.tmp / "ws", ignore_errors=True)
    relocated("git-workspace", {"/workspace": sb.tmp / "ws"}, REPO_URL=origin, RUN_BRANCH="trunk", RESUME=resume,
              ORCHESTRATES="1").dies("trunk is the repository's default branch: no session works on the repo's default branch")
    _, said = provision(sb, relocated, REPO_URL=origin, RUN_BRANCH="main", RESUME=resume)
    assert said[2] == "main"
