# shellcheck shell=sh
# Layer 3, the credential proxy service, container side. Sourced by the agent interface (node)
# before the agent's and the plugins' stages, and by a container beside the sandbox (dev-server's
# demo): bridges each socket the host proxy (../host/credential-proxy.sh) mounted at
# /run/credential-proxy/<instance> to its loopback port, so ordinary HTTP clients reach it
# (forward.py). No secret here: the credential lives in the host proxy on the far side, which alone
# decides what a route may reach.
#
# Which port is which socket is the routes file proxy.py wrote beside them ("<port> <name> <brief>"
# a line), in the read-only mount.
#
# credential_proxy_forward leaves in CREDENTIAL_PROXY_BRIEFING what an agent should be told of the
# routes (empty when there is none to tell of): whoever sourced this hands it to the agent.

# shellcheck source=src/common/container/output.sh
. "${SANDBOX_LIB:-/usr/local/lib/sandbox}/common/container/output.sh"  # warn and die (LOG-40)

credential_proxy_forward() {
  _cp_root=${CREDENTIAL_PROXY_ROOT:-/run/credential-proxy}
  _cp_routes="" _cp_brief=""
  for _cp_dir in "$_cp_root"/*; do
    [ -f "$_cp_dir/routes" ] || continue
    while read -r _cp_port _cp_name _cp_show; do
      [ -n "$_cp_name" ] || continue
      _cp_sock="$_cp_dir/$_cp_name.sock"
      if [ ! -S "$_cp_sock" ]; then
        warn "credential proxy: $_cp_sock is missing, skipping $_cp_name"
        continue
      fi
      _cp_routes="$_cp_routes $_cp_port=$_cp_sock"
      [ "$_cp_show" = 0 ] || _cp_brief="$_cp_brief $_cp_name:$_cp_port"
      echo "🔌 credential-proxy: 127.0.0.1:$_cp_port → $_cp_name"
    done <"$_cp_dir/routes"
  done
  # Logged, not inherited: the agent's TUI owns the terminal, and a stray connection error written
  # to it would scribble over the screen. A port that cannot be bound fails the start (set -e).
  if [ -n "$_cp_routes" ]; then
    mkdir -p "$HOME/.cache"
    # shellcheck disable=SC2086  # one PORT=SOCKET argument per route
    "${CREDENTIAL_PROXY_FORWARD:-${SANDBOX_LIB:-/usr/local/lib/sandbox}/services/credproxy/container/forward.py}" --log "$HOME/.cache/credential-proxy.log" $_cp_routes
  fi

  # What to tell the agent: what it has and — just as important — what it does not, so it does not
  # waste a turn hunting for an API key that was deliberately left on the host. A route of the
  # agent's own (its model's API) says brief 0: it is not the agent's to call.
  CREDENTIAL_PROXY_BRIEFING=""
  if [ -n "$_cp_brief" ]; then
    CREDENTIAL_PROXY_BRIEFING=$(
      printf '\n## Proxied upstreams\n\n'
      printf 'Some APIs are reached through a credential-injecting proxy running outside this container:\n\n'
      for _cp_entry in $_cp_brief; do
        printf -- '- `%s` at http://127.0.0.1:%s\n' "${_cp_entry%%:*}" "${_cp_entry##*:}"
      done
      printf '\nThe proxy adds the real credentials to every request, so the environment holds only '
      printf 'placeholder keys — do not try to find, reconstruct, or replace them, and do not bypass '
      printf 'the proxy by calling the upstream directly. The 127.0.0.1 addresses above are the real '
      printf 'endpoints as far as this container is concerned: the proxy swaps them for the actual '
      printf 'upstream hostnames on the way out and swaps them back in every response, so treat them '
      printf 'as the canonical URLs and write them into code and config as-is. A route may relay only '
      printf 'an allowlisted set of methods and paths; anything it refuses comes back as a 403 from the '
      printf 'sandbox, not from the upstream.'
    )
  fi
  unset _cp_root _cp_routes _cp_brief _cp_dir _cp_port _cp_name _cp_show _cp_sock _cp_entry
}
