# shellcheck shell=sh
# Agent stage: provision /workspace and the per-run branch: a clone of REPO_URL (whatever
# credentials the run has authenticate it: the github plugin's git credentials from the run's github-app token, none for a public repo: CFG-16),
# or, for a project with no repo, the empty repository the core started there: put on the branch.

# Prefix and commit identity come from the running agent (what it says of itself through the agent
# service), so a copilot run is not signed as Claude Code. An explicit BRANCH_PREFIX names the
# identity of this run instead: work from a `feature-x` prefix should not show up authored as
# "Claude Code".
agent_name=$(agent_identity name)
if [ -n "${BRANCH_PREFIX:-}" ]; then
  agent_git_name="$BRANCH_PREFIX"
  agent_git_email="$BRANCH_PREFIX@sandbox.local"
else
  BRANCH_PREFIX=$(agent_identity branchPrefix)
  BRANCH_PREFIX="${BRANCH_PREFIX:-$agent_name}"
  agent_git_name=$(agent_identity gitName)
  agent_git_email=$(agent_identity gitEmail)
fi
# The project group's own userName/userEmail settings win over both.
agent_git_name="${GIT_USER_NAME:-$agent_git_name}"
agent_git_email="${GIT_USER_EMAIL:-$agent_git_email}"

# Each run gets its own branch so parallel agents don't collide: the date makes a branch listing
# readable, the RUN_ID keeps it unique.
AGENT_BRANCH_PREFIX="$BRANCH_PREFIX"
AGENT_BRANCH="$AGENT_BRANCH_PREFIX/$RUN_DATE-$RUN_ID"
export RUN_ID AGENT_BRANCH AGENT_BRANCH_PREFIX

if [ -z "${REPO_URL:-}" ] && [ -n "${RUN_BRANCH:-}" ]; then
  echo "❌ git-workspace: the run was started on the branch '$RUN_BRANCH', but its project has no repo to have it" >&2
  exit 1
elif [ -z "${REPO_URL:-}" ]; then
  cd /workspace
  # The core's empty repo: on the run's branch, unless it has commits already (a resumed run's).
  git rev-parse -q --verify HEAD >/dev/null || git symbolic-ref HEAD "refs/heads/$AGENT_BRANCH"
  git config user.name "${agent_git_name:-$agent_name}"
  git config user.email "${agent_git_email:-$agent_name@sandbox.local}"
  echo "✅ Put the empty repository in /workspace on branch $AGENT_BRANCH"
  printf 'You are working in a new git repository at /workspace, with no remote, on the branch %s, created for this sandbox run (RUN_ID=%s).' \
    "$AGENT_BRANCH" "$RUN_ID" | agent_brief
