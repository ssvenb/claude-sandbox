# shellcheck shell=sh
# Agent stage: each kind host.sh minted tokens for ($TOKEN_AUTH_KINDS) sets the container up to use
# them, from its own <kind>/agent-init.sh: gh and git logged in, the Google identity served.

for _token_auth_kind in ${TOKEN_AUTH_KINDS:-}; do
  case $_token_auth_kind in
    # shellcheck disable=SC1090  # one of these kinds
    github-app|gcp-service-account) . "$PLUGIN_DIR/$_token_auth_kind/agent-init.sh" ;;
  esac
done
unset _token_auth_kind
