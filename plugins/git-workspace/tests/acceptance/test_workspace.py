"""Acceptance tests of REQUIREMENTS.md's Plugins › git-workspace: the clone or empty repo it puts in
/workspace (GW-02, GW-03), the run's branch it takes from the core's RUN_BRANCH and checks out or
cuts (GW-04, GW-05, GW-07, GW-09, GW-20..GW-22; never the default branch, GW-42), the identity it commits with (GW-06), and its branch
guard (GW-10, GW-11, GW-14, GW-23). Its host stage (plugin.py) on the project's configuration (its
`repo` the sandbox's own, CFG-04; the plugin switched on by its `enabled`, GW-01), then its agent
stage (agent-init.sh) as the boot sources it, with what the core hands every stage (REPO_URL, the
run's branch RUN_BRANCH, SET-80, which the core works out: OWN here unless a test hands another),
/workspace moved into the test's directory, origin a bare repository of the test's own; the branch
guard as git runs it, a push's exit status and message."""
import json
import os
import subprocess

import pytest
from support.harness import REPO, git

RUN_ID, RUN_DATE = "0a1b2c", "20261214"
OWN = f"claude-code/{RUN_DATE}-{RUN_ID}"  # the run's own branch as the core names it (SET-78), handed as RUN_BRANCH
KEPT = f"kept/20261130-{RUN_ID}"  # a run's branch the core hands that git-workspace's own naming would never give
HOOKS = REPO / "plugins/git-workspace/bin/hooks"


@pytest.fixture
def origin(sb):
    """A bare origin whose default branch is main, with dev, trunk and pr beside it, each a commit of
    its own: {branch: its commit, "path": the origin, "seed": a clone to push from}."""
    path = sb.tmp / "origin.git"
    git("init", "-q", "--bare", "-b", "main", path, cwd=sb.tmp)
    seed = sb.tmp / "seed"
    git("clone", "-q", path, seed, cwd=sb.tmp)
    commits = {}
    for branch in ("main", "dev", "trunk", "pr"):
        git("checkout", "-q", "--orphan", branch, cwd=seed)
        git("rm", "-rqf", "--ignore-unmatch", ".", cwd=seed)
        for f in ("docs/a.md", "src/x.py"):
            (seed / f).parent.mkdir(parents=True, exist_ok=True)
            (seed / f).write_text(branch)
        git("add", ".", cwd=seed)
        git("commit", "-q", "-m", branch, cwd=seed)
        git("push", "-q", "origin", f"HEAD:{branch}", cwd=seed)
        commits[branch] = git("rev-parse", "HEAD", cwd=seed).strip()
    commits["path"] = path
    commits["seed"] = seed
    return commits


def pushed_branch(origin, name, base="main"):
    """A branch `name` on origin, a commit on top of `base`: its commit."""
    seed = origin["seed"]
    git("checkout", "-q", "-B", name, origin[base], cwd=seed)
    (seed / "g").write_text(name)
    git("add", "g", cwd=seed)
    git("commit", "-q", "-m", name, cwd=seed)
    git("push", "-q", "origin", f"HEAD:{name}", cwd=seed)
    return git("rev-parse", "HEAD", cwd=seed).strip()


@pytest.fixture
def started(sb, relocated, origin):
    """`started(config, repo=True, target=None, after="", **env)`: git-workspace's host stage on the
    project's `config` (git-workspace switched on, GW-01; its `repo` origin's, CFG-04, unless `repo`
    is False), then its agent stage with what the core hands every stage (REPO_URL, RUN_BRANCH OWN,
    SET-80), what the host stage handed, TARGET_BRANCH `target`, `env`, and the sh snippet `after`
    run in the same shell once it is done: (the stage's Run, its /workspace). Without a repo,
    /workspace is the core's empty repository, made first."""
    def run(config, repo=True, target=None, after="", **env):
        config = json.loads(json.dumps(config))
        config.setdefault("plugins", {}).setdefault("git-workspace", {}).setdefault("enabled", True)
        if repo:
            config.setdefault("repo", str(origin["path"]))
        core = {"RUN_BRANCH": OWN, **({"REPO_URL": str(origin["path"])} if repo else {})}
        if target is not None:
            config["targetBranch"] = target
        sb.config(config)
        host = sb.plugin("git-workspace", **({"TARGET_BRANCH": target} if target else {})).ok()
        ws = sb.tmp / "workspace"
        if not repo and not ws.exists():
            git("init", "-q", ws, cwd=sb.tmp)
        stage = relocated("git-workspace", {"/workspace": ws}, RUN_ID=RUN_ID, RUN_DATE=RUN_DATE,
                          **{"AGENT": "claude", "RESUME": "0", **core, **host.env, **({"TARGET_BRANCH": target} if target else {}), **env},
                          after=after)
        return stage, ws
    return run


