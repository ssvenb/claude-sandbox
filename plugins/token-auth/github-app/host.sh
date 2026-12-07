# shellcheck shell=bash
# Host stage, github-app kind (sourced by ../host.sh). The App private key stays on this machine: installation tokens are minted here, and
# the container only ever sees the current ones: /run/credentials/github-token, scoped to the run's
# repo with the permissions its role chooses, and github-token-all, every repo of the App read-only plus issues.

# GH_APP_ID and GH_PRIVATE_KEY_FILE come from the github-app authentication GH_AUTH names (auth.json).
[ -f "$GH_PRIVATE_KEY_FILE" ] || die "token-auth: github-app authentication '${GH_AUTH:-}' has no private key yet: upload it in the sandbox settings."
# The key is read by your own user (run.sh, and the refresher every 40 min), not by root.
[ -r "$GH_PRIVATE_KEY_FILE" ] || die "token-auth: the private key of authentication '${GH_AUTH:-}' is not readable by $(id -un): upload it in the sandbox settings again."

GITHUB_AUTH_DIR=$TOKEN_AUTH_DIR/github-app
# What the run's repo token may do: its entry's access, as its role assigns it (mint.py).
GH_ACCESS=$(plugin_config '[.tokens[]? | select(.kind == "github-app") | .access][0]' write)
case $GH_ACCESS in
  write|merge|review|read) ;;
  *) die "token-auth: a github-app token's access must be write, merge, review or read (got: $GH_ACCESS)." ;;
esac
pass_value GH_ACCESS "$GH_ACCESS"
# The permissions the role chooses instead (a map: repository permission → read or write), which win
# over its access; checked against the repository permissions GitHub has (permissions.json).
GH_PERMISSIONS=$(plugin_config_json '[.tokens[]? | select(.kind == "github-app") | .permissions][0]')
if [ "$GH_PERMISSIONS" != null ]; then
  _gh_wrong=$(jq -r --slurpfile known "$GITHUB_AUTH_DIR/permissions.json" '
    if type != "object" then "it is not a map of permission to read or write"
    else [to_entries[] | select((.key | in($known[0].names) | not) or (.value | IN("read", "write") | not))
          | "\(.key): \(.value)"] | join(", ") end' <<<"$GH_PERMISSIONS")
  [ -z "$_gh_wrong" ] || die "token-auth: a github-app token's permissions must map repository permissions to read or write (wrong: $_gh_wrong)."
  unset _gh_wrong
else
  GH_PERMISSIONS=
fi
# The paths a push may change (allowedPaths), only where the token writes contents: the core's
# PUSH_PATHS, which a branch guard checks pushes against.
if [ -n "$GH_PERMISSIONS" ]; then
  _gh_contents=$(jq -r '.contents // ""' <<<"$GH_PERMISSIONS")
else
  _gh_contents=$(jq -r --arg a "$GH_ACCESS" '.access[$a].contents' "$GITHUB_AUTH_DIR/permissions.json")
fi
_gh_paths=$(plugin_config_json '[.tokens[]? | select(.kind == "github-app") | .allowedPaths][0] // [] | map(select(type == "string" and . != ""))' '[]')
if [ "$_gh_contents" = write ] && [ "$_gh_paths" != "[]" ]; then
  pass_value PUSH_PATHS "$_gh_paths"
fi
unset _gh_contents _gh_paths
# Minted once every host stage has run (the credentials service), for the core's REPO_URL: it picks
# the installation that owns the repo.
github_auth_mint() {
  GH_APP_ID="$GH_APP_ID" GH_PRIVATE_KEY_FILE="$GH_PRIVATE_KEY_FILE" GH_HOST="${GH_HOST:-github.com}" GH_ACCESS="$GH_ACCESS" GH_PERMISSIONS="$GH_PERMISSIONS" \
    REPO_URL="${REPO_URL:-}" "$GITHUB_AUTH_DIR/mint.py" "$@"
}
github_auth_mint_all() { github_auth_mint --all; }
# What the run's token is granted (its permissions, capped at the installation's), for the briefing.
github_auth_granted() { github_auth_mint --granted; }
# Installation tokens expire after 1h (hard GitHub limit); 40 min leaves room for failed attempts.
register_credential github-token 2400 github_auth_mint
register_credential github-token-all 2400 github_auth_mint_all
register_credential github-permissions 2400 github_auth_granted

pass_value GH_HOST "${GH_HOST:-github.com}"
[ -z "${GH_USERNAME:-}" ] || pass_value GH_USERNAME "$GH_USERNAME"
