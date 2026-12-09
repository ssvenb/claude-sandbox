# shellcheck shell=bash
# Host stage: the DeepSeek API key stays on this machine. The core credential proxy
# (credential_proxy_serve) gets a route to DeepSeek's API (DEEPSEEK_API_URL, default
# https://api.deepseek.com; a gateway's may carry a path prefix) that adds the api-key DEEPSEEK_AUTH names
# as `x-api-key`: its Anthropic-compatible Messages API, which dsh speaks, the model list and the
# Search and Fetch APIs of its web tools. The container gets DEEPSEEK_BASE_URL pointed at the route
# and DEEPSEEK_API_KEY set to the placeholder.
#
# And a per-run DSH_HOME (~/.dsh: its sessions), kept on this machine, so a resumed run carries on
# its conversation; forget-run.sh removes it once the run is gone for good.
DEEPSEEK_PROXY_PORT=47940
DEEPSEEK_API_URL=${DEEPSEEK_API_URL:-https://api.deepseek.com}
[[ "$DEEPSEEK_API_URL" =~ ^https?://[^[:space:]/]+(/[^[:space:]]*)?$ ]] ||
  die "deepseek: DEEPSEEK_API_URL must be an http(s) URL (got: $DEEPSEEK_API_URL)"
if [ -n "${DEEPSEEK_AUTH:-}" ]; then
  DEEPSEEK_PROXY_ROUTES=$(jq -nc --arg credential "$DEEPSEEK_AUTH" --arg upstream "${DEEPSEEK_API_URL%/}" --argjson port "$DEEPSEEK_PROXY_PORT" '[{
    name: "deepseek", port: $port, upstream: $upstream, containers: "sandbox",
    allowPaths: ["/anthropic/", "/models", "/v1/tools/"], allowMethods: ["GET", "POST", "DELETE"],
    auth: {credential: $credential, header: "x-api-key"}, rewriteUrls: false, stream: true, brief: false,
    containerEnv: {DEEPSEEK_BASE_URL: "http://127.0.0.1:\($port)/anthropic"}, credentialEnv: ["DEEPSEEK_API_KEY"]}]')
  credential_proxy_serve deepseek "$DEEPSEEK_PROXY_ROUTES"
elif ! agent_auth_provided; then
  die "DeepSeek needs an API key: pick an api-key authentication (from platform.deepseek.com) as the API key of the deepseek agent"
fi

DEEPSEEK_HOME_RUN="${XDG_STATE_HOME:-$HOME/.local/state}/claude-sandbox/deepseek-home/$RUN_ID"
mkdir -p -m 700 "$DEEPSEEK_HOME_RUN"
pass_mount "$DEEPSEEK_HOME_RUN" /home/node/.dsh

# The role's model for the run's project group (the sandbox's AGENT_MODEL); unset: deepseek-v4-pro (chat.mjs).
DEEPSEEK_MODEL=${AGENT_MODEL:-}
pass_env DEEPSEEK_MODEL