def head(ws):
    return git("rev-parse", "HEAD", cwd=ws).strip(), git("rev-parse", "--abbrev-ref", "HEAD", cwd=ws).strip()


def branch_of(ws):
    return subprocess.run(["git", "symbolic-ref", "--short", "HEAD"], cwd=ws, capture_output=True, text=True).stdout.strip()


# --- GW-02, GW-03: what /workspace is --------------------------------------------------------------

def test_GW_02_a_projects_repo_is_cloned_into_workspace(started, origin):
    """GW-02, CFG-16: the project has a repo and git-workspace on: /workspace is a clone of it, origin its URL."""
    stage, ws = started({})
    stage.ok()
    assert git("remote", "get-url", "origin", cwd=ws).strip() == str(origin["path"])
    assert git("rev-parse", "origin/main", cwd=ws).strip() == origin["main"]


def test_GW_03_with_no_repo_the_empty_repo_is_put_on_the_runs_branch(started):
    """GW-03: no repo: the core's empty repo in /workspace, on the run's branch the core hands
    (RUN_BRANCH, SET-80), no remote."""
    stage, ws = started({}, repo=False)
    stage.ok()
    assert branch_of(ws) == OWN
    assert not subprocess.run(["git", "remote"], cwd=ws, capture_output=True, text=True).stdout.strip()


def test_GW_03_GW_04_with_no_repo_a_branch_run_sh_names_is_the_empty_repos_branch(started):
    """GW-03, GW-04 (GW-18 removed): no repo and RUN_BRANCH feature (run.sh --branch's): the run is not
    stopped; the empty repo is put on feature."""
    stage, ws = started({}, repo=False, RUN_BRANCH="feature")
    stage.ok()
    assert branch_of(ws) == "feature"


def test_GW_03_a_resumed_runs_repo_with_commits_stays_on_its_branch(started, sb):
    """GW-03: no repo, and the repo has commits already (a resumed run's): left on the branch it has."""
    ws = sb.tmp / "workspace"
    git("init", "-q", "-b", "earlier", ws, cwd=sb.tmp)
    git("commit", "-q", "--allow-empty", "-m", "earlier work", cwd=ws)
    before = git("rev-parse", "HEAD", cwd=ws).strip()
    stage, ws = started({}, repo=False, RESUME="1")
    stage.ok()
    assert head(ws) == (before, "earlier")


# --- GW-04: the run's branch is the core's RUN_BRANCH ----------------------------------------------

def test_GW_04_a_new_runs_branch_is_RUN_BRANCH_not_a_name_of_its_own(started, origin):
    """GW-04, GW-20: RUN_BRANCH kept/20261130-<RUN_ID> (not what <prefix>/<RUN_DATE>-<RUN_ID> would
    give), the group's BRANCH_PREFIX team: the run's branch is kept/20261130-<RUN_ID>, cut from main;
    no team/… nor claude-code/… branch is made."""
    stage, ws = started({}, BRANCH_PREFIX="team", RUN_BRANCH=KEPT)
    stage.ok()
    assert head(ws) == (origin["main"], KEPT)
    made = git("for-each-ref", "--format=%(refname:short)", "refs/heads", cwd=ws).split()
    assert made == [KEPT], made


def test_GW_04_with_no_repo_the_branch_is_RUN_BRANCH_not_a_name_of_its_own(started):
    """GW-04, GW-03: no repo, RUN_BRANCH kept/20261130-<RUN_ID>, the agent's own prefix claude-code:
    the empty repo is on kept/20261130-<RUN_ID>."""
    stage, ws = started({}, repo=False, RUN_BRANCH=KEPT)
    stage.ok()
    assert branch_of(ws) == KEPT


def test_GW_04_SET_16_a_target_naming_branch_is_expanded_with_RUN_BRANCH(started):
    """GW-04, SET-16: RUN_BRANCH kept/20261130-<RUN_ID>, the role's target integration/{branch}: in
    the container TARGET_BRANCH is integration/kept/20261130-<RUN_ID>."""
    stage, _ = started({}, target="integration/{branch}", RUN_BRANCH=KEPT, after='echo "TARGET_BRANCH=$TARGET_BRANCH"')
    stage.ok()
    assert f"TARGET_BRANCH=integration/{KEPT}" in stage.out.splitlines(), stage.out


# --- GW-05, GW-20: origin has the run's branch, or has not -----------------------------------------

@pytest.mark.parametrize("resume", ["0", "1"])
def test_GW_05_an_existing_branch_is_checked_out_from_origin(started, origin, resume):
    """GW-05: RUN_BRANCH pr (run.sh --branch's), the project has a repo: origin's pr checked out and
    worked on, new run or resumed alike."""
    pushed_branch(origin, OWN)  # a branch of the run's own beside it, which a resume must not take
    stage, ws = started({}, RUN_BRANCH="pr", RESUME=resume)
    stage.ok()
    assert head(ws) == (origin["pr"], "pr")


