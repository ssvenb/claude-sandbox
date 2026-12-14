"""Acceptance tests of REQUIREMENTS.md's Settings › Target branch (SET-16, SET-38) and › Plugin
settings (SET-20, SET-22): the run's branch the git-workspace plugin starts, where it cuts it from, the
target branch it expands, and the identity it commits with. Its host stage (plugin.py) on the
project's configuration, then its agent stage (agent-init.sh) as the boot sources it, with what the
host stage handed and the core's TARGET_BRANCH (SET-37), /workspace moved into the test's directory;
origin a bare repository of the test's own."""
import json

import pytest
from support.harness import REPO, git

RUN_ID, RUN_DATE = "0a1b2c", "20261214"
OWN = f"claude-code/{RUN_DATE}-{RUN_ID}"  # the run's branch: claude's prefix, the run's date and id


@pytest.fixture
def origin(sb):
    """A bare origin whose default branch (HEAD) is main, with dev and trunk beside it, each a commit
    of its own: {branch: its commit}."""
    path = sb.tmp / "origin.git"
    git("init", "-q", "--bare", "-b", "main", path, cwd=sb.tmp)
    seed = sb.tmp / "seed"
    git("clone", "-q", path, seed, cwd=sb.tmp)
    commits = {}
    for branch in ("main", "dev", "trunk"):
        git("checkout", "-q", "--orphan", branch, cwd=seed)
        (seed / "f").write_text(branch)
        git("add", "f", cwd=seed)
        git("commit", "-q", "-m", branch, cwd=seed)
        git("push", "-q", "origin", f"HEAD:{branch}", cwd=seed)
        commits[branch] = git("rev-parse", "HEAD", cwd=seed).strip()
    commits["path"] = path
    commits["seed"] = seed
    return commits


@pytest.fixture
def started(sb, relocated, origin):
    """`started(config, target=None, **env)`: git-workspace's host stage on the project's `config`
    (its repo origin's), then its agent stage with what it handed, TARGET_BRANCH `target` (the role's
    target branch, as the core hands it) and `env`: (the stage's Run, its /workspace)."""
    def run(config, target=None, **env):
        config = json.loads(json.dumps(config))
        config.setdefault("plugins", {}).setdefault("git-workspace", {}).setdefault("repo", str(origin["path"]))
        if target is not None:
            config["targetBranch"] = target
        sb.config(config)
        host = sb.plugin("git-workspace", **({"TARGET_BRANCH": target} if target else {})).ok()
        ws = sb.tmp / "workspace"
        stage = relocated("git-workspace", {"/workspace": ws}, AGENT="claude", RUN_ID=RUN_ID, RUN_DATE=RUN_DATE,
                          **{"RESUME": "0", **host.env, **({"TARGET_BRANCH": target} if target else {}), **env},
                          after='echo "TARGET_BRANCH=${TARGET_BRANCH:-}"; echo "AGENT_BRANCH=$AGENT_BRANCH"')
        return stage, ws
    return run


def head(ws):
    return git("rev-parse", "HEAD", cwd=ws).strip(), git("rev-parse", "--abbrev-ref", "HEAD", cwd=ws).strip()


def said(stage, name):
    return dict(line.split("=", 1) for line in stage.out.splitlines() if "=" in line)[name]


# --- SET-20 ----------------------------------------------------------------------------------------

def test_SET_20_a_new_branch_is_cut_from_the_projects_base_branch_where_set(started, origin):
    """SET-20: baseBranch trunk, the role's target branch dev: the run's new branch is cut from trunk."""
    stage, ws = started({"plugins": {"git-workspace": {"baseBranch": "trunk"}}}, target="dev")
    stage.ok()
    assert head(ws) == (origin["trunk"], OWN)


def test_SET_20_else_from_the_roles_target_branch(started, origin):
    """SET-20: no baseBranch, the role's target branch dev (no {branch} in it): cut from dev."""
    stage, ws = started({}, target="dev")
    stage.ok()
    assert head(ws) == (origin["dev"], OWN)


