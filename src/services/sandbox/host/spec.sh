# shellcheck shell=bash
# Layer 3, the sandbox service, host side: its stage helpers, what a host stage is sourced with to
# hand the sandbox something. A host stage is one bash on YOUR machine (stage.py holds it) that
# lives as long as the run does. Nothing here knows a plugin, an agent or another service: they
# call these helpers, and whoever sources them (the plugin and agent interfaces) says who is adding
# (spec_owner). This file is all of the sandbox service they may use (tests/test_architecture.py).
#
#   pass_env, pass_value, pass_mount, pass_feature, pass_port   what the sandbox's container gets
#   pass_build_arg                                              what its image is built with
#   sibling_pass                                                the same, for a container beside it
#   spec_owner, spec_of                                         whose entries are whose
#   sandbox_docker                                              the host's Docker (through the broker)
#   after_host_stages, on_exit                                  later in the run, and once it is over
#   stage_report_spec, stage_reported, stage_serve              what the stage tells stage.py, and
#   stage_callback                                              what it asks of it: a plugin.py's hooks

# Sourced once: every library that needs these helpers sources this file itself, and a second
# sourcing would empty what was handed so far.
[ -z "${_SANDBOX_SPEC_SH:-}" ] || return 0
_SANDBOX_SPEC_SH=1

# What the stages hand the sandbox (#156): typed entries, which become the fields of the broker's
# sandbox.create (sandbox_docker.py's spec()), never `docker run` flags:
#   env:NAME=VALUE   mount:ro|rw:TARGET:SOURCE   feature:NAME   port:CONTAINER:HOST_PORT:HOST_IP
SANDBOX_SPEC=()
# Every --build-arg the stages want on the `docker build` command line.
BUILD_ARGS=()

die() { echo "❌ $*" >&2; exit 1; }

# --- whose entries are whose -----------------------------------------------------------------