def test_GW_05_a_new_runs_own_branch_origin_has_is_checked_out(started, origin):
    """GW-05: a new run whose RUN_BRANCH (the sandbox's, kept/20261130-<RUN_ID>) origin has already:
    origin's branch checked out as it is, not cut again."""
    pushed = pushed_branch(origin, KEPT, base="dev")
    stage, ws = started({}, RUN_BRANCH=KEPT)
    stage.ok()
    assert head(ws) == (pushed, KEPT)


def test_GW_20_a_branch_run_sh_names_that_origin_lacks_is_cut_afresh(started, origin):
    """GW-20 (GW-19 removed): RUN_BRANCH feature-x, which origin does not have: the run is not
    stopped; feature-x is cut afresh from the base branch (the repo's default, main)."""
    stage, ws = started({}, RUN_BRANCH="feature-x")
    stage.ok()
    assert head(ws) == (origin["main"], "feature-x")


def test_GW_20_SET_20_a_cut_branch_is_cut_from_the_projects_base_branch(started, origin):
    """GW-20, SET-20: RUN_BRANCH feature-x, which origin lacks, the project's baseBranch trunk, the
    target dev: feature-x cut from origin/trunk."""
    stage, ws = started({"plugins": {"git-workspace": {"baseBranch": "trunk"}}}, target="dev", RUN_BRANCH="feature-x")
    stage.ok()
    assert head(ws) == (origin["trunk"], "feature-x")


def test_GW_20_SET_20_a_cut_branch_is_else_cut_from_the_target_branch(started, origin):
    """GW-20, SET-20: RUN_BRANCH feature-x, which origin lacks, no baseBranch, the target dev: cut
    from origin/dev."""
    stage, ws = started({}, target="dev", RUN_BRANCH="feature-x")
    stage.ok()
    assert head(ws) == (origin["dev"], "feature-x")


# --- GW-06: the commit identity --------------------------------------------------------------------

def identity(ws):
    return git("config", "user.name", cwd=ws).strip(), git("config", "user.email", cwd=ws).strip()


@pytest.mark.parametrize("settings, expected", [
    ({"userName": "Bot", "userEmail": "bot@example.com"}, ("Bot", "bot@example.com")),
    ({"userName": "Bot"}, ("Bot", "team@sandbox.local")),
    ({"userEmail": "bot@example.com"}, ("team", "bot@example.com")),
    ({}, ("team", "team@sandbox.local")),
])
def test_GW_06_the_groups_user_name_and_email_else_its_branch_prefix(started, settings, expected):
    """GW-06, SET-22: the group's userName and userEmail; where one is unset, its branchPrefix (the
    core's BRANCH_PREFIX team, SET-23) and team@sandbox.local in its place."""
    stage, ws = started({"plugins": {"git-workspace": settings}}, BRANCH_PREFIX="team")
    stage.ok()
    assert identity(ws) == expected


@pytest.mark.parametrize("repo", [True, False])
def test_GW_06_else_the_agents_own_name_and_email(started, repo):
    """GW-06, SET-22: no userName, userEmail nor BRANCH_PREFIX: the agent's own name and email (claude's git
    userName; its userEmail, else claude@sandbox.local), with a repo or without."""
    git_of = json.loads((REPO / "agents/claude/agent.json").read_text())["git"]
    stage, ws = started({}, repo=repo)
    stage.ok()
    assert identity(ws) == (git_of["userName"], git_of.get("userEmail") or "claude@sandbox.local")


# --- GW-07, GW-20: a resumed run -------------------------------------------------------------------

def gh_with_pull_request(sb, branch):
    """`gh pr view <branch>` answers an open pull request #7 for `branch`, none for any other."""
    sb.stub("gh", f'[ "$1 $2 $3" = "pr view {branch}" ] && echo "#7 https://example.com/pull/7" && exit 0\nexit 1\n')


def briefing(stage, ws):
    """What the agent is briefed, /workspace as the container has it (the test's own path, which
    may hold any word, put back)."""
    return stage.prompt.replace(str(ws), "/workspace")


def test_GW_07_a_resumed_run_checks_out_RUN_BRANCH_and_is_briefed_it_resumes(started, origin, sb):
    """GW-07: resumed, origin has the run's branch RUN_BRANCH claude-code/20261201-<RUN_ID> (the name
    the core kept, of the day the run was created): checked out as it was, and the agent briefed
    that it resumes the run on it, naming its open pull request."""
    earlier = f"claude-code/20261201-{RUN_ID}"
    pushed = pushed_branch(origin, earlier)
    gh_with_pull_request(sb, earlier)
    stage, ws = started({"plugins": {"git-workspace": {"baseBranch": "trunk"}}}, RESUME="1", RUN_BRANCH=earlier)
    stage.ok()
    assert head(ws) == (pushed, earlier)
    assert "resum" in briefing(stage, ws) and earlier in stage.prompt, stage.prompt
    assert "#7" in stage.prompt, stage.prompt


