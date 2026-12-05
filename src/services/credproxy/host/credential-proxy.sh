# shellcheck shell=bash
# Layer 3, the credential proxy service, host side: what any agent's or plugin's host stage declares
# routes with. Sourced by the plugin and agent interfaces into the host stage's shell; it hands the
# sandbox its sockets through the sandbox service's stage helpers (spec.sh).
#
#   credential_proxy_serve <instance> <routes-json>
#
# starts (or shares) one credential-injecting reverse proxy (proxy.py, beside this file) for those
# routes, on YOUR machine, and hands the container nothing but the unix sockets it listens on, the
# routes' containerEnv, and their credentialEnv set to a placeholder: the keys, tokens and logins stay
# with the proxy. <instance> names it (upstream-proxy, claude): the sockets are mounted read-only at
# /run/credential-proxy/<instance>, where the container's forwarder
# (src/services/credproxy/container/credential-proxy.sh) bridges each to its loopback port.
#
# A route (proxy.py says all it holds): {name, port, upstream, containers, containerEnv,
# credentialEnv, allowMethods, allowPaths, auth, maxBodyBytes, localUrl, rewriteUrls, stream, brief}.
# Its auth names an authentication (auth.credential, which the proxy reads from SANDBOX_AUTH_FILE
# itself) or an agent's or a plugin's provider (auth.provider, a .py file of theirs, with
# auth.options): code that says what authenticates a request, e.g. a login it refreshes on this
# machine.
#
# A route's .containers says who reaches it: the sandbox, its siblings (dev-server's demo) or both,
# the default. Only a plugin's routes reach siblings (through sibling_pass); an agent's are the
# sandbox's. A sibling takes the code the agent writes, so what it reaches the agent reaches too, one
# restart later: give it different access, not more.
#
# One proxy per project and routes: every sandbox launched from this checkout with these routes
# shares it — the first run starts it and the last one to exit stops it. A changed config gets a
# proxy of its own; one a killed run left behind is swept by the next.

[ -z "${_SANDBOX_CREDENTIAL_PROXY_SH:-}" ] || return 0
_SANDBOX_CREDENTIAL_PROXY_SH=1
# shellcheck source=src/services/sandbox/host/spec.sh
. "$(dirname "${BASH_SOURCE[0]}")/../../../services/sandbox/host/spec.sh"

CREDENTIAL_PROXY_PY="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/proxy.py"
CREDENTIAL_PROXY_MOUNT=/run/credential-proxy
CREDENTIAL_PROXY_PLACEHOLDER=proxied-on-the-host

# A run killed before its exit hook leaves its file behind; a dead pid holds nothing.
credential_proxy_prune() {
  local f
  for f in "$1/users"/*; do
    [ -e "$f" ] || continue
    kill -0 "${f##*/}" 2>/dev/null || rm -f "$f"
  done
}

# Stop the proxy in dir $1 once no live run uses it. The caller holds that dir's lock.
credential_proxy_reap() {
  credential_proxy_prune "$1"
  compgen -G "$1/users/*" >/dev/null && return
  kill "$(cat "$1/proxy.pid" 2>/dev/null)" 2>/dev/null || true
  # Everything but the lock, which a run starting right now may already be waiting on.
  find "$1" -mindepth 1 ! -name lock -delete || true
}

# credential_proxy_release <dir>: this run is done with the proxy in <dir> (an exit hook).
credential_proxy_release() {
  local fd
  exec {fd}>"$1/lock"
  flock "$fd"
  rm -f "$1/users/$$"
  credential_proxy_reap "$1"
  exec {fd}>&-
}

