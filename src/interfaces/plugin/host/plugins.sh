# shellcheck shell=bash
# Layer 4, the plugin interface, host side: what a plugin's host.sh and web.sh are sourced with,
# and what sources them. Sourced by the driver interface's stage.sh (bash, on YOUR machine) after
# the sandbox service's spec.sh, whose helpers (die, pass_env, pass_mount, on_exit, …) a host.sh uses as they
# are, and after the services (layer 3) a plugin may call.
#
# A plugin is a directory under plugins/ with a plugin.json manifest and optional lifecycle
# scripts, one per privilege stage:
#   plugin.py      its host side in Python (plugins.py and api.py beside this file), or else:
#   host.sh        sourced here, on the host — validates config, adds to SANDBOX_SPEC
#   web.sh         sourced here, on the host, for a driver that shows the project (the web UI)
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
# shellcheck source=src/interfaces/plugin/host/config.sh
. "$(dirname "${BASH_SOURCE[0]}")/config.sh"

PLUGIN_ROOT="${PLUGIN_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)/plugins}"
# Space-separated, priority-ordered names of the plugins that run, as plugins.py resolved them.
ENABLED_PLUGINS="${ENABLED_PLUGINS:-}"

# --- helpers available to plugin web.sh scripts --------------------------------------------
#
# The web UI knows nothing about any plugin: it draws what the enabled plugins of a project
# describe here, and the page code they bring themselves (web_command, web_server). WEB_JSON is one
# plugin's part of that description (its web.sh is sourced alone, in a shell of its own:
# plugins_web_source), which the polling service composes with the others' (its compose.py) into
# the project's view.

# Where every run's mirror of /workspace is on this machine (see workspace_mirror): no setting, the
# driver interface's (plugins.py's workspace_mirrors, which the view's checkout is made from too).
WORKSPACE_MIRRORS="${WORKSPACE_MIRRORS:?the driver interface hands the stages WORKSPACE_MIRRORS}"
# The plugin's part; `filters` its tie and map filters, recorded for the composer (web_tie_items).
WEB_JSON='{"lists":[],"notes":[],"session_items":[],"run_items":[],"live":[],"commands":{},"servers":{},"filters":[]}'

# The page has two places for what a plugin shows: a section of the project's band (web_list),
# and a session's own row (web_session_item, web_run_items,
# web_tie_items). An item is {title, url} plus optional `ref` (a short id shown first, "#12"),
# `note` ("Draft"), `status` ("ok", "fail" or "pending", e.g. a pull request's CI; "done",
# e.g. a merged one) with its `status_text`, `icon` (one the page draws before the ref: "vm"), and anything a later plugin may want to read, such as the `branch` of a pull
# request. On a session's row it is a button opening `url` in a tab of its own, showing its status
# mark and `ref`.
#
# `on_delete` ({ask, action, arg}) offers to tidy an item up when its run's session is deleted:
# the page asks `ask` (a yes/no question, "Close pull request #12?"), and only on a yes runs
# the polling service's action (the driver interface's `views.py job action`), which sources the listing plugin's web.sh with
# WEB_ACTION and WEB_ACTION_ARG set (see plugins_web_action). The listing helpers stamp the
# plugin's name into it.

# _web_items <json-array>: the items, each `on_delete` stamped with the plugin that listed it.
_web_items() {
  jq -c --arg plugin "${PLUGIN_NAME:-}" 'map(if .on_delete then .on_delete.plugin = $plugin else . end)' <<<"$1"
}

# web_list <title> <json-array>: a section of links on the project's band. `start` ({label, task, role?})
# puts a button on an item that starts a session with `task` as the agent's first message, as
# `role` where it names one (else the page asks for one).
web_list() {
  WEB_JSON=$(jq -c --arg title "$1" --argjson items "$(_web_items "$2")" \
    '.lists += [{title: $title, items: $items}]' <<<"$WEB_JSON")
}

# web_run_items <json-array>: items that show only for a run: once a later plugin ties one to a
# run (web_tie_items), on the row of that run's session while the page lists one. With no session
# of the run listed, an item naming a `section` ("Pull requests": a run's open one) shows under
# that title on the project's panel, with a Resume button; any other, nowhere. Never untied.
web_run_items() {
  WEB_JSON=$(jq -c --argjson items "$(_web_items "$1")" '.run_items += $items' <<<"$WEB_JSON")
}

# web_session_item <run_id> <json-item>: an element on that run's session row, shown while the
# page lists a session of the run.
web_session_item() {
  WEB_JSON=$(jq -c --arg run_id "$1" --argjson item "$(_web_items "[$2]")" \
    '.session_items += [$item[0] + {run_id: $run_id}]' <<<"$WEB_JSON")
}