def test_GW_04_GW_07_a_resumed_run_takes_RUN_BRANCH_not_another_branch_of_its_run_id(started, origin, sb):
    """GW-04, GW-07: resumed, RUN_BRANCH kept/20261130-<RUN_ID>; origin has it, and another branch
    ending in the run's RUN_ID too (aaa/20261129-<RUN_ID>): RUN_BRANCH is checked out, the agent
    briefed it resumes on it."""
    pushed_branch(origin, f"aaa/20261129-{RUN_ID}")
    pushed = pushed_branch(origin, KEPT)
    stage, ws = started({}, RESUME="1", RUN_BRANCH=KEPT)
    stage.ok()
    assert head(ws) == (pushed, KEPT)
    assert "resum" in briefing(stage, ws) and KEPT in stage.prompt, stage.prompt


def test_GW_07_without_a_pull_request_none_is_named(started, origin, sb):
    """GW-07: the resumed branch has no open pull request: none named."""
    pushed_branch(origin, OWN)
    gh_with_pull_request(sb, "another-branch")
    stage, ws = started({}, RESUME="1")
    stage.ok()
    assert "resum" in briefing(stage, ws) and OWN in stage.prompt and "#7" not in stage.prompt, stage.prompt


def test_GW_20_a_resumed_run_that_never_pushed_cuts_its_branch_afresh(started, origin):
    """GW-20: resumed, origin has no branch of RUN_BRANCH's name (it never pushed): RUN_BRANCH cut
    afresh from the base branch, as for a new run."""
    pushed_branch(origin, "claude-code/20261201-ffffff")  # another run's
    stage, ws = started({"plugins": {"git-workspace": {"baseBranch": "trunk"}}}, RESUME="1")
    stage.ok()
    assert head(ws) == (origin["trunk"], OWN)


# --- GW-09, GW-21, GW-22: where the run's own branch is cut from -----------------------------------

def test_GW_09_cut_from_origins_branch_of_the_target_branch(started, origin):
    """GW-09, SET-20: no baseBranch, the run's target branch dev (no {branch} in it): cut from origin/dev."""
    stage, ws = started({}, target="dev")
    stage.ok()
    assert head(ws) == (origin["dev"], OWN)


def test_GW_21_the_projects_base_branch_wins_over_the_target(started, origin):
    """GW-21, SET-20: baseBranch trunk, no base branch given (GW-40), the target dev: cut from origin/trunk."""
    stage, ws = started({"plugins": {"git-workspace": {"baseBranch": "trunk"}}}, target="dev")
    stage.ok()
    assert head(ws) == (origin["trunk"], OWN)


@pytest.mark.parametrize("config, target", [
    ({"plugins": {"git-workspace": {"baseBranch": "missing-base"}}}, None),
    ({}, "missing-base"),
])
def test_GW_22_a_branch_to_cut_from_that_origin_lacks_stops_the_run(started, config, target):
    """GW-22: the base branch (the project's, or the target branch) is not on origin: the run stops,
    naming it."""
    stage, _ = started(config, target=target)
    assert stage.code != 0, stage.out
    assert "missing-base" in stage.err, stage.err


# --- GW-10, GW-11: the branch guard as the agent stage installs it ---------------------------------

PUSHES = """
cd "{ws}"
echo work > new-file && git add new-file && git commit -qm work
{pushes}
"""


def push_lines(*refs):
    return "\n".join(f'if git push -f origin {r} 2>"{{err}}{i}"; then echo "push{i}=0"; else echo "push{i}=1"; fi'
                     for i, r in enumerate(refs))


def results(stage, sb, n):
    lines = dict(line.split("=", 1) for line in stage.out.splitlines() if line.startswith("push"))
    return [(lines.get(f"push{i}"), (sb.tmp / f"err{i}").read_text() if (sb.tmp / f"err{i}").exists() else "") for i in range(n)]


def guarded(started, sb, refs, config=None, **env):
    ws = sb.tmp / "workspace"
    after = PUSHES.format(ws=ws, pushes=push_lines(*refs).replace("{err}", str(sb.tmp / "err")))
    stage, _ = started(config or {}, after=after, **env)
    stage.ok()
    return results(stage, sb, len(refs))


def test_GW_10_the_guard_rejects_any_ref_but_the_runs_branch_naming_it(started, sb):
    """GW-10: branchGuard on by default: pushing the run's branch passes; main, or the run's commits
    to another branch's name, are rejected, the message naming the run's branch."""
    done = guarded(started, sb, [f"HEAD:{OWN}", "HEAD:main", "HEAD:other"])
    assert done[0][0] == "0", done[0][1]
    for code, err in done[1:]:
        assert code == "1" and OWN in err, err


def test_GW_10_branch_guard_off_installs_no_hook(started, sb):
    """GW-10: branchGuard false: a push to main is not rejected."""
    done = guarded(started, sb, ["HEAD:main"], {"plugins": {"git-workspace": {"branchGuard": False}}})
    assert done[0][0] == "0", done[0][1]