# ${VAR} in a containerEnv value is expanded from run.sh's environment, so a non-secret setting the
# host already has (a deployment name, an api version) need not be repeated. This DOES put that
# value in the container — naming a credential here defeats the proxy, so don't.
credential_proxy_expand() {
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

# credential_proxy_hand <sandbox|siblings> <instance> <dir> [sibling_pass]: what the routes for those
# containers (their .containers, both by default) hand them, through the pass_ helpers, or for
# siblings through sibling_pass so the sandbox never sees them. Each gets a socket directory of its
# own: a sandbox that could connect to a route meant for the demo alone would have that route's
# access too.
credential_proxy_hand() {
  local routes key value
  routes=$(jq -c --arg c "$1" 'map(select((.containers // "both") | . == $c or . == "both"))' "$3/routes.json")
  [ "$(jq length <<<"$routes")" != 0 ] || return 0
  # Read-only: the directory is shared by the project's running sandboxes, and one that could swap
  # a socket there for its own would sit between the others and the proxy. Connecting needs no
  # write. The routes file in it (proxy.py's) tells the forwarder which port is which socket.
  ${4:-} pass_mount "$3/sockets/$1" "$CREDENTIAL_PROXY_MOUNT/$2" ro
  # Each route declares the env the container should see: endpoints pointed at loopback, and
  # placeholder credentials for SDKs that insist on one. The real values never leave this host.
  while IFS=$'\t' read -r key value; do
    ${4:-} pass_value "$key" "$(credential_proxy_expand "$value")"
  done < <(jq -r '.[] | (.containerEnv // {}) | to_entries[] | "\(.key)\t\(.value)"' <<<"$routes")
  # credentialEnv: the variables an SDK insists on holding a key in. The proxy adds the real one,
  # so the container only ever gets a fixed placeholder — nothing to configure, nothing to leak.
  while read -r key; do
    ${4:-} pass_value "$key" "$CREDENTIAL_PROXY_PLACEHOLDER"
  done < <(jq -r '.[] | (.credentialEnv // [])[]' <<<"$routes")
}

# credential_proxy_serve <instance> <routes-json>: see the top of this file. Sets CREDENTIAL_PROXY_DIR
# to the proxy's directory (its routes.json, proxy.log, users/).
credential_proxy_serve() {
  local instance=$1 routes=$2 who=${SPEC_OWNER:-?} key dir other fd pid missing path
  [[ $instance =~ ^[a-z0-9][a-z0-9-]*$ ]] || die "$who: '$instance' is not a credential proxy's name (lowercase letters, digits and '-')."
  jq -e 'type == "array" and length > 0 and all(type == "object")' <<<"$routes" >/dev/null 2>&1 \
    || die "$who: credential_proxy_serve takes a non-empty JSON array of routes."
  # Siblings take a plugin's routes through sibling_pass, which an agent's host stage has not.
  if [ "$SPEC_OWNER_SIBLINGS" != yes ] && jq -e 'any(.[]; (.containers // "both") != "sandbox")' <<<"$routes" >/dev/null; then
    die "$who: only a plugin's routes reach the run's other containers: give each of '$instance' \"containers\": \"sandbox\"."
  fi

  # A route's auth.credential names an entry of your authentications, which the proxy reads itself:
  # no key ever passes through run.sh's environment, one stray pass_env away from the container.
  local args=()
  [ -z "${SANDBOX_AUTH_FILE:-}" ] || args=(--auth-file "$SANDBOX_AUTH_FILE")

  key=$(printf '%s\n' "$instance" "${HOST_CWD:-${REPO_URL:-}}" "${SANDBOX_AUTH_FILE:-}" "$routes" | sha256sum | cut -c1-12)
  dir="${TMPDIR:-/tmp}/credential-proxy-$(id -u)-$key"
  mkdir -p -m 755 "$dir"
  [ -O "$dir" ] && [ ! -L "$dir" ] || die "$instance: '$dir' is not yours; remove it and run again."

  # A killed run under another config (an edited route, a different checkout) leaves its proxy
  # orphaned in a dir no later run of that key visits. Sweep them all; a dir whose lock is busy
  # belongs to a run starting or exiting right now, which settles it itself.
  for other in "${TMPDIR:-/tmp}/credential-proxy-$(id -u)-"*/; do
    other=${other%/}
    [ "$other" != "$dir" ] && [ -O "$other" ] && [ ! -L "$other" ] || continue
    exec {fd}>"$other/lock"
    flock -n "$fd" && credential_proxy_reap "$other"
    exec {fd}>&-
  done

  exec {fd}>"$dir/lock"
  flock "$fd"
  credential_proxy_prune "$dir"
  pid=$(cat "$dir/proxy.pid" 2>/dev/null || true)
  if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
    echo "♻️  $instance: sharing the proxy of this project's other running sandbox(es)"
  else
    mkdir -p -m 755 "$dir/sockets"  # proxy.py makes sandbox/ and siblings/ in it
    # proxy.py takes a file; keep the routes out of the process table. The proxy logs a line per
    # request; run.sh shares its terminal with the agent's TUI, so that goes to a file.
    printf '%s' "$routes" >"$dir/routes.json"
    "$CREDENTIAL_PROXY_PY" ${args[@]+"${args[@]}"} "$dir/routes.json" "$dir/sockets" \
      </dev/null >"$dir/proxy.log" 2>&1 {fd}>&- &
    pid=$!
    echo "$pid" >"$dir/proxy.pid"
  fi
  mkdir -p -m 700 "$dir/users"
  : >"$dir/users/$$"  # one file per run.sh using the proxy, named after its pid
  # The exit hooks fire once the container is gone.
  on_exit "credential_proxy_release $(printf '%q' "$dir")"
  flock -u "$fd"
  exec {fd}>&-

  # Wait for every socket rather than racing the container.
  for _ in $(seq 1 50); do
    missing=0
    while read -r path; do
      [ -S "$dir/sockets/$path" ] || missing=1
    done < <(jq -r '.[] | .name as $n | (if (.containers // "both") == "both" then "sandbox", "siblings"
                                        else .containers end) | "\(.)/\($n).sock"' "$dir/routes.json")
    [ "$missing" = 0 ] && break
    kill -0 "$pid" 2>/dev/null \
      || die "$instance: the proxy exited during startup."$'\n'"$(cat "$dir/proxy.log")"
    sleep 0.1
  done
  [ "${missing:-1}" = 0 ] \
    || die "$instance: sockets did not appear in $dir/sockets."$'\n'"$(cat "$dir/proxy.log")"
  CREDENTIAL_PROXY_DIR=$dir

  credential_proxy_hand sandbox "$instance" "$dir"
  if [ "$SPEC_OWNER_SIBLINGS" = yes ]; then
    # Siblings (dev-server's demo) take their own routes, not a copy of the sandbox's.
    sibling_pass
    credential_proxy_hand siblings "$instance" "$dir" sibling_pass
  fi

  echo "🔒 $instance: $(jq -r '[.[] | .name + (if (.containers // "both") == "both" then "" else " (\(.containers))" end)]
    | join(", ")' "$dir/routes.json") proxied from the host"
}
