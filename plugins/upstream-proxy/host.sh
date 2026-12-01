# shellcheck shell=bash
# Host stage. Starts one credential-injecting reverse proxy per route, on YOUR machine, and hands
# the container nothing but the unix sockets they listen on — the API keys stay with the proxy and
# never reach the container.
#
# Routes are the project's, from its file: what its code calls, on which port. Which of them a run
# may call, with which credential and which methods and paths, its role grants (roles.json):
#
#   project: { "plugins": { "upstream-proxy": { "routes": [ {"name": "llm", "port": 8082, "upstream": …} ] } } }
#   role:    { "plugins": { "upstream-proxy": { "grants": [ {"route": "llm", "auth": {…}, "allowMethods": […]} ] } } }
#
# A route no grant names is not started.
#
# A route's .containers says who reaches it: the sandbox, its siblings (dev-server's demo) or both,
# the default. A sibling takes the code the agent writes, so what it reaches the agent reaches too,
# one restart later: give it different access, not more.
#
# No routes → the plugin does nothing, which is why it can stay on by default.

UPSTREAM_PROXY_ROUTES_JSON=$(plugin_config_json '.routes' '[]')
printf '%s' "$UPSTREAM_PROXY_ROUTES_JSON" | jq -e 'type == "array"' >/dev/null 2>&1 \
  || die "upstream-proxy: .plugins[\"upstream-proxy\"].routes in '$PROJECT_CONFIG_FILE' must be an array."

UPSTREAM_PROXY_GRANTS_JSON=$(plugin_config_json '.grants' '[]')
printf '%s' "$UPSTREAM_PROXY_GRANTS_JSON" | jq -e 'type == "array" and all(type == "object" and (.route | type) == "string")' >/dev/null 2>&1 \
  || die "upstream-proxy: .plugins[\"upstream-proxy\"].grants of role '${SANDBOX_ROLE:-}' must be a list of {route, …}."

# Each granted route with what its grant adds (credential, methods, paths); the project's file has
# no say in those. Routes the role does not grant are left out, and said so.
UPSTREAM_PROXY_DENIED=$(jq -r --argjson g "$UPSTREAM_PROXY_GRANTS_JSON" \
  '[.[] | .name as $n | select(all($g[]; .route != $n)) | .name] | join(", ")' <<<"$UPSTREAM_PROXY_ROUTES_JSON")
UPSTREAM_PROXY_ROUTES_JSON=$(jq -c --argjson g "$UPSTREAM_PROXY_GRANTS_JSON" '[.[] | .name as $n
  | ([$g[] | select(.route == $n)] | first) as $grant | select($grant != null)
  | del(.auth, .allowMethods, .allowPaths) + ($grant | del(.route))]' <<<"$UPSTREAM_PROXY_ROUTES_JSON")
[ -z "$UPSTREAM_PROXY_DENIED" ] \
  || echo "🚫 upstream-proxy: not granted to role '${SANDBOX_ROLE:-<none>}', so not proxied: $UPSTREAM_PROXY_DENIED"
unset UPSTREAM_PROXY_DENIED

if [ "$(printf '%s' "$UPSTREAM_PROXY_ROUTES_JSON" | jq 'length')" = 0 ]; then
  echo "ℹ️  upstream-proxy: no routes granted; nothing proxied."
  return 0
fi

# A route's auth.credential names an entry of your authentications, which the proxy reads itself:
# no key ever passes through run.sh's environment, one stray pass_env away from the container.
UPSTREAM_PROXY_ARGS=()
[ -z "${SANDBOX_AUTH_FILE:-}" ] || UPSTREAM_PROXY_ARGS=(--auth-file "$SANDBOX_AUTH_FILE")

# One proxy per project: every sandbox launched from this checkout with these routes shares it —
# the first run starts it and the last one to exit stops it. A changed config gets a proxy of its own.
UPSTREAM_PROXY_KEY=$(printf '%s\n' "${HOST_CWD:-${REPO_URL:-}}" "${SANDBOX_AUTH_FILE:-}" "$UPSTREAM_PROXY_ROUTES_JSON" \
  | sha256sum | cut -c1-12)
UPSTREAM_PROXY_DIR="${TMPDIR:-/tmp}/upstream-proxy-$(id -u)-$UPSTREAM_PROXY_KEY"
mkdir -p -m 755 "$UPSTREAM_PROXY_DIR"
[ -O "$UPSTREAM_PROXY_DIR" ] && [ ! -L "$UPSTREAM_PROXY_DIR" ] \
  || die "upstream-proxy: '$UPSTREAM_PROXY_DIR' is not yours; remove it and run again."
