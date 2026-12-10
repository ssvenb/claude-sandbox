# shellcheck shell=bash
# Layer 3, the delegation service, host side: what a host stage is sourced with to give its run's
# agent the delegation contract (contract.py beside this file). What serves it is one long-running
# service of this user's, never started by a run: this asks it for a socket of the run's own, and
# mounts the directory holding it read-only into the container at /run/delegation. The socket is
# the run's capability: only its container has it, and the service checks everything it is asked.
#
#   delegation_serve [--max-sessions N] [--roles a,b] [--how-to-start TEXT]
#                     opens the run's socket, with the caller's limits; TEXT: what the run's refusal
#                     says to start the service, where it does not answer
#
# The sessions its agent starts run with the run's starter's environment: the snapshot the driver
# interface took before it added anything of the run ($SANDBOX_STARTER_ENV, a file). The socket is
# closed once the run is over (the exit hooks), or by the service once the run's stage is gone.

if [ -z "${_SANDBOX_DELEGATION_SH:-}" ]; then
_SANDBOX_DELEGATION_SH=1

_DELEGATION_CONTRACT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/contract.py"
DELEGATION_OPEN=""

delegation_serve() {
  [ -n "${SANDBOX_GROUP:-}" ] || die "$(_spec_who): the run has no project group to delegate in."
  [ -z "$DELEGATION_OPEN" ] || die "$(_spec_who): the run's delegation socket is open already."
  [ -r "${SANDBOX_STARTER_ENV:-}" ] || die "$(_spec_who): the run's starter environment is not there (SANDBOX_STARTER_ENV)."
  local max=3 roles="" start="" dir
  while [ $# -gt 0 ]; do
    case $1 in
      --max-sessions) max=${2:-}; shift 2 ;;
      --roles) roles=${2:-}; shift 2 ;;
      --how-to-start) start=${2:-}; shift 2 ;;
      *) die "$(_spec_who): delegation_serve takes --max-sessions, --roles and --how-to-start, not '$1'." ;;
    esac
  done
  dir=$(python3 "$_DELEGATION_CONTRACT" open --run-id "$RUN_ID" --group "$SANDBOX_GROUP" --role "${SANDBOX_ROLE:-}" \
          --owner-pid "$$" --max-sessions "$max" --roles "$roles" --env-file "$SANDBOX_STARTER_ENV" --how-to-start "$start" 2>&1) \
    || die "delegation: $dir"
  DELEGATION_OPEN=$RUN_ID
  on_exit delegation_close
  # Read-only: connecting to a socket needs no write.
  pass_mount "$dir" /run/delegation ro
}

# The run is over: its socket goes. The sessions it started run on.
delegation_close() {
  [ -n "$DELEGATION_OPEN" ] || return 0
  python3 "$_DELEGATION_CONTRACT" close --run-id "$DELEGATION_OPEN" >/dev/null 2>&1 || true
  DELEGATION_OPEN=""
}

fi
