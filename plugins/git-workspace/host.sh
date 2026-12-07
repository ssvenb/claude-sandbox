# shellcheck shell=bash
# Host stage: the repo coordinates the agent stage needs. Which repo is the core's: REPO_URL, the
# project's git URL, or for a run without a project the origin of the checkout it was started in
# (HOST_CWD; the driver interface works it out, for every stage).
# What this adds is checked here, where it is cheap, and the base branch.

# A project whose repo is a git URL has no checkout here (HOST_CWD is empty): BASE_BRANCH, unless
# set, is the clone's own default branch, read in the container. A project with no repo at all has
# no REPO_URL either: the core starts an empty repo in the container, which the agent stage puts on the run's branch.
#
# TARGET_BRANCH, the core's (the sandbox's targetBranch, a role's per project group), is where the
# work lands: a run's branch is cut from it unless the project names its own BASE_BRANCH. What a
# pull request is, and aiming one at it, is a forge's (token-auth's gh): git knows branches.
# A target naming {branch} (integration/{branch}) is the run's own, made later (once its tests pass,
# say): no run is cut from it, nor does origin have it yet. The agent stage expands it.
case "${TARGET_BRANCH:-}" in
  *'{branch}'*) cut_from_target= ;;
  *) cut_from_target=${TARGET_BRANCH:-} ;;
esac
[ -n "${BASE_BRANCH:-}" ] || BASE_BRANCH=$cut_from_target
if [ -z "$HOST_CWD" ]; then
  if [ -n "${REPO_URL:-}" ]; then
    pass_value REPO_URL "$REPO_URL"
    [ -z "${BASE_BRANCH:-}" ] || pass_value BASE_BRANCH "$BASE_BRANCH"
  fi
else
  git -C "$HOST_CWD" rev-parse --git-dir >/dev/null 2>&1 ||
    die "git-workspace: $HOST_CWD is not a git repository (start run.sh in one, or name a project)"

  [ -n "${REPO_URL:-}" ] || die "git-workspace: $HOST_CWD has no 'origin' remote to clone from (or an empty one)"

  pass_value REPO_URL "$REPO_URL"

  # Not every repo calls its default branch "main": ask origin/HEAD, then the remote, then guess.
  # Getting it wrong otherwise surfaces in the container as "'origin/main' is not a commit", long
  # after the cheap check was possible.
  if [ -z "${BASE_BRANCH:-}" ]; then
    BASE_BRANCH=$(git -C "$HOST_CWD" symbolic-ref --short refs/remotes/origin/HEAD 2>/dev/null) &&
      BASE_BRANCH=${BASE_BRANCH#origin/}
    [ -n "$BASE_BRANCH" ] ||
      BASE_BRANCH=$(git -C "$HOST_CWD" remote show origin 2>/dev/null |
        sed -n 's/.*HEAD branch: //p')
    [ -n "$BASE_BRANCH" ] || BASE_BRANCH=main
  fi

  git -C "$HOST_CWD" rev-parse --verify --quiet "refs/remotes/origin/$BASE_BRANCH" >/dev/null ||
    die "git-workspace: origin has no branch '$BASE_BRANCH' to cut from (set its base branch in the project's settings, or run 'git fetch origin')"

  pass_value BASE_BRANCH "$BASE_BRANCH"

  if [ -n "$cut_from_target" ]; then
    git -C "$HOST_CWD" rev-parse --verify --quiet "refs/remotes/origin/$TARGET_BRANCH" >/dev/null ||
      die "git-workspace: origin has no branch '$TARGET_BRANCH' for the work to land on (set the role's target branch for this project group, or run 'git fetch origin')"
  fi
fi

# The branch name's leading segment, and the commit identity, are who works on the repo: its project group's.
# Without one the agent stage falls back to the agent manifest's branchPrefix, then the agent's
# directory name.
BRANCH_PREFIX=$(plugin_config '.branchPrefix' "")
if [ -n "$BRANCH_PREFIX" ]; then
  pass_value BRANCH_PREFIX "$BRANCH_PREFIX"
fi

# The commit identity, when the project's group names one; else the agent stage derives it.
GIT_USER_NAME=$(plugin_config '.userName' "")
[ -z "$GIT_USER_NAME" ] || pass_value GIT_USER_NAME "$GIT_USER_NAME"
GIT_USER_EMAIL=$(plugin_config '.userEmail' "")
[ -z "$GIT_USER_EMAIL" ] || pass_value GIT_USER_EMAIL "$GIT_USER_EMAIL"

case "$(plugin_config '.branchGuard' true)" in
  false|0|no|off) ;;
  *) pass_value BRANCH_GUARD 1 ;;
esac