# spec_owner <key> <label> [siblings]: from here on, what is handed is <key>'s, and a refusal names
# <label> ("Plugin 'netbird'"). `siblings` (yes by default) says whether it may hand a container
# beside the sandbox anything (sibling_pass). Without arguments: nobody's.
SPEC_OWNER="" SPEC_OWNER_LABEL="" SPEC_OWNER_SIBLINGS=""
declare -A SPEC_FROM=() SPEC_TO=() SPEC_SIBLING_FROM=() SPEC_SIBLING_TO=() SPEC_SIBLING_OWN=()
SIBLING_SPEC=()
spec_owner() {
  if [ -n "$SPEC_OWNER" ]; then
    SPEC_TO[$SPEC_OWNER]=${#SANDBOX_SPEC[@]}
    SPEC_SIBLING_TO[$SPEC_OWNER]=${#SIBLING_SPEC[@]}
  fi
  SPEC_OWNER=${1:-} SPEC_OWNER_LABEL=${2:-} SPEC_OWNER_SIBLINGS=${3:-yes}
  [ -n "$SPEC_OWNER" ] || return 0
  SPEC_FROM[$SPEC_OWNER]=${#SANDBOX_SPEC[@]}
  SPEC_SIBLING_FROM[$SPEC_OWNER]=${#SIBLING_SPEC[@]}
}
_spec_who() { printf '%s' "${SPEC_OWNER_LABEL:-A host stage}"; }

# spec_staged <key>: whether <key>'s stage ran already.
spec_staged() { [ -n "${SPEC_TO[$1]:-}" ]; }

# spec_of <key>...: what those owners hand a container beside the sandbox, into SPEC_OF: the
# entries each passed through sibling_pass, or, one that never called it, those it handed the
# sandbox. Only owners whose stage ran already (spec_staged).
spec_of() {
  local key
  SPEC_OF=()
  for key in "$@"; do
    spec_staged "$key" || die "'$key' handed the sandbox nothing yet: its stage has not run."
    if [ -n "${SPEC_SIBLING_OWN[$key]:-}" ]; then
      SPEC_OF+=(${SIBLING_SPEC[@]+"${SIBLING_SPEC[@]:${SPEC_SIBLING_FROM[$key]}:$((SPEC_SIBLING_TO[$key] - SPEC_SIBLING_FROM[$key]))}"})
    else
      SPEC_OF+=(${SANDBOX_SPEC[@]+"${SANDBOX_SPEC[@]:${SPEC_FROM[$key]}:$((SPEC_TO[$key] - SPEC_FROM[$key]))}"})
    fi
  done
}

# --- what the sandbox gets -------------------------------------------------------------------

# Forward host env vars into the container, skipping any that are unset or empty.
pass_env() {
  local var
  for var in "$@"; do
    [ -n "${!var:-}" ] && SANDBOX_SPEC+=("env:$var=${!var}")
  done
  return 0
}

# Forward a computed value the host has but the environment doesn't (e.g. a file's contents).
pass_value() { SANDBOX_SPEC+=("env:$1=$2"); }

# pass_feature <name>: what the container may do beyond the ordinary, from a closed list (the
# broker's sandbox_api.FEATURES): tun (a tun device and NET_ADMIN: netbird's WireGuard), net_admin,
# kvm (/dev/kvm), sysbox (the Sysbox runtime: a Docker daemon of its own).
pass_feature() {
  case "$1" in
    tun|net_admin|kvm|sysbox) SANDBOX_SPEC+=("feature:$1") ;;
    *) die "$(_spec_who) wants the feature '$1': there are tun, net_admin, kvm and sysbox." ;;
  esac
}

# pass_port <container-port> [host-port] [host-ip]: published on this machine (host-ip 127.0.0.1 by
# default; no host-port: one Docker picks; one of 1024 and above).
pass_port() {
  [[ $1 =~ ^[0-9]+$ && ${2:-0} =~ ^[0-9]+$ ]] || die "$(_spec_who): pass_port takes port numbers, got '$*'."
  SANDBOX_SPEC+=("port:$1:${2:-}:${3:-127.0.0.1}")
}

# Hand the image build a value (it must match an ARG in the Dockerfile). Build args land in the
# image history, so never a secret.
pass_build_arg() { BUILD_ARGS+=(--build-arg "$1=$2"); }

# pass_mount <host-path> <container-path> [ro|rw]: where the broker runs, the host path must be
# yours, under your home, /tmp, /var/tmp or /run/user/<uid>, with no symlink on the way.
pass_mount() {
  local host_path=$1 container_path=$2 mode=${3:-rw}
  [ -e "$host_path" ] || die "$(_spec_who) wants to mount '$host_path', which does not exist."
  case "$mode" in ro|rw) ;; *) die "$(_spec_who): pass_mount's mode is ro or rw, not '$mode'." ;; esac
  case "$container_path" in /*:*|[!/]*) die "$(_spec_who): '$container_path' is not an absolute path without ':'." ;; esac
  SANDBOX_SPEC+=("mount:$mode:$container_path:$host_path")
}

# sibling_pass <pass_helper> [ARG...]: hand a container of the run's own beside the sandbox (see
# spec_of) what the helper would have handed the sandbox, and the sandbox nothing. An owner that
# calls it hands siblings only what came through it, not a copy of its sandbox entries: what both
# should get, it passes twice. With no arguments: a sibling gets nothing from this owner but what
# it passes this way, possibly nothing at all.
sibling_pass() {
  [ -n "$SPEC_OWNER" ] && [ "$SPEC_OWNER_SIBLINGS" = yes ] || die "sibling_pass is for a plugin's host stage."
  SPEC_SIBLING_OWN[$SPEC_OWNER]=1
  [ $# -gt 0 ] || return 0
  case $1 in
    pass_env|pass_value|pass_mount|pass_feature|pass_port) ;;
    *) die "$(_spec_who): sibling_pass takes a pass_ helper (pass_env, pass_value, pass_mount, pass_feature, pass_port), not '$1'." ;;
  esac
  # The helpers add to SANDBOX_SPEC: point that at the siblings' entries while one runs.
  local sandbox=(${SANDBOX_SPEC[@]+"${SANDBOX_SPEC[@]}"})
  SANDBOX_SPEC=(${SIBLING_SPEC[@]+"${SIBLING_SPEC[@]}"})
  "$@"
  SIBLING_SPEC=(${SANDBOX_SPEC[@]+"${SANDBOX_SPEC[@]}"})
  SANDBOX_SPEC=(${sandbox[@]+"${sandbox[@]}"})
}

# --- the host's Docker -----------------------------------------------------------------------

# sandbox_docker OP [JSON|-]: the host's Docker, through the broker where there is one
# (sandbox_docker.py): an op's result as JSON, or its stream. `sandbox_docker run JSON` is
# sandbox.create then sandbox.start (attached, or with "detach": true printing the id);
# `sandbox_docker spec ENTRY...` makes SANDBOX_SPEC entries sandbox.create's fields. `-` reads the
# JSON (spec: the entries, NUL-separated) from stdin: whatever holds an env value (a secret) goes
# there, never as an argument, which every user on this machine can read (ps, /proc/<pid>/cmdline).
_SANDBOX_DOCKER="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../orchestration/host" && pwd)/sandbox_docker.py"
sandbox_docker() { python3 "$_SANDBOX_DOCKER" "$@"; }

# --- later in the run, and once it is over ---------------------------------------------------

# after_host_stages <function>: run it once every host stage is done, still before the container
# starts — for what needs a value a later stage sets. It may add to SANDBOX_SPEC too.
STAGE_AFTER_HOST=()
after_host_stages() {
  declare -F "$1" >/dev/null || die "$(_spec_who): after_host_stages names '$1', which is not a shell function."
  STAGE_AFTER_HOST+=("$1")
}
stage_run_after_host() {
  local fn
  for fn in ${STAGE_AFTER_HOST[@]+"${STAGE_AFTER_HOST[@]}"}; do "$fn"; done
}

# Cleanup a stage wants run once the container is gone (normal exit, failure or Ctrl-C). A plain
# `trap ... EXIT` would replace whatever an earlier stage registered, so collect them instead.
# Each runs once: whatever stops the run (stage.py's `finish`, a refusal, a signal) runs those left.
STAGE_EXIT_HOOKS=()
on_exit() { STAGE_EXIT_HOOKS+=("$1"); }
stage_run_exit_hooks() {
  # Once: a `finish` asked for while they run (a signal started them) waits for them instead.
  [ -z "${_STAGE_EXITING:-}" ] || return 0
  _STAGE_EXITING=1
  local _stage_exit_hook
  while [ ${#STAGE_EXIT_HOOKS[@]} -gt 0 ]; do
    _stage_exit_hook=${STAGE_EXIT_HOOKS[0]}
    STAGE_EXIT_HOOKS=("${STAGE_EXIT_HOOKS[@]:1}")
    eval "$_stage_exit_hook"
  done
  _STAGE_EXITED=1
}
trap stage_run_exit_hooks EXIT

# A signal that ends the run (the web UI's hang-up, Ctrl-C, TERM) runs the exit hooks too, which
# talk with stage.py: never with part of one of its records read, or what is left of it would be
# taken for the next (#332). Left to itself, bash acts on such a signal between any two bytes it
# reads; trapped, it waits for the end of the record (stage.py is sending the rest, or is gone),
# and then the stage dies of it. Not in POSIX mode (POSIXLY_CORRECT in the user's environment):
# there a trapped signal ends a `read`, and what it read of the record is lost all the same. So the
# stage leaves it, which unsets POSIXLY_CORRECT for what it runs too.
# A signal waits so for STAGE_SIGNAL_WAIT seconds at most (#339): stage.py writes a record in one
# go, so its rest lags by no more than the time a pipe takes to drain, a few milliseconds even under
# load; a rest that has not come by then never will (stage.py stopped writing it and waits for this
# side), and the signal acts. A few seconds: far longer than any lag, short enough for a hang-up or a
# Ctrl-C. The stage then takes stage.py for gone (_STAGE_CUT): what is left of the record is no one's.
set +o posix
STAGE_SIGNAL_WAIT=5
_STAGE_RECORD=""     # the first byte of a record of stage.py's, while the rest is still to come
_STAGE_SIGNAL=""     # a signal that came meanwhile
_STAGE_SIGNAL_AT=""  # when it came (EPOCHREALTIME, in microseconds)
_STAGE_CUT=""        # the stage gave up on a record's rest: it reads nothing more of stage.py's
_stage_signalled() {
  if [ -n "$_STAGE_RECORD" ]; then
    [ -n "$_STAGE_SIGNAL" ] || _STAGE_SIGNAL_AT=${EPOCHREALTIME//[!0-9]/}
    _STAGE_SIGNAL=$1
    return 0
  fi
  _STAGE_SIGNAL=""
  trap - "$1"
  kill -s "$1" $$
}
trap '_stage_signalled HUP' HUP
trap '_stage_signalled INT' INT
trap '_stage_signalled TERM' TERM

# --- what the stage tells stage.py, and what it asks of it --------------------------------------

# stage_report_spec: the sandbox's spec, the build args and the stage's exported environment.
stage_report_spec() {
  local report=${SANDBOX_STAGE_REPORT:?a stage is started by stage.py}
  { [ ${#SANDBOX_SPEC[@]} -eq 0 ] || printf '%s\0' "${SANDBOX_SPEC[@]}"; } >"$report/spec"
  { [ ${#BUILD_ARGS[@]} -eq 0 ] || printf '%s\0' "${BUILD_ARGS[@]}"; } >"$report/build"
  env -0 >"$report/env"
}

# The stage and stage.py talk in records: a count, then that many fields, each NUL-terminated
# (a value may hold anything but a NUL). stage.py writes on SANDBOX_STAGE_COMMAND_FD, the stage
# on SANDBOX_STAGE_REPORT_FD. What the stage started (a proxy, the credentials refresher) holds
# those too, so neither side waits for the other's end of file: stage.py watches the process.

# _stage_send <field>...: one record to stage.py. In a subshell: where stage.py is gone, it is that
# which dies of the broken pipe, not the stage, whose exit hooks still have to run.
_stage_send() {
  ( printf '%s\0' "$#" "$@" >&"${SANDBOX_STAGE_REPORT_FD:?a stage is started by stage.py}" ) 2>/dev/null
}

# _stage_receive: one record from stage.py, into STAGE_RECEIVED. Fails once stage.py is gone.
# Its first byte is read alone: once that is in, _STAGE_RECORD says a signal waits for the rest.
_stage_receive() {
  local _stage_fd=${SANDBOX_STAGE_COMMAND_FD:?a stage is started by stage.py} _stage_n _stage_i _stage_field
  _STAGE_RECORD=""
  [ -z "$_STAGE_CUT" ] || return 1
  IFS= read -r -n 1 -d '' -u "$_stage_fd" _STAGE_RECORD || { _stage_received; return 1; }
  _stage_field_of_record _stage_n || { _stage_received; return 1; }
  _stage_n=$_STAGE_RECORD$_stage_n
  [[ $_stage_n =~ ^[0-9]+$ ]] || { _stage_received; die "stage.py sent a record of '$_stage_n' fields."; }
  STAGE_RECEIVED=()
  for ((_stage_i = 0; _stage_i < _stage_n; _stage_i++)); do
    _stage_field_of_record _stage_field || { _stage_received; return 1; }
    STAGE_RECEIVED+=("$_stage_field")
  done
  _stage_received
}
# _stage_field_of_record <variable>: the next field of the record begun, read in slices of half a
# second (a timed-out `read` keeps what it read), so that a signal waiting for it is not kept
# beyond STAGE_SIGNAL_WAIT. Fails once stage.py is gone, or the signal waited long enough.
_stage_field_of_record() {
  local -n _stage_into=$1
  local _stage_part _stage_status
  _stage_into=""
  while :; do
    if [ -n "$_STAGE_SIGNAL" ] &&
      ((${EPOCHREALTIME//[!0-9]/} - _STAGE_SIGNAL_AT >= STAGE_SIGNAL_WAIT * 1000000)); then
      _STAGE_CUT=1
      return 1
    fi
    _stage_status=0
    IFS= read -r -d '' -t 0.5 -u "$_stage_fd" _stage_part || _stage_status=$?
    _stage_into+=$_stage_part
    [ "$_stage_status" -ne 0 ] || return 0
    [ "$_stage_status" -gt 128 ] || return 1  # not a timeout: stage.py is gone
  done
}
# _stage_received: the record is read (or stage.py is gone): a signal that came meanwhile acts now.
_stage_received() {
  _STAGE_RECORD=""
  [ -z "$_STAGE_SIGNAL" ] || _stage_signalled "$_STAGE_SIGNAL"
}

# stage_reported: says the stage is done (and, a run's host stage, its report complete).
stage_reported() { _stage_send ok; }

# stage_serve [<request>]: does what stage.py asks, a record at a time, in this shell (so what a
# plugin.py's hook hands the sandbox is in the one spec, as its owner's), until stage.py answers
# stage_callback's <request> (`return`) or is gone (STAGE_GONE=1). What it asks:
#   call <function> [arg...]       runs a helper (pass_value, workspace_mirror, …); answers `ok`
#   get <variable>                 answers `ok` and the variable's value (an array's elements)
#   out <function> [arg...]        answers `ok` and the lines the function prints (plugin_siblings);
#                                  where it refuses, the stage stops, as for `call`
#   finish                         runs the exit hooks; answers `ok`
#   return <request> ok|fail [text...]   the answer to stage_callback's <request>, into STAGE_RETURNED.
#                                  One to another request (stale: what a signal cut short) is dropped.
# It never fails itself, and nothing calls it where a failure is tested (`|| …`, `if`): that would
# switch `set -e` off for the helpers it runs. The local names are odd on purpose: a plugin's
# stage runs in here, and may set any other.
STAGE_GONE=""
stage_serve() {
  local _stage_serve_await=${1:-} _stage_serve_cmd _stage_serve_text _stage_serve_out
  while _stage_receive; do
    set -- "${STAGE_RECEIVED[@]}"
    _stage_serve_cmd=${1:-}
    [ $# -eq 0 ] || shift
    case $_stage_serve_cmd in
      return)
        if [ -n "$_stage_serve_await" ] && [ "${1:-}" = "$_stage_serve_await" ]; then
          shift
          STAGE_RETURNED=("$@")
          return 0
        fi
        ;;
      call)
        declare -F "${1:-}" >/dev/null || die "stage.py asked for '${1:-}', which is not a shell function."
        "$@"
        _stage_send ok
        ;;
      out)
        declare -F "${1:-}" >/dev/null || die "stage.py asked for '${1:-}', which is not a shell function."
        # In a subshell, with `set -e` (which a command substitution drops): a refusal there, or
        # any failure, fails the assignment, which stops the stage as it would for `call`. No
        # `|| …` here: that would switch `set -e` off in the subshell too.
        _stage_serve_text=$(set -e; "$@")
        _stage_serve_out=()
        [ -z "$_stage_serve_text" ] || mapfile -t _stage_serve_out <<<"$_stage_serve_text"
        _stage_send ok ${_stage_serve_out[@]+"${_stage_serve_out[@]}"}
        ;;
      get)
        [[ ${1:-} =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || die "stage.py asked for the variable '${1:-}'."
        local -n _stage_serve_var=$1
        _stage_send ok ${_stage_serve_var[@]+"${_stage_serve_var[@]}"}
        unset -n _stage_serve_var
        ;;
      finish)
        # Already running them (a signal started them): stage.py waits for the stage to end instead.
        [ -z "${_STAGE_EXITING:-}" ] || continue
        stage_run_exit_hooks
        _stage_send ok
        ;;
      *) die "stage.py asked for '$_stage_serve_cmd', which a stage does not do." ;;
    esac
  done
  STAGE_GONE=1
}

# stage_callback <id> [arg...]: has stage.py run the Python it registered as <id> (a plugin.py's
# host stage, a hook it registered), serving what that asks of this shell meanwhile, its answer
# in STAGE_RETURNED. Each request has a number of its own, which its answer carries. Where it
# failed, the stage stops with what it said, unless its exit hooks are running already (a signal,
# a refusal): those the others still need, so it is said and they go on. Where stage.py is gone,
# or let the stage go (finish) before it answered, the run is over: an exit hook has nothing to
# run, and the stage goes, its exit hooks run on the way.
STAGE_REQUESTS=0
stage_callback() {
  local _stage_request
  STAGE_RETURNED=()
  STAGE_REQUESTS=$((STAGE_REQUESTS + 1))
  _stage_request=$STAGE_REQUESTS
  [ -n "$STAGE_GONE" ] || _stage_send callback "$_stage_request" "$@" || STAGE_GONE=1
  [ -n "$STAGE_GONE" ] || stage_serve "$_stage_request"
  if [ -n "$STAGE_GONE" ]; then
    [ -n "${_STAGE_EXITING:-}" ] && [ -z "${_STAGE_EXITED:-}" ] && return 0
    exit 1
  fi
  [ "${STAGE_RETURNED[0]:-}" != ok ] || return 0
  if [ -n "${_STAGE_EXITING:-}" ] && [ -z "${_STAGE_EXITED:-}" ]; then
    echo "⚠️  ${STAGE_RETURNED[1]:-"$1 failed"}" >&2
    return 0
  fi
  die "${STAGE_RETURNED[1]:-"$1 failed"}"
}

# stage_callback_hook <after|exit> <id>: the Python stage.py registered as <id>, run later in the
# run (after_host_stages) or once it is over (on_exit), in the order every hook was registered in,
# whichever the language.
stage_callback_hook() {
  [[ ${2:-} =~ ^[0-9]+$ ]] || die "stage_callback_hook takes a callback's number, not '${2:-}'."
  case $1 in
    after)
      eval "_stage_callback_$2() { stage_callback $2; }"
      after_host_stages "_stage_callback_$2"
      ;;
    exit) on_exit "stage_callback $2" ;;
    *) die "stage_callback_hook: after or exit, not '$1'." ;;
  esac
}