# web_live_items <file>: a JSON array of items, each with its `run_id`, that the web server re-reads
# on every poll of the page and puts on the row of that run's running session — for what comes and
# goes within seconds (a port a session's server publishes), where waiting for the project to be
# described again would not do. A `url` may say `{host}` for the name the page was opened by (`{hostport}`: with its port). The
# file need not exist yet.
web_live_items() { WEB_JSON=$(jq -c --arg file "$1" '.live += [$file]' <<<"$WEB_JSON"); }

# web_poll <seconds>: has the web server describe the project again at least this often, with or
# without a page open — for what a plugin watches (a pull request's CI) rather than merely shows.
# The shortest interval any plugin of the project asked for counts; the server allows no less
# than 10 seconds.
web_poll() {
  [[ $1 =~ ^[0-9]+$ ]] || die "Plugin '${PLUGIN_NAME:-?}': web_poll takes seconds, got '$1'."
  WEB_JSON=$(jq -c --argjson s "$1" '.poll = ([.poll // $s, $s] | min)' <<<"$WEB_JSON")
}

# web_on_status <command> [args…]: what the web server runs, on this machine, each time the status
# of one of the project's sessions changes as the page shows it (idle with background tasks running
# is working), with {project, run_id, session, url, status, before} as JSON on stdin: `url` is the
# session's page, `status` and `before` are starting, working, idle, question, or null once it ended.
web_on_status() {
  WEB_JSON=$(jq -c --arg plugin "$PLUGIN_NAME" '.on_status[$plugin] = $ARGS.positional' --args -- "$@" <<<"$WEB_JSON")
}

# web_branches <json-array>: branches of the project's remote, for the start box to put a session
# on: each {branch, date} (the name; its last commit's time, ISO 8601). A later plugin may tie each
# to a run (web_tie_items, which reads `.branch`).
web_branches() { WEB_JSON=$(jq -c --argjson b "$1" '.branches += $b' <<<"$WEB_JSON"); }

# web_branches_failed <text>: why the project's branches could not be listed (the start box says so).
web_branches_failed() { WEB_JSON=$(jq -c --arg why "$1" '.branches_error = $why' <<<"$WEB_JSON"); }

# web_note <text>: one line shown with the project, for what kept a plugin from listing anything.
web_note() { WEB_JSON=$(jq -c --arg note "$1" '.notes += [$note]' <<<"$WEB_JSON"); }

# web_map_items <jq-filter>: rewrite every item of the plugins of a lower priority. Recorded: the
# composer applies it once every plugin's part is in (PLG-30, PLG-31).
web_map_items() { WEB_JSON=$(jq -c --arg filter "$1" '.filters += [["map", $filter]]' <<<"$WEB_JSON"); }

# web_tie_items <jq-filter>: hand each item and branch of the plugins of a lower priority to the run
# the filter names for it (a RUN_ID; null or "" leaves the item where it is). A tied item of a
# section moves from it to its run's session row while the page lists a session of that run; with
# none, it stays in its section with a Resume button. A tied run item (web_run_items) shows on that
# row, or with no session listed under the `section` it names, if any. Recorded, as web_map_items.
web_tie_items() { WEB_JSON=$(jq -c --arg filter "$1" '.filters += [["tie", $filter]]' <<<"$WEB_JSON"); }

# web_action_done: in a web action (WEB_ACTION set), says the plugin did it. Without it the action
# failed, the first web_note saying why.
web_action_done() { WEB_ACTION_DONE=1; }

# A plugin draws its own part of the page in plugins/<name>/web/index.tsx (see web/src/plugins.ts),
# and asks the web server for what it needs through these two.

# web_command <name> <command> [args…]: what the web server runs in a run's checkout (its mirror: workspace_mirror)
# when the plugin's page code asks (GET /api/sessions/<id>/plugins/<plugin>/commands/<name>[?arg=<value>]),
# the page's arg in place of a last argument `{arg}`, which a command that takes one declares (one
# that does not is refused it): data the command must check, never take as a flag.
# The JSON it prints is the answer.
web_command() {
  WEB_JSON=$(jq -c --arg plugin "$PLUGIN_NAME" --arg name "$1" '.commands[$plugin][$name] = $ARGS.positional' \
    --args -- "${@:2}" <<<"$WEB_JSON")
}

