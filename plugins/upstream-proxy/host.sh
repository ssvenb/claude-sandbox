# shellcheck shell=bash
# Host stage. The project's routes, served by the core credential proxy (credential_proxy_serve,
# src/services/credproxy/host/credential-proxy.sh): one credential-injecting reverse proxy on YOUR machine,
# the container handed nothing but the unix sockets it listens on — the API keys stay with the
# proxy and never reach the container.
#
# Routes are the project's, from its file: what its code calls, on which port, with which credential
# and which methods and paths:
#
#   { "plugins": { "upstream-proxy": { "routes": [ {"name": "llm", "port": 8082, "upstream": …,
#                                                   "auth": {…}, "allowMethods": […]} ] } } }
#
# A route's .containers says who reaches it: the sandbox, its siblings (dev-server's demo) or both,
# the default. A sibling takes the code the agent writes, so what it reaches the agent reaches too,
# one restart later: give it different access, not more.
#
# No routes → the plugin does nothing, which is why it can stay on by default.

UPSTREAM_PROXY_ROUTES_JSON=$(plugin_config_json '.routes' '[]')
printf '%s' "$UPSTREAM_PROXY_ROUTES_JSON" | jq -e 'type == "array"' >/dev/null 2>&1 \
  || die "upstream-proxy: .plugins[\"upstream-proxy\"].routes in '$PROJECT_CONFIG_FILE' must be an array."

# Grants once held a route's credential, methods and paths. A route started without them would relay
# every method and path unauthenticated, so a file that still has them is refused, not half-read.
[ "$(plugin_config_json '.grants' null)" = null ] \
  || die "upstream-proxy: grants are gone: in '$PROJECT_CONFIG_FILE', move each grant's auth, allowMethods and allowPaths onto the route it names, then delete .plugins[\"upstream-proxy\"].grants."

if [ "$(printf '%s' "$UPSTREAM_PROXY_ROUTES_JSON" | jq 'length')" = 0 ]; then
  echo "ℹ️  upstream-proxy: no routes configured in '$PROJECT_CONFIG_FILE'; nothing proxied."
  return 0
fi

# A project's route names a credential, never a provider: a provider is code the proxy runs on this
# machine, an agent's or a plugin's to declare, not a project file's.
printf '%s' "$UPSTREAM_PROXY_ROUTES_JSON" | jq -e 'all(.[]; ((.auth // {}) | type == "object"
    and (keys - ["credential", "header", "accessBoundary"] | length == 0)))' >/dev/null 2>&1 \
  || die "upstream-proxy: a route's auth in '$PROJECT_CONFIG_FILE' holds only credential, header and accessBoundary."

credential_proxy_serve upstream-proxy "$UPSTREAM_PROXY_ROUTES_JSON"
