# shellcheck shell=sh
# Agent stage: gh, and through it git, authenticated with the run's GitHub tokens, which the host
# mints (asked of the token interface) and re-mints every 40 minutes under /run/credentials (GH-03);
# what they are minted from never enters the container. Without github-token the run has no GitHub
# token: gh logs in to nothing, git gets no credentials and the agent is told nothing (GH-11).

GH_TOKEN_FILE=/run/credentials/github-token
[ -s "$GH_TOKEN_FILE" ] || { unset GH_TOKEN_FILE; return 0; }

# The run's repo's host (github.com, or a GitHub Enterprise Server's), which gh asks; without a repo
# (a project group's run), the host the run's tokens are for (GITHUB_HOST, plugin.py's).
GH_HOST=$(printf '%s\n' "${REPO_URL:-}" | sed -nE 's#^([a-z+]+://)?([^@/]+@)?([^/:]+\.[^/:]+)[/:].*#\3#p' | tr 'A-Z' 'a-z')
export GH_HOST="${GH_HOST:-${GITHUB_HOST:-github.com}}"
gh auth login --hostname "$GH_HOST" --with-token <"$GH_TOKEN_FILE"
gh auth setup-git --hostname "$GH_HOST"
# git, like bin/gh: every repo with the read-only token (plus issues), the run's own with gh's login (GH-06, GH-07).
git config --global --replace-all "credential.https://$GH_HOST.helper" ''
git config --global --add "credential.https://$GH_HOST.helper" \
  '!GH_TOKEN=$(cat /run/credentials/github-token-all) /usr/bin/gh auth git-credential'
case "${REPO_URL:-}" in
  "https://$GH_HOST/"*)
    for url in "${REPO_URL%.git}" "${REPO_URL%.git}.git"; do
      git config --global --replace-all "credential.$url.helper" ''
      git config --global --add "credential.$url.helper" '!/usr/bin/gh auth git-credential'
    done ;;
esac
echo "✅ GitHub CLI authenticated successfully for the Agent!"

# The host replaces the file with each new token: hand each one to gh as it arrives (GH-05).
(
  last=$(cat "$GH_TOKEN_FILE")
  while sleep 60; do
    token=$(cat "$GH_TOKEN_FILE") || continue
    [ "$token" != "$last" ] || continue
    printf '%s\n' "$token" | gh auth login --hostname "$GH_HOST" --with-token && last=$token
  done
) </dev/null >/dev/null 2>&1 &
unset GH_TOKEN_FILE

# What the tokens may do: the permissions the run's token is granted (capped at what the App's
# installation accepted, /run/credentials/github-permissions; GH-09). What the agent does with
# them (open a pull request, review one) is its role's briefing's to say; seeing a pull request's
# CI through to green is every session's (GH-10).
agent_briefing_is_open || return 0
_gh_granted=$(cat /run/credentials/github-permissions 2>/dev/null) || _gh_granted='{}'
_gh_may="which it may use with these permissions and no others: $(printf '%s' "$_gh_granted" | jq -r 'to_entries | map("\(.key): \(.value)") | join(", ")' 2>/dev/null)"
_gh_writes=$(printf '%s' "$_gh_granted" | jq -r 'any(.[]; . == "write")' 2>/dev/null)
agent_brief <<BRIEF

## GitHub

You are authenticated with GitHub (\`gh\`, and git through it), with two tokens, both re-minted
every 40 minutes. \`/run/credentials/github-token\` is scoped to this run's repository, $_gh_may.
It is what \`gh\` is logged in with. \`/run/credentials/github-token-all\` reaches every other
repository of the GitHub App, read-only$([ "$_gh_writes" != true ] || printf ' except that it may create issues (not comment on or close them)').
\`gh\` (a wrapper at \`/usr/local/bin/gh\`) and git pick the token by the repository a command
targets: \`-R/--repo\`, \`gh api repos/OWNER/NAME/…\`, \`gh repo <cmd> OWNER/NAME\`, else the current
directory's origin. If a call is refused (401, 403, or 404 on a repository that exists), it
probably went out with the wrong token: name the repository with \`--repo\`, or set it yourself,
e.g. \`GH_TOKEN=\$(cat /run/credentials/github-token-all) /usr/bin/gh …\`. Writing anything but
issues to another repository is not possible.

A pull request you open is not done until its CI is green. You learn of its CI's results from the
messages your role's triggers send you: do not wait for, watch or poll its checks. Where one fails,
read why, fix it and push again.
BRIEF
unset _gh_may _gh_granted
[ "$_gh_writes" = true ] || { unset _gh_writes; return 0; }
unset _gh_writes
agent_brief <<'BRIEF'

If the sandbox itself gets in your way (a hook blocks something it should not, a tool or
credential is missing, its instructions are wrong or unclear), file an issue on the sandbox's
own repository: `gh issue create --repo ssvenb/claude-sandbox`. Say what you ran, what happened
and what you expected, and tell the user you filed it. Filing is all you can do there: you
cannot comment on, close or reopen those issues (GraphQL answers "Resource not accessible by
integration"), and that is intended. Once you have filed one, following it up is the user's job.
Problems with the project you are working on go to the user, not there.
BRIEF
