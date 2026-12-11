# shellcheck shell=bash
# Layer 4, the plugin interface, host side: the shell a plugin.py's host hooks are run from, and the
# helpers of it they call (api.py beside this file hands them on). Sourced by the driver interface's
# stage.sh (bash, on YOUR machine) after the sandbox service's spec.sh, whose helpers (die,
# pass_env, pass_mount, on_exit, …) a plugin.py's run calls as they are, and after the services
# (layer 3) a plugin may call.
#
# A plugin is a directory under plugins/ with a plugin.json manifest and optional lifecycle
# scripts, one per privilege stage:
#   plugin.py      its host side, in Python (plugins.py and api.py beside this file)
#   root-init.sh   sourced in the container as root: setup that needs root, not a boundary
#   agent-init.sh  sourced in the container as the unprivileged 'node' user
#
# Enablement is resolved ONCE, by plugins.py beside this file, and handed to the stages and the
# container as $ENABLED_PLUGINS, so neither re-reads the project's file for it. A plugin never
# calls another plugin or the agent: what it has for the agent goes through the agent service
# (src/services/agent), and what a container beside the sandbox takes from other plugins comes
# through plugin_siblings and plugin_spec below.

# shellcheck source=src/services/sandbox/host/spec.sh
. "$(dirname "${BASH_SOURCE[0]}")/../../../services/sandbox/host/spec.sh"
# shellcheck source=src/services/agent/host/agent-service.sh
. "$(dirname "${BASH_SOURCE[0]}")/../../../services/agent/host/agent-service.sh"
# shellcheck source=src/services/credentials/host/credentials.sh
. "$(dirname "${BASH_SOURCE[0]}")/../../../services/credentials/host/credentials.sh"
# shellcheck source=src/services/credproxy/host/credential-proxy.sh
. "$(dirname "${BASH_SOURCE[0]}")/../../../services/credproxy/host/credential-proxy.sh"
# shellcheck source=src/services/delegation/host/delegation.sh
. "$(dirname "${BASH_SOURCE[0]}")/../../../services/delegation/host/delegation.sh"

PLUGIN_ROOT="${PLUGIN_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)/plugins}"
# Space-separated, priority-ordered names of the plugins that run, as plugins.py resolved them.
ENABLED_PLUGINS="${ENABLED_PLUGINS:-}"

# Where every run's mirror of /workspace is on this machine (see workspace_mirror): no setting, the
# driver interface's (plugins.py's workspace_mirrors, which the view's checkout is made from too).
WORKSPACE_MIRRORS="${WORKSPACE_MIRRORS:?the driver interface hands the stages WORKSPACE_MIRRORS}"

# --- framework -----------------------------------------------------------------------------

# Each enabled plugin's host stage, in priority order (ENABLED_PLUGINS', ties by name): its
# plugin.py's on_start hooks, which stage.py runs in its process (api.py beside this file has them
# registered as "host:<plugin>"). They may validate its config and add to SANDBOX_SPEC; which
# entries each one added is the sandbox service's to keep (spec_owner), for plugin_spec. A plugin
# without a plugin.py hands nothing, but has its turn all the same: a sibling still takes its
# container stages (plugin_siblings).
plugins_host_stage() {
  local name
  for name in $ENABLED_PLUGINS; do
    spec_owner "$name" "Plugin '$name'"
    if [ -f "$PLUGIN_ROOT/$name/plugin.py" ]; then
      stage_callback "host:$name"
    fi
    spec_owner
  done
}

# --- the workspace mirror ------------------------------------------------------------------------

