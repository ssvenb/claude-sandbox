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
#   stage_report, stage_reported, stage_hold                    what the stage tells stage.py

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
  [ -n "$SPEC_OWNER" ] && [ "$SPEC_OWNER_SIBLINGS" = yes ] || die "sibling_pass is for a plugin's host.sh."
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
STAGE_EXIT_HOOKS=()
on_exit() { STAGE_EXIT_HOOKS+=("$1"); }
stage_run_exit_hooks() {
  local hook
  for hook in ${STAGE_EXIT_HOOKS[@]+"${STAGE_EXIT_HOOKS[@]}"}; do eval "$hook"; done
}
trap stage_run_exit_hooks EXIT

# --- what the stage tells stage.py -----------------------------------------------------------

# stage_report_spec: the sandbox's spec, the build args and the stage's exported environment.
stage_report_spec() {
  local report=${SANDBOX_STAGE_REPORT:?a stage is started by stage.py}
  { [ ${#SANDBOX_SPEC[@]} -eq 0 ] || printf '%s\0' "${SANDBOX_SPEC[@]}"; } >"$report/spec"
  { [ ${#BUILD_ARGS[@]} -eq 0 ] || printf '%s\0' "${BUILD_ARGS[@]}"; } >"$report/build"
  env -0 >"$report/env"
}

# stage_report <name> <text>: a document of the stage's own, by its file name (web.json).
stage_report() { printf '%s' "$2" >"${SANDBOX_STAGE_REPORT:?a stage is started by stage.py}/$1"; }

# stage_reported: the report is complete. The pipe is not left to close by itself: what the stage
# started (a proxy, a credentials refresher) holds it open too.
stage_reported() {
  local fd=${SANDBOX_STAGE_REPORT_FD:?a stage is started by stage.py}
  echo 'done' >&"$fd"
  exec {fd}>&-
}

# stage_hold: wait until the run is over. The exit hooks (on_exit) fire then: stage.py closes our
# stdin once the container is gone, and so does its death, however it comes.
stage_hold() { read -r _ || true; }