@pytest.mark.parametrize("target", [None, "integration/{branch}"])
def test_SET_20_else_from_the_repos_default_branch(started, origin, target):
    """SET-20: no baseBranch, and no target branch of the role's (or one naming {branch}): cut from the
    repo's own default branch, origin/HEAD (main)."""
    stage, ws = started({}, target=target)
    stage.ok()
    assert head(ws) == (origin["main"], OWN)


def test_SET_20_a_resumed_runs_branch_it_pushed_before_is_not_cut_again(started, origin, sb):
    """SET-20: a resumed run whose branch origin has (it pushed it before): that branch, as it was, not
    one cut from the base branch."""
    seed = origin["seed"]
    git("checkout", "-q", "-B", OWN, origin["dev"], cwd=seed)
    (seed / "g").write_text("the run's")
    git("add", "g", cwd=seed)
    git("commit", "-q", "-m", "the run's", cwd=seed)
    git("push", "-q", "origin", f"HEAD:{OWN}", cwd=seed)
    pushed = git("rev-parse", "HEAD", cwd=seed).strip()
    stage, ws = started({"plugins": {"git-workspace": {"baseBranch": "trunk"}}}, RESUME="1")
    stage.ok()
    assert head(ws) == (pushed, OWN)


# --- SET-16, SET-38 --------------------------------------------------------------------------------

@pytest.mark.parametrize("target, expanded", [
    ("integration/{branch}", f"integration/{OWN}"),
    ("{branch}-review", f"{OWN}-review"),
    ("a/{branch}/b/{branch}", f"a/{OWN}/b/{OWN}"),
])
def test_SET_16_each_branch_in_the_target_is_the_runs_own_branch_in_the_container(started, target, expanded):
    """SET-16: the role's target branch names {branch}: in the container TARGET_BRANCH is the name with
    each {branch} replaced by the run's own branch."""
    stage, _ = started({}, target=target)
    stage.ok()
    assert said(stage, "TARGET_BRANCH") == expanded


def test_SET_38_origin_need_not_have_a_target_of_the_runs_own_branch(started, origin):
    """SET-38: integration/{branch}, which origin does not have: the run starts, its branch made."""
    stage, ws = started({}, target="integration/{branch}")
    stage.ok()
    assert "❌" not in stage.err, stage.err
    assert head(ws)[1] == OWN


# --- SET-22 ----------------------------------------------------------------------------------------

def identity(ws):
    return git("config", "user.name", cwd=ws).strip(), git("config", "user.email", cwd=ws).strip()


def test_SET_22_commits_with_the_groups_user_name_and_email(started):
    """SET-22: userName and userEmail (the project group's) set, a branchPrefix too: those."""
    stage, ws = started({"plugins": {"git-workspace": {"userName": "Bot", "userEmail": "bot@example.com", "branchPrefix": "team"}}})
    stage.ok()
    assert identity(ws) == ("Bot", "bot@example.com")


def test_SET_22_unset_they_are_the_groups_branch_prefix(started):
    """SET-22: neither set, the group's branchPrefix team: team and team@sandbox.local."""
    stage, ws = started({"plugins": {"git-workspace": {"branchPrefix": "team"}}})
    stage.ok()
    assert identity(ws) == ("team", "team@sandbox.local")


def test_SET_22_with_no_prefix_either_they_are_the_agent_manifests_identity(started):
    """SET-22: no userName, userEmail nor branchPrefix: the agent manifest's identity (claude's git
    userName; its userEmail, else <agent>@sandbox.local)."""
    git_of = json.loads((REPO / "agents/claude/agent.json").read_text())["git"]
    stage, ws = started({})
    stage.ok()
    assert identity(ws) == (git_of["userName"], git_of.get("userEmail") or "claude@sandbox.local")
