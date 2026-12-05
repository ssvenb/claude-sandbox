# shellcheck shell=bash
# Layer 3, the delegation service, host side: what a host stage is sourced with to give its run's
# agent the delegation contract (contract.py beside this file): a server of it on this machine,
# one per run, and its socket mounted read-only into the container at /run/delegation. The socket is
# the run's capability: only its container has it, and the server checks everything it is asked.
#
#   delegation_serve [ARG...]   starts the server for this run, with ARGs of the caller's (limits)
#
# What serves the contract is not this service's to know: the driver interface hands every stage
# its command ($SANDBOX_DELEGATION_SERVER, a JSON argv: the driver that declares it serves
# "delegation"), and the server takes --socket, --run-id, --group, --role and --owner-pid, then ARGs.
# It ends with the run (the exit hooks), or by itself once the run's stage is gone.

if [ -z "${_SANDBOX_DELEGATION_SH:-}" ]; then
_SANDBOX_DELEGATION_SH=1

DELEGATION_PID="" DELEGATION_DIR=""

delegation_serve() {
  [ -n "${SANDBOX_DELEGATION_SERVER:-}" ] \
    || die "$(_spec_who): nothing on this machine serves the delegation contract (no driver declares it)."
  [ -n "${SANDBOX_GROUP:-}" ] || die "$(_spec_who): the run has no project group to delegate in."
  [ -z "$DELEGATION_PID" ] || die "$(_spec_who): the delegation server of this run is started already."
  local root sock cmd=() _ pid
  # One directory per run, in one of yours that no one else can enter; a socket's path is short.
  root="${TMPDIR:-/tmp}/delegation-$(id -u)"
  mkdir -p -m 700 "$root"
  [ -O "$root" ] && [ ! -L "$root" ] || die "delegation: '$root' is not yours; remove it and run again."
  chmod 700 "$root"
  DELEGATION_DIR=$root/$RUN_ID
  mkdir -p -m 700 "$DELEGATION_DIR/sandbox"
  sock=$DELEGATION_DIR/sandbox/sessions.sock
  # A server of this run still going (its run killed, the run resumed) makes way.
  if pid=$(cat "$DELEGATION_DIR/server.pid" 2>/dev/null) && kill -0 "$pid" 2>/dev/null; then
    kill "$pid" 2>/dev/null || true
    for _ in $(seq 1 100); do kill -0 "$pid" 2>/dev/null || break; sleep 0.1; done
  fi
  rm -f "$sock"
  mapfile -t cmd < <(jq -r '.[]' <<<"$SANDBOX_DELEGATION_SERVER")
  [ ${#cmd[@]} -gt 0 ] || die "delegation: SANDBOX_DELEGATION_SERVER is no command."
  # Its log goes to a file: a run in a terminal shares it with the agent's TUI.
  "${cmd[@]}" --socket "$sock" --run-id "$RUN_ID" --group "$SANDBOX_GROUP" --role "${SANDBOX_ROLE:-}" --owner-pid "$$" "$@" \
    </dev/null >>"$DELEGATION_DIR/server.log" 2>&1 &
  DELEGATION_PID=$!
  echo "$DELEGATION_PID" >"$DELEGATION_DIR/server.pid"
  on_exit delegation_stop
  for _ in $(seq 1 300); do
    [ -S "$sock" ] && break
    kill -0 "$DELEGATION_PID" 2>/dev/null || die "delegation: the server exited as it started."$'\n'"$(cat "$DELEGATION_DIR/server.log")"
    sleep 0.1
  done
  [ -S "$sock" ] || die "delegation: the server's socket did not appear."$'\n'"$(cat "$DELEGATION_DIR/server.log")"
  # Read-only: connecting to a socket needs no write.
  pass_mount "$DELEGATION_DIR/sandbox" /run/delegation ro
}

# The run is over: its server goes, and its directory with it. The sessions it started run on.
delegation_stop() {
  [ -n "$DELEGATION_PID" ] || return 0
  kill "$DELEGATION_PID" 2>/dev/null || true
  for _ in $(seq 1 100); do kill -0 "$DELEGATION_PID" 2>/dev/null || break; sleep 0.1; done
  rm -rf "$DELEGATION_DIR"
  DELEGATION_PID=""
}

fi
