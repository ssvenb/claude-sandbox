# shellcheck shell=bash
# Layer 3, the credentials service, host side: short-lived credentials, minted on the HOST and
# refreshed for the life of the run. Sourced by the plugin and agent interfaces into the host
# stage's shell (bash, on YOUR machine), which lasts as long as the run.
#
# Whatever a credential is derived from — an App private key, your own cloud login — stays here:
# the container only ever sees the minted result, as a file under /run/credentials (a read-only
# mount of a directory only your user can reach on the host). A plugin's or an agent's host.sh
# registers its own:
#
#   github_auth_mint() { "$GITHUB_AUTH_DIR/mint.py"; }
#   register_credential github-token 2400 github_auth_mint
#
# The function prints the credential on stdout. It is first called once every host stage has run
# (credentials_start, which the first register_credential hands the sandbox service's after_host_stages), so
# that what every stage handed the sandbox is settled by then — and fails the run if it
# fails, then again every INTERVAL seconds in the background, replacing the file atomically. The
# deadline is wall-clock, checked every minute: sleep's clock stops while the host is suspended, so
# a single long sleep would outlive the credential after a suspend. A failed refresh is logged and
# retried a minute later, while the previous credential stays in place.
#
# In the container, read /run/credentials/<name> each time it is needed, or watch it for changes;
# a copy taken at boot goes stale after INTERVAL.

[ -z "${_SANDBOX_CREDENTIALS_SH:-}" ] || return 0
_SANDBOX_CREDENTIALS_SH=1
# shellcheck source=src/services/sandbox/host/spec.sh
. "$(dirname "${BASH_SOURCE[0]}")/../../../services/sandbox/host/spec.sh"

CREDENTIALS=()   # "<name> <interval> <function>"

# register_credential <name> <interval-seconds> <function>
register_credential() {
  local name=$1 interval=$2 func=$3
  local who=${SPEC_OWNER:-credentials}
  [[ $name =~ ^[a-z0-9][a-z0-9.-]*$ ]] \
    || die "$who: credential name '$name' must be lowercase letters, digits, '.' and '-'."
  [[ $interval =~ ^[0-9]+$ ]] && [ "$interval" -ge 60 ] \
    || die "$who: credential '$name' needs a refresh interval of at least 60 seconds."
  declare -F "$func" >/dev/null \
    || die "$who: credential '$name' names '$func', which is not a shell function."
  # Minted once every host stage has run, however many registered one.
  [ ${#CREDENTIALS[@]} -gt 0 ] || after_host_stages credentials_start
  CREDENTIALS+=("$name $interval $func")
}

# Mint one credential into place. A failure, or empty output, leaves the previous file untouched.
credential_mint() {
  local name=$1 func=$2
  local tmp="$CREDENTIALS_DIR/.$name.tmp"
  if ( umask 022; "$func" >"$tmp" ) && [ -s "$tmp" ]; then
    mv -f "$tmp" "$CREDENTIALS_DIR/$name"
  else
    rm -f "$tmp"
    return 1
  fi
}

# Stop writing before the directory goes.
credentials_stop() {
  [ -z "${CREDENTIALS_PID:-}" ] || kill "$CREDENTIALS_PID" 2>/dev/null || true
  rm -rf "$CREDENTIALS_ROOT"
}

# credentials_dir: the run's one directory of credentials, CREDENTIALS_DIR (its refresh log,
# CREDENTIALS_LOG), mounted at /run/credentials and removed once the run is over. Made by the first
# that asks: credentials_start, or a plugin.py's credentials (credentials.py beside this file).
credentials_dir() {
  [ -z "${CREDENTIALS_DIR:-}" ] || return 0
  # mktemp -d is 0700, so other users on this machine cannot reach the files inside.
  CREDENTIALS_ROOT=$(mktemp -d -t sandbox-credentials-XXXXXX)
  CREDENTIALS_DIR="$CREDENTIALS_ROOT/credentials"
  mkdir -m 755 "$CREDENTIALS_DIR"
  # Not run.sh's terminal: the agent's TUI shares it, and a line written there would scribble
  # over the screen.
  CREDENTIALS_LOG="$CREDENTIALS_ROOT/refresh.log"
  : >"$CREDENTIALS_LOG"
  on_exit credentials_stop
  pass_mount "$CREDENTIALS_DIR" /run/credentials ro
}

# Mint everything registered, start the refresher and mount the result. Called once, after every
# host stage (register_credential hands it to after_host_stages).
credentials_start() {
  local entry name interval func
  [ ${#CREDENTIALS[@]} -gt 0 ] || return 0
  credentials_dir

  for entry in "${CREDENTIALS[@]}"; do
    read -r name interval func <<<"$entry"
    credential_mint "$name" "$func" 2>"$CREDENTIALS_LOG" \
      || die "Could not mint credential '$name':"$'\n'"$(cat "$CREDENTIALS_LOG")"
    # Minted, but with something to say (e.g. permissions the GitHub App lacks): before the TUI starts.
    [ ! -s "$CREDENTIALS_LOG" ] || echo "⚠️  $(cat "$CREDENTIALS_LOG")" >&2
  done

  (
    declare -A next=()
    now=$(date +%s)
    for entry in "${CREDENTIALS[@]}"; do
      read -r name interval func <<<"$entry"
      next[$name]=$(( now + interval ))
    done
    while sleep 60; do
      # $$ is the stage's shell, which lives as long as the run: stop with it, even if it was
      # killed before its exit hooks could run.
      kill -0 $$ 2>/dev/null || exit 0
      now=$(date +%s)
      for entry in "${CREDENTIALS[@]}"; do
        read -r name interval func <<<"$entry"
        [ "$now" -ge "${next[$name]}" ] || continue
        if credential_mint "$name" "$func"; then
          next[$name]=$(( now + interval ))
          echo "$(date '+%F %T') refreshed $name"
        else
          echo "$(date '+%F %T') could not refresh $name; retrying in a minute"
        fi
      done
    done
  ) </dev/null >>"$CREDENTIALS_LOG" 2>&1 &
  CREDENTIALS_PID=$!

  echo "🔑 Credentials: $(printf '%s\n' "${CREDENTIALS[@]}" | cut -d' ' -f1 | paste -sd' ' -) (refresh log: $CREDENTIALS_LOG)"
}
