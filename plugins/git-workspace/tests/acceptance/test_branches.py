"""Acceptance tests of REQUIREMENTS.md's Settings › Target branch (SET-16, SET-38), › Plugin
settings (SET-20, SET-22), Configuration › Project file (CFG-16, CFG-28) and Plugins › git-workspace
(GW-01, GW-04, GW-06, GW-09, GW-40): whether the plugin runs (its own switch, GW-01), the run's branch
the git-workspace plugin works on (the core's RUN_BRANCH, GW-04), where it cuts it from (a base branch
the run is given, `run.sh --base`, first), the target branch it expands, the identity it commits
with from the group's branchPrefix (the core's BRANCH_PREFIX).
Its host stage (plugin.py) on the project's configuration, then its agent stage (agent-init.sh) as the boot sources it, with what the
host stage handed and the core's TARGET_BRANCH (SET-37), /workspace moved into the test's directory;
origin a bare repository of the test's own. GW-40's and GW-09's go through the run itself as a
driver starts it (`machine`: runs.command(), what run.sh runs, docker stood in for), then the agent
stage with the environment that run handed its container."""
import json

import pytest
from support.harness import git

from acceptance import test_agent_settings

machine = test_agent_settings.machine  # the fixture, as it is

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
    (git-workspace switched on, GW-01; its `repo` origin's, CFG-04), then its agent stage with what
    the core hands every stage (REPO_URL, RUN_BRANCH OWN, SET-80), what the host stage handed,
    TARGET_BRANCH `target` (the role's target branch, as the core hands it) and `env`: (the stage's
    Run, its /workspace)."""
    def run(config, target=None, **env):
        config = json.loads(json.dumps(config))
        config.setdefault("plugins", {}).setdefault("git-workspace", {}).setdefault("enabled", True)
        config.setdefault("repo", str(origin["path"]))
        if target is not None:
            config["targetBranch"] = target
        sb.config(config)
        host = sb.plugin("git-workspace", **({"TARGET_BRANCH": target} if target else {})).ok()
        ws = sb.tmp / "workspace"
        stage = relocated("git-workspace", {"/workspace": ws}, AGENT="claude", RUN_ID=RUN_ID, RUN_DATE=RUN_DATE,
                          **{"RESUME": "0", "REPO_URL": str(origin["path"]), "RUN_BRANCH": OWN, **host.env, **({"TARGET_BRANCH": target} if target else {}), **env},
                          after='echo "TARGET_BRANCH=${TARGET_BRANCH:-}"; echo "AGENT_BRANCH=$AGENT_BRANCH"')
        return stage, ws
    return run


def head(ws):
    return git("rev-parse", "HEAD", cwd=ws).strip(), git("rev-parse", "--abbrev-ref", "HEAD", cwd=ws).strip()


def said(stage, name):
    return dict(line.split("=", 1) for line in stage.out.splitlines() if "=" in line)[name]


# --- SET-20 ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("target", [None, "integration/{branch}"])
def test_SET_20_else_from_the_repos_default_branch(started, origin, target):
    """SET-20, GW-09: no baseBranch, and no target branch of the role's (or one naming {branch}, SET-16):
    cut from the repo's own default branch, origin/HEAD (main)."""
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


# --- GW-40, GW-09, SET-20: the base branch a run is given ------------------------------------------

URL = "https://example.com/acme/widgets.git"  # the project's repo as its settings name it (a git URL)
# The machine's own, not what the run hands its container: left out of the agent stage's environment.
MACHINES = {"PATH", "HOME", "USER", "SHELL", "TMPDIR", "LANG", "TERM", "HOSTNAME", "PWD"}


@pytest.fixture
def launched(machine, relocated, origin, sb):
    """`launched(*args, base=None, target=None, group=None, gw=None)`: the run as a driver starts it
    (`run.sh` with `args`), on a project whose repo (its `repo`, CFG-04) is origin, git-workspace
    switched on (GW-01, `base` its baseBranch, `gw` its other settings in the project's file), the
    project group's settings `group` besides its agent profile, and a role coder whose target branch
    for the project group is `target`; then git-workspace's agent stage with the environment that run
    handed its container (its REPO_URL origin's path in this test): (the run's Done, the stage, its
    /workspace)."""
    def run(*args, base=None, target=None, group=None):
        gw = {"enabled": True, **({"baseBranch": base} if base else {})}
        machine.project.update({"repo": URL, "plugins": {"git-workspace": gw}})
        machine.groups["work"].update(group or {})
        machine.roles = {"coder": {"groupSettings": {"work": {"targetBranch": target}}}} if target else {"coder": {}}
        done = machine.run("--role", "coder", *args)
        assert done.code == 0 and done.creates, f"the run did not start its container (exit {done.code}):\n{done.out}"
        env = {k: v for k, v in done.env.items()
               if k not in MACHINES and not k.lower().endswith("_proxy") and not k.startswith("LC_")}
        assert env.get("REPO_URL") == URL, env
        assert "git-workspace" in env.get("ENABLED_PLUGINS", "").split(), env
        env["REPO_URL"] = str(origin["path"])
        ws = sb.tmp / "workspace"
        stage = relocated("git-workspace", {"/workspace": ws}, **{"AGENT": "claude", **env},
                          after='echo "AGENT_BRANCH=$AGENT_BRANCH"')
        return done, stage, ws
    return run


def test_GW_40_run_sh_base_cuts_the_runs_branch_from_origins_branch_of_that_name(launched, origin):
    """GW-40: `run.sh --base dev`, the project setting no baseBranch and the role's target branch
    trunk: the run's own branch (a new per-run branch) is cut from origin's dev, not from trunk."""
    done, stage, ws = launched("--base", "dev", target="trunk")
    stage.ok()
    commit, branch = head(ws)
    assert commit == origin["dev"], f"cut from {commit}, not origin's dev ({origin['dev']}):\n{stage.out}"
    assert branch == said(stage, "AGENT_BRANCH") == done.env.get("RUN_BRANCH") and branch.startswith("claude-code/"), branch


def test_GW_40_SET_20_the_base_given_wins_over_the_projects_base_branch(launched, origin):
    """GW-40, SET-20: `run.sh --base dev`, the project's baseBranch trunk and the role's target branch
    main: cut from dev, in place of the project's baseBranch."""
    _, stage, ws = launched("--base", "dev", base="trunk", target="main")
    stage.ok()
    assert head(ws)[0] == origin["dev"], f"not cut from origin's dev:\n{stage.out}"


def test_GW_40_without_a_base_given_the_projects_base_branch_still_holds(launched, origin):
    """GW-40, SET-20: no `--base`, the project's baseBranch trunk, the role's target branch dev: cut
    from trunk, as before (the base given is the only thing that comes first)."""
    _, stage, ws = launched(base="trunk", target="dev")
    stage.ok()
    assert head(ws)[0] == origin["trunk"]


def test_GW_09_with_no_base_branch_and_none_given_the_run_is_cut_from_the_target_branch(launched, origin):
    """GW-09: the project sets no baseBranch and the run is given no base branch (no `--base`): the
    run's branch is cut from the role's target branch, dev."""
    _, stage, ws = launched(target="dev")
    stage.ok()
    assert head(ws)[0] == origin["dev"]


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


# --- SET-76, SET-20, GW-08: a target branch the run is given ---------------------------------------

def test_SET_20_SET_76_GW_08_a_target_given_is_where_the_runs_new_branch_is_cut_from_and_lands(launched, origin):
    """SET-20, SET-76: `run.sh --target dev`, no `--base`, no baseBranch, the role's target branch
    trunk: the run's new branch is cut from dev, the target branch it was given. GW-08, SET-76: the
    briefing says the work lands on dev, and names no trunk."""
    done, stage, ws = launched("--target", "dev", target="trunk")
    assert done.env.get("TARGET_BRANCH") == "dev", done.env
    stage.ok()
    assert head(ws)[0] == origin["dev"], f"not cut from origin's dev:\n{stage.out}"
    assert "lands on dev" in stage.prompt, stage.prompt
    assert "trunk" not in stage.prompt, stage.prompt


def test_SET_20_SET_76_a_base_given_comes_before_a_target_given(launched, origin):
    """SET-20: `--base main --target dev`: cut from main, the base given."""
    done, stage, ws = launched("--base", "main", "--target", "dev")
    assert done.env.get("TARGET_BRANCH") == "dev", done.env
    stage.ok()
    assert head(ws)[0] == origin["main"], f"not cut from origin's main:\n{stage.out}"


def test_SET_20_SET_76_the_projects_base_branch_comes_before_a_target_given(launched, origin):
    """SET-20: no `--base`, the project's baseBranch trunk and `--target dev`: cut from trunk."""
    done, stage, ws = launched("--target", "dev", base="trunk")
    assert done.env.get("TARGET_BRANCH") == "dev", done.env
    stage.ok()
    assert head(ws)[0] == origin["trunk"], f"not cut from origin's trunk:\n{stage.out}"


# --- GW-01, CFG-16, CFG-28: whether git-workspace runs ---------------------------------------------

def enabled_plugins(done) -> list:
    return done.env.get("ENABLED_PLUGINS", "").split()


@pytest.mark.parametrize("gw", [None, {}, {"enabled": False}, {"baseBranch": "trunk"}])
def test_GW_01_CFG_28_a_repo_without_git_workspace_switched_on_runs_with_nothing_cloned(machine, gw):
    """GW-01, CFG-28, CFG-04: the project's `repo` set, git-workspace not switched on (no section, an
    empty one, `enabled` false, or only another of its settings, baseBranch): the run starts, refused
    nothing, REPO_URL handed to the container, and git-workspace not among its plugins, so nothing
    is cloned."""
    machine.project.update({"repo": URL, **({"plugins": {"git-workspace": gw}} if gw is not None else {})})
    machine.roles = {"coder": {}}
    done = machine.run("--role", "coder")
    assert done.code == 0 and done.creates, f"the run did not start its container (exit {done.code}):\n{done.out}"
    assert done.env.get("REPO_URL") == URL, done.env
    assert "git-workspace" not in enabled_plugins(done), done.env.get("ENABLED_PLUGINS")


def test_GW_01_CFG_16_git_workspace_switched_on_clones_the_repo(launched, origin):
    """GW-01, CFG-16: the project's `repo` and `.plugins["git-workspace"].enabled` true: git-workspace
    is among the run's plugins (launched checks it) and its agent stage clones the repo."""
    _, stage, ws = launched()
    stage.ok()
    assert git("remote", "get-url", "origin", cwd=ws).strip() == str(origin["path"])
    assert git("rev-parse", "origin/main", cwd=ws).strip() == origin["main"]


# --- GW-04, GW-06, SET-22: the run's branch and identity from the core -----------------------------

def identity(ws):
    return git("config", "user.name", cwd=ws).strip(), git("config", "user.email", cwd=ws).strip()


def test_GW_04_the_runs_branch_is_the_RUN_BRANCH_the_run_handed(launched, origin):
    """GW-04: the run as a driver starts it, the group's branchPrefix team: the branch git-workspace
    cuts is the RUN_BRANCH the run handed its container, none of its own."""
    done, stage, ws = launched(group={"branchPrefix": "team"})
    stage.ok()
    assert done.env.get("RUN_BRANCH"), done.env
    assert head(ws) == (origin["main"], done.env["RUN_BRANCH"])


def test_GW_04_GW_20_a_branch_run_sh_names_that_origin_lacks_is_cut(launched, origin):
    """GW-04, GW-20: `run.sh --branch feature-x`, which origin does not have: the run hands
    RUN_BRANCH feature-x and git-workspace cuts it from the repo's default branch."""
    done, stage, ws = launched("--branch", "feature-x")
    assert done.env.get("RUN_BRANCH") == "feature-x", done.env
    stage.ok()
    assert head(ws) == (origin["main"], "feature-x")


@pytest.mark.parametrize("names, expected", [
    ({}, ("team", "team@sandbox.local")),
    ({"userName": "Bot"}, ("Bot", "team@sandbox.local")),
    ({"userEmail": "bot@example.com"}, ("team", "bot@example.com")),
    ({"userName": "Bot", "userEmail": "bot@example.com"}, ("Bot", "bot@example.com")),
])
def test_GW_06_SET_22_the_groups_branch_prefix_is_the_identity_where_unset(launched, names, expected):
    """GW-06, SET-22, SET-23: the group's `branchPrefix` team (the sandbox's own setting in
    groups/work.json, BRANCH_PREFIX), its git-workspace userName/userEmail `names`: the run hands
    BRANCH_PREFIX team, and git-workspace commits as `expected`."""
    group = {"branchPrefix": "team", **({"plugins": {"git-workspace": names}} if names else {})}
    done, stage, ws = launched(group=group)
    assert done.env.get("BRANCH_PREFIX") == "team", done.env
    stage.ok()
    assert identity(ws) == expected