# web_server <command> [args…]: an HTTP server of the plugin's for a run, which the web server starts
# on the first request under /plugins/<plugin>/<run id>/ and passes every such request to, behind its
# own guard. One for each run, named in WEB_RUN_ID. It listens on the unix socket WEB_SOCKET names,
# its paths under WEB_BASE. Once the run's last session is deleted it is stopped, and the command is
# run once more with WEB_DELETE=1 (and WEB_RUN_ID), to remove whatever it kept for the run.
web_server() {
  WEB_JSON=$(jq -c --arg plugin "$PLUGIN_NAME" '.servers[$plugin] = $ARGS.positional' --args -- "$@" <<<"$WEB_JSON")
}

# --- framework -----------------------------------------------------------------------------

# Each enabled plugin's host stage, in priority order (ENABLED_PLUGINS', ties by name), whichever
# the language: a plugin.py's on_start hooks, which stage.py runs in its process (api.py beside
# this file has them registered as "host:<plugin>"), or its host.sh, sourced here. Either may validate its
# config and add to SANDBOX_SPEC; which entries each one added is the sandbox service's to keep
# (spec_owner), for plugin_spec. A plugin never has both (plugins.py refuses it).
plugins_host_stage() {
  # A name no host.sh uses: they are sourced into this function, and may set any other.
  local _plugins_host_name
  for _plugins_host_name in $ENABLED_PLUGINS; do
    PLUGIN_NAME="$_plugins_host_name"
    PLUGIN_DIR="$PLUGIN_ROOT/$_plugins_host_name"
    spec_owner "$PLUGIN_NAME" "Plugin '$PLUGIN_NAME'"
    if [ -f "$PLUGIN_DIR/plugin.py" ]; then
      stage_callback "host:$PLUGIN_NAME"
    elif [ -f "$PLUGIN_DIR/host.sh" ]; then
      # shellcheck disable=SC1091  # path resolved at runtime
      . "$PLUGIN_DIR/host.sh"
    fi
    spec_owner
  done
  unset PLUGIN_NAME PLUGIN_DIR
}

# --- the workspace mirror ------------------------------------------------------------------------

# workspace_mirror: mirror the container's /workspace into a directory on this machine, one per run
# under WORKSPACE_MIRRORS, for a host.sh that needs it (to open it in an editor, to serve it from a
# container beside the sandbox), and say where in WORKSPACE_MIRROR. Made by the first host.sh that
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
      || die "Plugin '${PLUGIN_NAME:-?}' wants what '$name' hands the sandbox, but '$name' is not enabled or comes after it."
  done
  spec_of "$@"
  PLUGIN_SPEC=(${SPEC_OF[@]+"${SPEC_OF[@]}"})
}

# plugins_web_source <plugin>: sources that enabled plugin's web.sh, alone, so it describes its part
# of the page in WEB_JSON: a source of its own, whose part the driver interface composes with the
# other plugins' (their order, ties and maps are the composer's).
plugins_web_source() {
  case " $ENABLED_PLUGINS " in
    *" $1 "*) ;;
    *) die "Plugin '$1' is not enabled for this project." ;;
  esac
  PLUGIN_NAME="$1"
  PLUGIN_DIR="$PLUGIN_ROOT/$1"
  [ -f "$PLUGIN_DIR/web.sh" ] || die "Plugin '$1' has no web.sh."
  # shellcheck disable=SC1091  # path resolved at runtime
  . "$PLUGIN_DIR/web.sh"
  unset PLUGIN_NAME PLUGIN_DIR
}

# plugins_web_action <plugin> <action> <arg>: what the page asked for when a session was deleted
# (an item's `on_delete`, after a yes): sources that plugin's web.sh alone, with WEB_ACTION and
# WEB_ACTION_ARG set, and fails unless it called web_action_done.
plugins_web_action() {
  case " $ENABLED_PLUGINS " in
    *" $1 "*) ;;
    *) die "Plugin '$1' is not enabled for this project." ;;
  esac
  PLUGIN_NAME="$1"
  PLUGIN_DIR="$PLUGIN_ROOT/$1"
  [ -f "$PLUGIN_DIR/web.sh" ] || die "Plugin '$1' has no web.sh."
  # shellcheck disable=SC2034  # read by the plugin's web.sh
  WEB_ACTION="$2" WEB_ACTION_ARG="$3" WEB_ACTION_DONE=0
  # shellcheck disable=SC1091  # path resolved at runtime
  . "$PLUGIN_DIR/web.sh" || true
  unset PLUGIN_NAME PLUGIN_DIR WEB_ACTION WEB_ACTION_ARG
  [ "$WEB_ACTION_DONE" = 1 ] ||
    die "$(jq -r '.notes[0] // empty' <<<"$WEB_JSON" | grep . || echo "$1 did not do '$2'")"
}