def test_GW_11_the_runs_branch_the_sandbox_named_is_the_one_to_push(started, sb):
    """GW-11: RUN_BRANCH kept/20261130-<RUN_ID> (the sandbox's, SET-80, not run.sh --branch's): the
    guard lets the agent push it, and rejects <prefix>/<RUN_DATE>-<RUN_ID> and main, naming it."""
    done = guarded(started, sb, [f"HEAD:{KEPT}", f"HEAD:{OWN}", "HEAD:main"], RUN_BRANCH=KEPT)
    assert done[0][0] == "0", done[0][1]
    for code, err in done[1:]:
        assert code == "1" and KEPT in err, err


def test_GW_11_the_branch_named_by_run_sh_is_the_runs_branch_to_push(started, sb):
    """GW-11: --branch pr: the guard lets the agent push pr, and rejects its own <prefix>/<date>-<id>
    name and main, naming pr."""
    done = guarded(started, sb, ["HEAD:pr", f"HEAD:{OWN}", "HEAD:main"], RUN_BRANCH="pr")
    assert done[0][0] == "0", done[0][1]
    for code, err in done[1:]:
        assert code == "1" and "pr" in err, err


def test_GW_11_its_push_paths_still_apply(started, sb):
    """GW-11: --branch pr, push paths docs/**: a push changing new-file (outside them) is rejected."""
    done = guarded(started, sb, ["HEAD:pr"], RUN_BRANCH="pr", PUSH_PATHS=json.dumps(["docs/**"]))
    assert done[0][0] == "1" and "new-file" in done[0][1], done[0][1]


def test_GW_11_its_denied_push_paths_still_apply(started, sb):
    """GW-11: --branch pr, denied push paths new-*: a push changing new-file is rejected."""
    done = guarded(started, sb, ["HEAD:pr"], RUN_BRANCH="pr", PUSH_DENIED_PATHS=json.dumps(["new-*"]))
    assert done[0][0] == "1" and "new-file" in done[0][1], done[0][1]


# --- GW-14, GW-23: the branch guard's hooks, as git runs them --------------------------------------

