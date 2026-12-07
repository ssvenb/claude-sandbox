# shellcheck shell=sh
# Agent stage, github-app kind (sourced by ../agent-init.sh): authenticate gh — and through it git — with the installation token the host minted.
# The App key never enters the container; the host re-mints the token every 40 min and replaces
# the file, so hand each new one to gh as it arrives.

export GH_HOST="${GH_HOST:-github.com}"
GH_TOKEN_FILE=/run/credentials/github-token
# gh's git credential helper reports the host's `user`; every login resets it to the App's bot.
gh_set_user() { [ -z "${GH_USERNAME:-}" ] || gh config set -h "$GH_HOST" user "$GH_USERNAME" 2>/dev/null; }
gh auth login --hostname "$GH_HOST" --with-token <"$GH_TOKEN_FILE"
gh_set_user
gh auth setup-git --hostname "$GH_HOST"
# git, like bin/gh: every repo with the read-only token (plus issues), the run's own with gh's login.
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

(
  last=$(cat "$GH_TOKEN_FILE")
  while sleep 60; do
    token=$(cat "$GH_TOKEN_FILE") || continue
    [ "$token" != "$last" ] || continue
    printf '%s\n' "$token" | gh auth login --hostname "$GH_HOST" --with-token && { last=$token; gh_set_user; }
  done
) </dev/null >/dev/null 2>&1 &
unset GH_TOKEN_FILE

# What the tokens may do: the permissions the run's token is granted (the host's minter writes them,
# capped at what the App's installation accepted, to /run/credentials/github-permissions). What the
# agent does with them (open a pull request, review one) is its role's briefing's to say.
agent_briefing_is_open || return 0
# Without it (a minter of old), what the role's access asks for (permissions.json).
_gh_granted=$(cat /run/credentials/github-permissions 2>/dev/null) ||
  _gh_granted=$(jq -c --arg a "${GH_ACCESS:-write}" '.access[$a] + {metadata: "read"}' "$PLUGIN_DIR/github-app/permissions.json" 2>/dev/null) ||
  _gh_granted='{}'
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