else
  # A fresh, isolated clone — no bind-mount to the host checkout.
  git clone "$REPO_URL" /workspace
  cd /workspace
  # Unset only for a URL repo with no BASE_BRANCH: the clone's origin/HEAD is the default branch.
  if [ -z "${BASE_BRANCH:-}" ]; then
    BASE_BRANCH=$(git symbolic-ref --short refs/remotes/origin/HEAD 2>/dev/null) || BASE_BRANCH=origin/main
    BASE_BRANCH=${BASE_BRANCH#origin/}
  fi
  export BASE_BRANCH  # what the branch guard takes a new branch's changes against (bin/push-paths)
  git config user.name "${agent_git_name:-$agent_name}"
  git config user.email "${agent_git_email:-$agent_name@sandbox.local}"

  # The branch's date segment is the day the run was created, not today, so look it up by its
  # RUN_ID suffix among the branches the clone already fetched. A run stopped before it ever pushed
  # has none: it starts its branch afresh, as a new run would.
  resumed=
  if [ "${RESUME:-0}" = 1 ]; then
    resumed=$(git for-each-ref --format='%(refname:strip=3)' "refs/remotes/origin/*/*-$RUN_ID" |
                head -n 1)
  fi

  if [ -n "${RUN_BRANCH:-}" ]; then
    # run.sh --branch: an existing branch of origin's (a pull request's) is this run's to work on,
    # and the only one the guard lets it push. Fresh or resumed alike: the branch is the run's.
    if ! git rev-parse --verify --quiet "refs/remotes/origin/$RUN_BRANCH" >/dev/null; then
      echo "❌ git-workspace: origin has no branch '$RUN_BRANCH' to work on (a pull request from a fork has its branch elsewhere)" >&2
      exit 1
    fi
    AGENT_BRANCH="$RUN_BRANCH"
    export AGENT_BRANCH
    git checkout -q -B "$AGENT_BRANCH" "origin/$AGENT_BRANCH"
    git branch -q --set-upstream-to "origin/$AGENT_BRANCH"
    echo "✅ Checked out the existing branch $AGENT_BRANCH in isolated /workspace (RUN_ID=$RUN_ID)"

    printf 'You are working in an isolated clone at /workspace on the existing branch %s, which this sandbox run (RUN_ID=%s) was started on.' \
      "$AGENT_BRANCH" "$RUN_ID" | agent_brief
    pr=$(gh pr view "$AGENT_BRANCH" --json number,url,state \
           --jq 'select(.state=="OPEN") | "#\(.number) \(.url)"' 2>/dev/null || true)
    [ -n "$pr" ] && printf ' It is the branch of the open pull request %s.' \
      "$pr" | agent_brief

  elif [ -n "$resumed" ]; then
    AGENT_BRANCH="$resumed"
    export AGENT_BRANCH
    git checkout "$AGENT_BRANCH"
    echo "✅ Resumed branch $AGENT_BRANCH in isolated /workspace (RUN_ID=$RUN_ID)"

    printf 'You are resuming an existing sandbox run (RUN_ID=%s) on its existing branch %s.' \
      "$RUN_ID" "$AGENT_BRANCH" | agent_brief

    # Surface any existing PR, so a role whose briefing has it open one updates that one instead.
    pr=$(gh pr view "$AGENT_BRANCH" --json number,url,state \
           --jq 'select(.state=="OPEN") | "#\(.number) \(.url)"' 2>/dev/null || true)
    [ -n "$pr" ] && printf ' A pull request is already open for this branch: %s.' \
      "$pr" | agent_brief

  else
    # Created HERE, before the agent starts, so all of its work is on it.
    # A URL repo's base branch (its project's, or its role's target branch) is first checked here.
    if ! git rev-parse --verify --quiet "refs/remotes/origin/$BASE_BRANCH" >/dev/null; then
      echo "❌ git-workspace: origin has no branch '$BASE_BRANCH' to cut from (set its base branch in the project's settings, or the role's target branch for the project group)" >&2
      exit 1
    fi
    git checkout -b "$AGENT_BRANCH" "origin/$BASE_BRANCH"
    echo "✅ Created branch $AGENT_BRANCH off origin/$BASE_BRANCH in isolated /workspace (RUN_ID=$RUN_ID)"

    # stdout is invisible to the agent, so the branch has to reach it through the prompt — otherwise
    # its first act is often to create one of its own, which the guard then rejects. What the agent
    # does with it (commit, push, open a pull request, or leave it as it is) is its role's briefing's
    # to say: a reviewer's token cannot push at all.
    printf 'You are working in an isolated clone at /workspace on the branch %s, created for this sandbox run (RUN_ID=%s) off %s.' \
      "$AGENT_BRANCH" "$RUN_ID" "$BASE_BRANCH" | agent_brief
  fi
fi

# A target naming {branch} (integration/{branch}) is this run's own: {branch} becomes the run's
# branch, now that it is known, and TARGET_BRANCH the expanded name for the agent's tools (the github plugin's
# gh aims pull requests at it). It does not exist yet: something else creates it later.
target_later=
case "${TARGET_BRANCH:-}" in
  *'{branch}'*)
    target_later=1
    _rest=$TARGET_BRANCH
    TARGET_BRANCH=
    while :; do
      case $_rest in
        *'{branch}'*) TARGET_BRANCH="$TARGET_BRANCH${_rest%%\{branch\}*}$AGENT_BRANCH"; _rest=${_rest#*\{branch\}} ;;
        *) break ;;
      esac
    done
    TARGET_BRANCH="$TARGET_BRANCH$_rest"
    unset _rest
    export TARGET_BRANCH
    ;;
esac

# Where the work lands (the core's TARGET_BRANCH: a role's targetBranch for the project's group), for a run of its own branch: one started on an
# existing branch has its pull request, if any, already aimed. What a pull request is, and how the
# agent opens one, is the forge's (the github plugin's gh passes --base, GH-08); this only says where it goes.
if [ -n "${TARGET_BRANCH:-}" ] && [ -n "${REPO_URL:-}" ] && [ -z "${RUN_BRANCH:-}" ]; then
  printf " Its work lands on %s: a pull or merge request for it targets %s, not the repository's default branch." \
    "$TARGET_BRANCH" "$TARGET_BRANCH" | agent_brief
  [ -z "$target_later" ] ||
    printf " %s does not exist yet: it is created once this branch's unit tests pass, so open the pull request after that." \
      "$TARGET_BRANCH" | agent_brief
fi
unset target_later

# The branch guard (branchGuard): git runs bin/hooks/ for every agent, whose pre-push refuses any
# ref but this run's branch. GIT_CONFIG_* outranks the repo's own core.hooksPath; the hooks chain to
# the repo's own. Only claimed where it applies — a repo with no remote pushes nowhere — since
# describing a restriction that isn't there would make the agent waste turns working around it.
if [ "${BRANCH_GUARD:-}" = 1 ]; then
  _n=${GIT_CONFIG_COUNT:-0}
  export "GIT_CONFIG_KEY_$_n=core.hooksPath" "GIT_CONFIG_VALUE_$_n=$PLUGIN_DIR/bin/hooks"
  export GIT_CONFIG_COUNT=$((_n + 1))
  unset _n
fi
if [ "${BRANCH_GUARD:-}" = 1 ] && [ -n "${REPO_URL:-}" ]; then
  printf ' Only this branch can be pushed: a pre-push hook rejects any other ref.\n' | agent_brief
else
  printf ' Stay on this branch for all of your work.\n' | agent_brief
fi
