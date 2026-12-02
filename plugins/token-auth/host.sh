# shellcheck shell=bash
# Host stage: the kinds of token the .tokens list names (what the run's role assigns its project's group), each resolved by run.sh into
# its own variable (GH_AUTH, GCP_AUTH: the authentication, its fields filled in as GH_APP_ID, …;
# `--set GH_AUTH=reviewer` swaps one for a run). Each kind's host.sh, in <kind>/, checks its
# authentication and registers its tokens (register_credential, host/credentials.sh); they are
# minted once every host stage has run, so git-workspace's REPO_URL is set by then, then refreshed
# in the background and mounted read-only at /run/credentials.

# shellcheck source=plugins/token-auth/host/credentials.sh
. "$PLUGIN_DIR/host/credentials.sh"

TOKEN_AUTH_KINDS=
[ -z "${GH_AUTH:-}" ] || TOKEN_AUTH_KINDS="$TOKEN_AUTH_KINDS github-app"
[ -z "${GCP_AUTH:-}" ] || TOKEN_AUTH_KINDS="$TOKEN_AUTH_KINDS gcp-service-account"
TOKEN_AUTH_KINDS=${TOKEN_AUTH_KINDS# }

# What install.sh builds in: only these kinds' tools (gh, the Google Cloud CLI). The Dockerfile's
# default is every kind.
pass_build_arg TOKEN_AUTH_KINDS "$TOKEN_AUTH_KINDS"
[ -n "$TOKEN_AUTH_KINDS" ] || return 0
pass_value TOKEN_AUTH_KINDS "$TOKEN_AUTH_KINDS"

TOKEN_AUTH_DIR=$PLUGIN_DIR
for _token_auth_kind in $TOKEN_AUTH_KINDS; do
  # shellcheck disable=SC1090  # one of the kinds above
  . "$TOKEN_AUTH_DIR/$_token_auth_kind/host.sh"
done
unset _token_auth_kind

after_host_stages credentials_start