BRANCH = "claude-code/20260102-abc123"
BASE = {"PATH": os.environ["PATH"], "HOME": "/nonexistent", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
GUARDED = {**BASE, "AGENT_BRANCH": BRANCH,  # what agent-init.sh exports when the branch guard is on
           "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.hooksPath", "GIT_CONFIG_VALUE_0": str(HOOKS)}


def g(*args, cwd, env=GUARDED, check=True):
    return subprocess.run(["git", *map(str, args)], cwd=cwd, env=env, check=check, capture_output=True, text=True)


def work_clone(tmp_path, base="main"):
    """A clone whose origin's main and dev hold docs/a.md, src/x.py and README (dev a commit past
    main, changing src/x.py); the run's branch not created yet."""
    origin, work = tmp_path / "origin.git", tmp_path / "work"
    g("init", "-q", "--bare", "-b", "main", origin, cwd=tmp_path, env=BASE)
    g("clone", "-q", origin, work, cwd=tmp_path, env=BASE)
    for f in ("docs/a.md", "src/x.py", "README"):
        (work / f).parent.mkdir(parents=True, exist_ok=True)
        (work / f).write_text(f)
    g("add", ".", cwd=work, env=BASE)
    g("commit", "-q", "-m", "base", cwd=work, env=BASE)
    g("push", "-q", "origin", "HEAD:main", cwd=work, env=BASE)
    (work / "src/x.py").write_text("dev's")
    g("commit", "-qam", "dev", cwd=work, env=BASE)
    g("push", "-q", "origin", "HEAD:dev", cwd=work, env=BASE)
    g("fetch", "-q", "origin", cwd=work, env=BASE)
    g("remote", "set-head", "origin", "main", cwd=work, env=BASE)
    return work


def test_GW_14_a_new_branch_is_taken_against_its_merge_base_with_the_branch_it_was_cut_from(tmp_path):
    """GW-14: a new branch cut from dev (BASE_BRANCH dev), which changes only docs: dev's own change
    to src/x.py (since main) is not the push's, so push paths docs/** let it through."""
    work = work_clone(tmp_path)
    g("switch", "-q", "-c", BRANCH, "origin/dev", cwd=work, env=BASE)
    (work / "docs/b.md").write_text("x")
    g("add", ".", cwd=work, env=BASE)
    g("commit", "-qm", "docs", cwd=work, env=BASE)
    env = {**GUARDED, "PUSH_PATHS": json.dumps(["docs/**"]), "BASE_BRANCH": "dev"}
    done = g("push", "origin", BRANCH, cwd=work, env=env, check=False)
    assert done.returncode == 0, done.stderr


def test_GW_14_else_against_origins_default_branch(tmp_path):
    """GW-14: no branch it was cut from (BASE_BRANCH unset): against its merge base with origin's
    default branch, main: a branch off main changing docs only passes docs/**."""
    work = work_clone(tmp_path)
    g("switch", "-q", "-c", BRANCH, "origin/main", cwd=work, env=BASE)
    (work / "docs/b.md").write_text("x")
    g("add", ".", cwd=work, env=BASE)
    g("commit", "-qm", "docs", cwd=work, env=BASE)
    done = g("push", "origin", BRANCH, cwd=work, env={**GUARDED, "PUSH_PATHS": json.dumps(["docs/**"])}, check=False)
    assert done.returncode == 0, done.stderr


def test_GW_14_with_neither_every_path_of_the_commit_counts(tmp_path):
    """GW-14: a new branch sharing no history with its base nor origin's default branch (an orphan):
    every path of the pushed commit counts as changed, so README is named outside docs/**."""
    work = work_clone(tmp_path)
    g("switch", "-q", "--orphan", BRANCH, cwd=work, env=BASE)
    (work / "docs").mkdir(exist_ok=True)
    (work / "README").write_text("README")  # what main has too: unchanged were it compared
    (work / "docs/b.md").write_text("x")
    g("add", "README", "docs/b.md", cwd=work, env=BASE)
    g("commit", "-qm", "orphan", cwd=work, env=BASE)
    env = {**GUARDED, "PUSH_PATHS": json.dumps(["docs/**"]), "BASE_BRANCH": "main"}
    done = g("push", "origin", BRANCH, cwd=work, env=env, check=False)
    assert done.returncode and "README" in done.stderr, done.stderr


# GW-14: a branch the remote has, after a rebase onto or merge of its base branch

DENIED = {"PUSH_PATHS": json.dumps(["docs/**"]), "PUSH_DENIED_PATHS": json.dumps(["secret/**"]), "BASE_BRANCH": "main"}


def pushed_then_main_moves(tmp_path):
    """The run's branch off main, changing docs only, pushed; then main gains a change to src/x.py
    (outside docs/**) and to secret/k (denied), which the branch does not have yet."""
    work = work_clone(tmp_path)
    g("switch", "-q", "-c", BRANCH, "origin/main", cwd=work, env=BASE)
    (work / "docs/b.md").write_text("x")
    g("add", ".", cwd=work, env=BASE)
    g("commit", "-qm", "docs", cwd=work, env=BASE)
    g("push", "-q", "origin", BRANCH, cwd=work, env=BASE)
    g("switch", "-q", "--detach", "origin/main", cwd=work, env=BASE)
    (work / "secret").mkdir()
    (work / "secret/k").write_text("k")
    (work / "src/x.py").write_text("main's")
    g("add", ".", cwd=work, env=BASE)
    g("commit", "-qm", "main moves", cwd=work, env=BASE)
    g("push", "-q", "origin", "HEAD:main", cwd=work, env=BASE)
    g("fetch", "-q", "origin", cwd=work, env=BASE)
    g("switch", "-q", BRANCH, cwd=work, env=BASE)
    return work


def own_secret_change(work):
    (work / "secret").mkdir(exist_ok=True)
    (work / "secret/own").write_text("mine")
    g("add", ".", cwd=work, env=BASE)
    g("commit", "-qm", "own secret", cwd=work, env=BASE)


@pytest.mark.parametrize("bring_in", ["rebase", "merge"])
def test_GW_14_changes_a_rebase_or_merge_of_the_base_branch_brings_in_do_not_count(tmp_path, bring_in):
    """GW-14: after a rebase onto (or merge of) main, which brings in main's changes to secret/k
    (denied, GW-16) and src/x.py (outside docs/**, GW-12), the push of the branch is allowed: those
    paths changed against what the remote branch has, but not against the merge base with main."""
    work = pushed_then_main_moves(tmp_path)
    if bring_in == "rebase":
        g("rebase", "-q", "origin/main", cwd=work, env=BASE)
    else:
        g("merge", "-q", "--no-edit", "origin/main", cwd=work, env=BASE)
    (work / "docs/c.md").write_text("more")
    g("add", ".", cwd=work, env=BASE)
    g("commit", "-qm", "more docs", cwd=work, env=BASE)
    done = g("push", "--force", "origin", BRANCH, cwd=work, env={**GUARDED, **DENIED}, check=False)
    assert done.returncode == 0, done.stderr


@pytest.mark.parametrize("bring_in", ["none", "rebase", "merge"])
def test_GW_14_the_branchs_own_change_to_a_denied_path_is_still_refused(tmp_path, bring_in):
    """GW-14, GW-16: the branch's own new change to secret/own is refused, with or without a rebase
    onto (or merge of) main; main's secret/k and src/x.py are not named."""
    work = pushed_then_main_moves(tmp_path)
    if bring_in == "rebase":
        g("rebase", "-q", "origin/main", cwd=work, env=BASE)
    elif bring_in == "merge":
        g("merge", "-q", "--no-edit", "origin/main", cwd=work, env=BASE)
    own_secret_change(work)
    done = g("push", "--force", "origin", BRANCH, cwd=work, env={**GUARDED, **DENIED}, check=False)
    assert done.returncode and "secret/own" in done.stderr, done.stderr
    assert "secret/k" not in done.stderr and "src/x.py" not in done.stderr, done.stderr


# GW-14: the branch it was cut from (an integration branch) lags behind origin's default branch

LAGGING = {**DENIED, "BASE_BRANCH": "integration"}


def lagging_integration(tmp_path):
    """As pushed_then_main_moves, and origin's integration branch at main's older commit, the one
    the run's branch was cut from: it lacks main's later change to secret/k and src/x.py."""
    work = pushed_then_main_moves(tmp_path)
    old = g("merge-base", BRANCH, "origin/main", cwd=work, env=BASE).stdout.strip()
    g("push", "-q", "origin", f"{old}:refs/heads/integration", cwd=work, env=BASE)
    g("fetch", "-q", "origin", cwd=work, env=BASE)
    return work


def test_GW_14_a_rebase_onto_main_ahead_of_a_lagging_base_branch_does_not_count(tmp_path):
    """GW-14: BASE_BRANCH integration lags behind main; the branch, rebased onto the newer main,
    brings in main's secret/k (denied) and src/x.py: they changed against the remote branch and
    against the merge base with integration, but not against the merge base with main, so the
    push is allowed."""
    work = lagging_integration(tmp_path)
    g("rebase", "-q", "origin/main", cwd=work, env=BASE)
    (work / "docs/c.md").write_text("more")
    g("add", ".", cwd=work, env=BASE)
    g("commit", "-qm", "more docs", cwd=work, env=BASE)
    done = g("push", "--force", "origin", BRANCH, cwd=work, env={**GUARDED, **LAGGING}, check=False)
    assert done.returncode == 0, done.stderr


def test_GW_14_with_a_lagging_base_branch_the_branchs_own_denied_change_is_refused(tmp_path):
    """GW-14, GW-16, GW-17: same lagging integration branch and rebase onto main; the branch's own
    change to secret/own is still refused and named, main's secret/k and src/x.py are not."""
    work = lagging_integration(tmp_path)
    g("rebase", "-q", "origin/main", cwd=work, env=BASE)
    own_secret_change(work)
    done = g("push", "--force", "origin", BRANCH, cwd=work, env={**GUARDED, **LAGGING}, check=False)
    assert done.returncode and "secret/own" in done.stderr, done.stderr
    assert "secret/k" not in done.stderr and "src/x.py" not in done.stderr, done.stderr


def new_branch_on_newer_main(tmp_path):
    """A lagging integration branch (main's older commit) and a new run's branch (not on the
    remote) cut from the newer main, which changed secret/k and src/x.py since integration."""
    work = lagging_integration(tmp_path)
    g("push", "-q", "origin", "--delete", BRANCH, cwd=work, env=BASE)
    g("switch", "-q", "--detach", "origin/main", cwd=work, env=BASE)
    g("branch", "-q", "-D", BRANCH, cwd=work, env=BASE)
    g("switch", "-q", "-c", BRANCH, "origin/main", cwd=work, env=BASE)
    (work / "docs/b.md").write_text("new")
    g("add", ".", cwd=work, env=BASE)
    g("commit", "-qm", "docs", cwd=work, env=BASE)
    return work


def test_GW_14_a_new_branch_on_main_ahead_of_a_lagging_base_branch_is_allowed(tmp_path):
    """GW-14: a new branch, cut from main ahead of the lagging BASE_BRANCH integration, changing
    docs only: main's secret/k and src/x.py changed against the merge base with integration but
    not against the one with main, so the push is allowed."""
    work = new_branch_on_newer_main(tmp_path)
    done = g("push", "origin", BRANCH, cwd=work, env={**GUARDED, **LAGGING}, check=False)
    assert done.returncode == 0, done.stderr


def test_GW_14_a_new_branchs_own_denied_change_with_a_lagging_base_branch_is_refused(tmp_path):
    """GW-14, GW-16, GW-17: the same new branch with its own change to secret/own is refused,
    naming it and not main's secret/k nor src/x.py."""
    work = new_branch_on_newer_main(tmp_path)
    own_secret_change(work)
    done = g("push", "origin", BRANCH, cwd=work, env={**GUARDED, **LAGGING}, check=False)
    assert done.returncode and "secret/own" in done.stderr, done.stderr
    assert "secret/k" not in done.stderr and "src/x.py" not in done.stderr, done.stderr


def own_hook(directory, name, body):
    directory.mkdir(parents=True, exist_ok=True)
    (directory / name).write_text("#!/bin/sh\n" + body)
    (directory / name).chmod(0o755)


@pytest.mark.parametrize("hooks_path", [None, ".husky"])
def test_GW_23_the_repos_own_pre_push_runs_once_the_guard_passes(tmp_path, hooks_path):
    """GW-23: the repo's own pre-push (its core.hooksPath's, else .git/hooks'): run, with the same
    refs, once the guard's checks pass; not run for a push the guard rejects."""
    work = work_clone(tmp_path)
    g("switch", "-q", "-c", BRANCH, "origin/main", cwd=work, env=BASE)
    g("commit", "-q", "--allow-empty", "-m", "work", cwd=work)
    own = work / hooks_path if hooks_path else work / ".git/hooks"
    if hooks_path:
        g("config", "core.hooksPath", hooks_path, cwd=work, env=BASE)
    ran = tmp_path / "ran"
    own_hook(own, "pre-push", f'cat >> "{ran}"\n')
    assert g("push", "origin", "HEAD:main", cwd=work, check=False).returncode
    assert not ran.exists()
    done = g("push", "origin", BRANCH, cwd=work, check=False)
    assert done.returncode == 0, done.stderr
    assert f"refs/heads/{BRANCH} " in ran.read_text()


def test_GW_23_the_repos_own_hook_can_still_reject_the_push(tmp_path):
    """GW-23: the repo's own pre-push fails: so does the push."""
    work = work_clone(tmp_path)
    g("switch", "-q", "-c", BRANCH, "origin/main", cwd=work, env=BASE)
    g("commit", "-q", "--allow-empty", "-m", "work", cwd=work)
    own_hook(work / ".git/hooks", "pre-push", "exit 1\n")
    assert g("push", "origin", BRANCH, cwd=work, check=False).returncode


@pytest.mark.parametrize("hooks_path", [None, ".husky"])
def test_GW_23_the_repos_other_hooks_of_the_same_name_run(tmp_path, hooks_path):
    """GW-23: a hook other than pre-push (pre-commit, commit-msg): the repo's own of that name runs."""
    work = work_clone(tmp_path)
    own = work / hooks_path if hooks_path else work / ".git/hooks"
    if hooks_path:
        g("config", "core.hooksPath", hooks_path, cwd=work, env=BASE)
    own_hook(own, "pre-commit", f'touch "{tmp_path}/pre-commit-ran"\n')
    own_hook(own, "commit-msg", f'touch "{tmp_path}/commit-msg-ran"\n')
    g("commit", "-q", "--allow-empty", "-m", "x", cwd=work)
    assert (tmp_path / "pre-commit-ran").exists() and (tmp_path / "commit-msg-ran").exists()


# --- GW-42 (GW-05, GW-07): no session works on the repo's default branch ------------------------------

def default_branch_is(origin, branch):
    """origin's default branch (its HEAD) made `branch`."""
    git("symbolic-ref", "HEAD", f"refs/heads/{branch}", cwd=origin["path"])


def refused_on_default(stage, branch):
    """The stage stopped the run with an error naming `branch` and saying no session works on the
    repo's default branch."""
    assert stage.code != 0, f"the run went on on origin's default branch {branch}:\n{stage.out}\n{stage.err}"
    said = stage.err.lower()
    assert branch in stage.err and "default branch" in said, stage.err


@pytest.mark.parametrize("role", ["a project's run", "an orchestrator's run"])
@pytest.mark.parametrize("resume", ["0", "1"], ids=["new", "resumed"])
def test_GW_42_GW_05_GW_07_the_runs_branch_being_origins_default_branch_stops_the_run(started, origin, sb, role, resume):
    """GW-42 (GW-05, GW-07: origin's default branch is not checked out): RUN_BRANCH main (`run.sh
    --branch main`), origin's default branch main: the run, new or resumed, of whatever role (an
    orchestrator's, ORCHESTRATES=1, too), stops with an error naming main and saying no session works
    on the repo's default branch, before the agent starts."""
    gh_with_pull_request(sb, "main")
    env = {"ORCHESTRATES": "1"} if role == "an orchestrator's run" else {}
    stage, _ = started({}, RUN_BRANCH="main", RESUME=resume, **env)
    refused_on_default(stage, "main")


def test_GW_42_the_default_branch_is_origins_whatever_its_name(started, origin):
    """GW-42: origin's default branch dev: RUN_BRANCH dev stops the run naming dev."""
    default_branch_is(origin, "dev")
    stage, _ = started({}, RUN_BRANCH="dev")
    refused_on_default(stage, "dev")


def test_GW_42_GW_05_a_branch_that_is_not_origins_default_is_still_checked_out(started, origin):
    """GW-42, GW-05 (control): origin's default branch dev: RUN_BRANCH main, now no default branch, is
    checked out from origin and worked on."""
    default_branch_is(origin, "dev")
    stage, ws = started({}, RUN_BRANCH="main")
    stage.ok()
    assert head(ws) == (origin["main"], "main")
