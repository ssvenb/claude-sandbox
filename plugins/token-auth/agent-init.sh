# shellcheck shell=sh
# Agent stage: each kind plugin.py set up ($TOKEN_AUTH_KINDS) that has a container side sets the
# container up to use its token: gcp-service-account serves the Google identity. github-app has
# none here: gh and git are set up by whoever asks for the token.

for _token_auth_kind in ${TOKEN_AUTH_KINDS:-}; do
  case $_token_auth_kind in
    # shellcheck disable=SC1090  # one of these kinds
    gcp-service-account) . "$PLUGIN_DIR/$_token_auth_kind/agent-init.sh" ;;
  esac
done
unset _token_auth_kind