# workspace_mirror: mirror the container's /workspace into a directory on this machine, one per run
# under WORKSPACE_MIRRORS, for a plugin that needs it (to open it in an editor, to serve it from a
# container beside the sandbox), and say where in WORKSPACE_MIRROR. Made by the first plugin that
# calls it, the same mirror for every later one: the core's, so that no plugin needs another for it.
# It only supplies the storage: what fills /workspace is up to the plugins.
WORKSPACE_MIRROR=""
workspace_mirror() {
  [ -z "$WORKSPACE_MIRROR" ] || return 0
  # Named after the repo in the project's URL.
  local repo_name
  repo_name=$(basename "${REPO_URL:-repo}" .git)
  WORKSPACE_MIRROR="$WORKSPACE_MIRRORS/${repo_name##*:}-$RUN_DATE-$RUN_ID"
  # On --resume the date segment is the day the run was created, not today: reuse the directory
  # that already carries this RUN_ID rather than opening a second one for the same run.
  if [ "$RESUME" = 1 ]; then
    # `|| true`: the host stage runs under `set -euo pipefail`, so a no-match `ls` would abort the run.
    local existing
    existing=$(ls -d "$WORKSPACE_MIRRORS"/*-"$RUN_ID" 2>/dev/null | head -n 1) || true
    [ -n "$existing" ] && WORKSPACE_MIRROR="$existing"
  fi
  # A clone refuses a non-empty target, so the mirror has to start empty. Only reachable on
  # --resume: all that is lost is what the previous container never pushed, which a run without a
  # mirror loses anyway.
  if [ -n "$(ls -A "$WORKSPACE_MIRROR" 2>/dev/null)" ]; then
    echo "⚠️  Clearing $WORKSPACE_MIRROR so the run can populate /workspace from scratch."
    workspace_mirror_remove "${WORKSPACE_MIRROR:?}" || die "$WORKSPACE_MIRROR has to be empty for the run to start"
  fi
  mkdir -p "$WORKSPACE_MIRROR" || die "cannot create $WORKSPACE_MIRROR in $WORKSPACE_MIRRORS"
  WORKSPACE_MIRROR=$(cd "$WORKSPACE_MIRROR" && pwd)
  pass_mount "$WORKSPACE_MIRROR" /workspace
  echo "📂 /workspace is mirrored to $WORKSPACE_MIRROR on this machine"
  # Dropped once the container is gone (normal exit, failure or Ctrl-C alike), so mirrors don't pile
  # up on this machine: anything the agent did not push goes with it. Always: kept, they would grow
  # without limit, run after run (#86).
  on_exit "echo '🧹 Removing $WORKSPACE_MIRROR'; workspace_mirror_remove '${WORKSPACE_MIRROR:?}' || true"
}

# workspace_mirror_remove <dir>: delete a run's mirror. What the agent's own containers wrote into it
# (a database under a Docker daemon of the sandbox's own) belongs to a user of theirs, mapped by Sysbox
# to a uid that is not yours, so your `rm` cannot delete it: what is left is deleted by root in a
# throwaway container of the sandbox's image (no network, nothing else mounted), the directory by you.
workspace_mirror_remove() {
  local dir=$1
  rm -rf -- "$dir" 2>/dev/null && return 0
  # Any of the sandbox's images (each variant has its tag): a run's mirror means one was built.
  local image
  image=$(sandbox_docker image.list '{"reference": "claude-agent"}' 2>/dev/null | jq -r '.[0].id // empty') || true
  [ -z "$image" ] || sandbox_docker run "$(jq -n --arg image "$image" --arg dir "$dir" --arg name "sandbox-cleanup-$RUN_ID" \
    '{name: $name, image: $image, mounts: [{source: $dir, target: "/mirror"}], network: "none", user: "0",
      entrypoint: "find", command: ["/mirror", "-mindepth", "1", "-delete"], remove: true}')" >/dev/null 2>&1 || true
  rm -rf -- "$dir" 2>/dev/null && return 0
  echo "⚠️  could not remove everything in $dir (files owned by another user, from" \
    "the agent's containers); remove it with: sudo rm -rf '$dir'" >&2
  return 1
}

# A container of the run's own beside the sandbox (dev-server's demo container) may take what some
# plugins hand the sandbox, without either knowing the other: a plugin whose manifest says
# "sibling": true declares that what it hands the sandbox (or, through sibling_pass, siblings
# alone) and its container stages fit any such container (a proxy's sockets, certificates,
# Sysbox), and the sibling's owner may add others it was told to.

# plugin_siblings: the enabled plugins that declare "sibling": true and whose host stage ran already.
plugin_siblings() {
  local name
  for name in $ENABLED_PLUGINS; do
    spec_staged "$name" && jq -e '.sibling == true' "$PLUGIN_ROOT/$name/plugin.json" >/dev/null \
      && printf '%s\n' "$name"
  done
  return 0
}

# plugin_spec <plugin>...: what those plugins' host stages hand a sibling, into PLUGIN_SPEC: the
# entries they passed through sibling_pass, or, a plugin that never called it, those it added to
# SANDBOX_SPEC. Only a plugin whose host stage ran already (an enabled one of a lower priority).
plugin_spec() {
  local name
  for name in "$@"; do
    spec_staged "$name" \
      || die "$(_spec_who) wants what '$name' hands the sandbox, but '$name' is not enabled or comes after it."
  done
  spec_of "$@"
  PLUGIN_SPEC=(${SPEC_OF[@]+"${SPEC_OF[@]}"})
}
