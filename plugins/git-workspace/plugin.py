"""The git-workspace plugin's host side: the repo coordinates its agent stage (agent-init.sh) needs,
and a run's pull requests and changes on the page.

    on_start      REPO_URL, BASE_BRANCH, BRANCH_PREFIX, the commit identity and BRANCH_GUARD for the
                  container; nothing is cloned here
    tie           a pull request on one of its per-run branches, <prefix>/<yyyymmdd>-<RUN_ID>, is that
                  run's: the page shows it, with its CI, on that run's session row (and offers to close
                  it when that session is deleted). Applied to the items of the plugins of a lower
                  priority (the one that listed the pull requests), whatever item carries such a `branch`
    changes       the files a run changed on its branch, which web/ lists beside its chat: what
                  host/changes.py says, run by the web server in the run's checkout (its mirror: MIR-07)
    diff          one of them's diff, the page's path in place of {arg} (refused unless changed)

Both commands compare with the branch the run left, a fact of the run's, not of the view's
configuration (which has no role, so no targetBranch): on_start hands each run its base as
BASE_BRANCH (its project's base branch, else the target its role cut it from), which changes.py
reads in the run's container.
"""
import json

TIE = 'if (.branch // "") | test("^.+/[0-9]{8}-[0-9a-f]{6}$") then .branch[-6:] else null end'
OFF = ("false", "0", "no", "off")  # a branch guard switched off


def register(api):
    api.on_start(start)
    api.tie(TIE)
    api.command("changes", ["host/changes.py"])
    api.command("diff", ["host/changes.py", "--diff", "", "{arg}"])


def text(value) -> str:
    """A setting as plugin_config gives it: a string as it is, anything else as compact JSON."""
    return value if isinstance(value, str) else json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def start(run):
    """Which repo is the core's: REPO_URL, the project's git URL. BASE_BRANCH, unless set, is the
    clone's own default branch, read in the container. A project with no repo at all has no
    REPO_URL either: the core starts an empty repo in the container, which the agent stage puts on
    the run's branch.

    TARGET_BRANCH, the core's (a role's targetBranch per project group), is where the work lands: a
    run's branch is cut from it unless the project names its own BASE_BRANCH. A target naming
    {branch} (integration/{branch}) is the run's own, made later: no run is cut from it, nor does
    origin have it yet. The agent stage expands it."""
    target = run.env.get("TARGET_BRANCH") or ""
    base = run.env.get("BASE_BRANCH") or ("" if "{branch}" in target else target)
    repo = run.env.get("REPO_URL") or ""
    if repo:
        run.pass_value("REPO_URL", repo)
        if base:
            run.pass_value("BASE_BRANCH", base)
    # The branch name's leading segment, and the commit identity, are who works on the repo: its
    # project group's. Without one the agent stage falls back to the agent manifest's branchPrefix,
    # then the agent's directory name, and derives the identity.
    for key, name in ((".branchPrefix", "BRANCH_PREFIX"), (".userName", "GIT_USER_NAME"), (".userEmail", "GIT_USER_EMAIL")):
        value = text(run.config(key, ""))
        if value:
            run.pass_value(name, value)
    if text(run.config(".branchGuard", True)) not in OFF:
        run.pass_value("BRANCH_GUARD", "1")
