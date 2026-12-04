# shellcheck shell=bash
# Host stage: Copilot CLI's GitHub token stays on this machine. Runs after the plugin host stage, so
# home.sh (your ~/.copilot, COPILOT_HOME_LOGIN) or a plugin that brings its own credentials
# (the agent service's agent_auth_provided) has already had its say.
#
# The core credential proxy (credential_proxy_serve) gets two routes (host/routes.py): GitHub's
# /copilot_internal API and the Copilot API, each adding the copilot-token COPILOT_AUTH names, else
# the login `copilot login` stored in your config.json. The container gets
# COPILOT_DEBUG_GITHUB_API_URL and COPILOT_API_URL pointed at them, and COPILOT_GITHUB_TOKEN set to
# the placeholder. The token is a fine-grained PAT with "Copilot Requests" or a Copilot/gh OAuth
# token; the installation tokens token-auth mints are NOT accepted, hence its own authentication.

# GitHub's API on this loopback port in the container, the Copilot API on the next.
COPILOT_PROXY_PORT=47930
if [ -n "${COPILOT_AUTH:-}" ]; then
  COPILOT_PROXY_ARGS=(--token "$COPILOT_AUTH")
elif [ "${COPILOT_HOME_LOGIN:-0}" = 1 ]; then
  COPILOT_PROXY_ARGS=(--login "${COPILOT_HOME_DIR:-$HOME/.copilot}/config.json")
elif agent_auth_provided; then
  return 0
else
  die "Copilot needs credentials: pick a copilot-token authentication (a fine-grained PAT with the 'Copilot Requests' permission) as the GitHub token of the copilot agent, or switch its Mount ~/.copilot on"
fi
COPILOT_PROXY_ROUTES=$(python3 "$AGENT_DIR/host/routes.py" --port "$COPILOT_PROXY_PORT" "${COPILOT_PROXY_ARGS[@]}") || exit 1
credential_proxy_serve copilot "$COPILOT_PROXY_ROUTES"