UPSTREAM_PROXY_SOCK_DIR="$UPSTREAM_PROXY_DIR/sockets"
# One file per run.sh using the proxy, named after its pid.
UPSTREAM_PROXY_USERS="$UPSTREAM_PROXY_DIR/users"
UPSTREAM_PROXY_PID_FILE="$UPSTREAM_PROXY_DIR/proxy.pid"
UPSTREAM_PROXY_ROUTE_FILE="$UPSTREAM_PROXY_DIR/routes.json"
# The proxy logs a line per request; run.sh shares its terminal with the agent's TUI, so send that
# to a file instead of into the agent's input field.
UPSTREAM_PROXY_LOG="$UPSTREAM_PROXY_DIR/proxy.log"

# A run killed before its exit hook leaves its file behind; a dead pid holds nothing.
upstream_proxy_prune() {
  local f
  for f in "$1/users"/*; do
    [ -e "$f" ] || continue
    kill -0 "${f##*/}" 2>/dev/null || rm -f "$f"
  done
}

# Stop the proxy in dir $1 once no live run uses it. The caller holds that dir's lock.
upstream_proxy_reap() {
  upstream_proxy_prune "$1"
  compgen -G "$1/users/*" >/dev/null && return
  kill "$(cat "$1/proxy.pid" 2>/dev/null)" 2>/dev/null || true
  # Everything but the lock, which a run starting right now may already be waiting on.
  find "$1" -mindepth 1 ! -name lock -delete || true
}

upstream_proxy_release() {
  local fd
  exec {fd}>"$UPSTREAM_PROXY_DIR/lock"
  flock "$fd"
  rm -f "$UPSTREAM_PROXY_USERS/$$"
  upstream_proxy_reap "$UPSTREAM_PROXY_DIR"
  exec {fd}>&-
}

# A killed run under another config (an edited route, a different checkout) leaves its proxy
# orphaned in a dir no later run of that key visits. Sweep them all; a dir
# whose lock is busy belongs to a run starting or exiting right now, which settles it itself.
for _dir in "${TMPDIR:-/tmp}/upstream-proxy-$(id -u)-"*/; do
  _dir=${_dir%/}
  [ "$_dir" != "$UPSTREAM_PROXY_DIR" ] && [ -O "$_dir" ] && [ ! -L "$_dir" ] || continue
  exec {_fd}>"$_dir/lock"
  flock -n "$_fd" && upstream_proxy_reap "$_dir"
  exec {_fd}>&-
done
unset _dir _fd

exec {UPSTREAM_PROXY_LOCK_FD}>"$UPSTREAM_PROXY_DIR/lock"
flock "$UPSTREAM_PROXY_LOCK_FD"
upstream_proxy_prune "$UPSTREAM_PROXY_DIR"
UPSTREAM_PROXY_PID=$(cat "$UPSTREAM_PROXY_PID_FILE" 2>/dev/null || true)
if [ -n "$UPSTREAM_PROXY_PID" ] && kill -0 "$UPSTREAM_PROXY_PID" 2>/dev/null; then
  echo "♻️  upstream-proxy: sharing the proxy of this project's other running sandbox(es)"
else
  mkdir -p -m 755 "$UPSTREAM_PROXY_SOCK_DIR"  # proxy.py makes sandbox/ and siblings/ in it
  # proxy.py takes a file; keep the routes out of the process table.
  printf '%s' "$UPSTREAM_PROXY_ROUTES_JSON" >"$UPSTREAM_PROXY_ROUTE_FILE"
  "$PLUGIN_DIR/host/proxy.py" \
    ${UPSTREAM_PROXY_ARGS[@]+"${UPSTREAM_PROXY_ARGS[@]}"} \
    "$UPSTREAM_PROXY_ROUTE_FILE" "$UPSTREAM_PROXY_SOCK_DIR" \
    </dev/null >"$UPSTREAM_PROXY_LOG" 2>&1 {UPSTREAM_PROXY_LOCK_FD}>&- &
  UPSTREAM_PROXY_PID=$!
  echo "$UPSTREAM_PROXY_PID" >"$UPSTREAM_PROXY_PID_FILE"
fi
mkdir -p -m 700 "$UPSTREAM_PROXY_USERS"
: >"$UPSTREAM_PROXY_USERS/$$"
# The exit hooks fire once the container is gone.
on_exit upstream_proxy_release
flock -u "$UPSTREAM_PROXY_LOCK_FD"
exec {UPSTREAM_PROXY_LOCK_FD}>&-

# Wait for every socket rather than racing the container.
for _ in $(seq 1 50); do
  missing=0
  while read -r path; do
    [ -S "$UPSTREAM_PROXY_SOCK_DIR/$path" ] || missing=1
  done < <(jq -r '.[] | .name as $n | (if (.containers // "both") == "both" then "sandbox", "siblings"
                                      else .containers end) | "\(.)/\($n).sock"' "$UPSTREAM_PROXY_ROUTE_FILE")
  [ "$missing" = 0 ] && break
  kill -0 "$UPSTREAM_PROXY_PID" 2>/dev/null \
    || die "upstream-proxy: the proxy exited during startup."$'\n'"$(cat "$UPSTREAM_PROXY_LOG")"
  sleep 0.1
done
[ "${missing:-1}" = 0 ] \
  || die "upstream-proxy: sockets did not appear in $UPSTREAM_PROXY_SOCK_DIR."$'\n'"$(cat "$UPSTREAM_PROXY_LOG")"

# ${VAR} in a containerEnv value is expanded from run.sh's environment, so a non-secret setting the
# host already has (a deployment name, an api version) need not be repeated. This DOES put that
# value in the container — naming a credential here defeats the proxy, so don't.
upstream_proxy_expand() {
  local in=$1 out="" name rest
  while [ -n "$in" ]; do
    case "$in" in
      *'${'*)
        out+=${in%%'${'*}
        rest=${in#*'${'}
        case "$rest" in
          *'}'*)
            name=${rest%%\}*}
            out+="${!name-}"
            in=${rest#*\}}
            ;;
          *) out+=$rest; in="" ;;
        esac
        ;;
      *) out+=$in; in="" ;;
    esac
  done
  printf '%s' "$out"
}

# upstream_proxy_hand <sandbox|siblings> [sibling_pass]: what the routes for those containers
# (their .containers, both by default) hand them, through the pass_ helpers, or for siblings through
# sibling_pass so the sandbox never sees them. Each gets a socket directory of its own: a sandbox
# that could connect to a route meant for the demo alone would have that route's access too.
upstream_proxy_hand() {
  local routes key value
  routes=$(jq -c --arg c "$1" 'map(select((.containers // "both") | . == $c or . == "both"))' "$UPSTREAM_PROXY_ROUTE_FILE")
  [ "$(jq length <<<"$routes")" != 0 ] || return 0
  # Read-only: the directory is shared by the project's running sandboxes, and one that could swap
  # a socket there for its own would sit between the others and the proxy. Connecting needs no write.
  ${2:-} pass_mount "$UPSTREAM_PROXY_SOCK_DIR/$1" /run/upstream-proxy ro
  # name:port pairs drive the container-side forwarder in agent-init.sh, and the agent's briefing.
  ${2:-} pass_value UPSTREAM_PROXY_PORTS "$(jq -r '[.[] | "\(.name):\(.port)"] | join(" ")' <<<"$routes")"
  # Each route declares the env the container should see: endpoints pointed at loopback, and
  # placeholder credentials for SDKs that insist on one. The real values never leave this host.
  while IFS=$'\t' read -r key value; do
    ${2:-} pass_value "$key" "$(upstream_proxy_expand "$value")"
  done < <(jq -r '.[] | (.containerEnv // {}) | to_entries[] | "\(.key)\t\(.value)"' <<<"$routes")
  # credentialEnv: the variables an SDK insists on holding a key in. The proxy adds the real one,
  # so the container only ever gets a fixed placeholder — nothing to configure, nothing to leak.
  while read -r key; do
    ${2:-} pass_value "$key" proxied-on-the-host
  done < <(jq -r '.[] | (.credentialEnv // [])[]' <<<"$routes")
}
upstream_proxy_hand sandbox
# Siblings (dev-server's demo) take their own routes, not a copy of the sandbox's.
sibling_pass
upstream_proxy_hand siblings sibling_pass

echo "🔒 upstream-proxy: $(jq -r '[.[] | .name + (if (.containers // "both") == "both" then "" else " (\(.containers))" end)]
  | join(", ")' "$UPSTREAM_PROXY_ROUTE_FILE") proxied from the host"
