#!/bin/bash
# Layer 5, the driver interface, host side: the host stages of a run, as one bash, started by
# runs.py (through the sandbox service's stage.py) once it has resolved the project's settings, the agent and
# the plugins. It is what puts the layers together on YOUR machine: it sources the plugin and agent
# interfaces (layer 4, which bring the services with them, the sandbox service's stage helpers among them), and says which
# stages run, in which order. What they produced is reported to stage.py (spec.sh's stage_report).
#
#   stage.sh host                           the agent's home.sh, the plugins' host stages in priority order
#                                                (a host.sh, or a plugin.py's on_start hooks, which stage.py runs),
#                                                the agent's host.sh, what they left for after (after_host_stages);
#                                                then does what stage.py asks, and runs the exit hooks once the
#                                                run is over
#   stage.sh web <plugin>                   that plugin's web.sh, alone: its part of the page (WEB_JSON)
#   stage.sh web-action <plugin> <action> <arg>
#
# Its environment carries what runs.py resolved: RUN_ID, RUN_DATE, RESUME, AGENT,
# AGENT_DIR, ENABLED_PLUGINS, PLUGIN_ROOT, PROJECT_CONFIG_FILE, PROJECT_CONFIG_JSON, and the
# project's settings already applied.
set -euo pipefail
cd "$(dirname "$0")/../../../.."
: "${SANDBOX_STAGE_REPORT_FD:?stage.sh is started by run.sh}" "${SANDBOX_STAGE_COMMAND_FD:?stage.sh is started by run.sh}"
: "${SANDBOX_STAGE_REPORT:?stage.sh is started by run.sh}"

# shellcheck source=src/services/sandbox/host/spec.sh
. src/services/sandbox/host/spec.sh
# shellcheck source=src/interfaces/plugin/host/plugins.sh
. src/interfaces/plugin/host/plugins.sh
# shellcheck source=src/interfaces/agent/host/agents.sh
. src/interfaces/agent/host/agents.sh

# Context for the stages, not for what they start.
export -n SANDBOX_STAGE_REPORT_FD SANDBOX_STAGE_COMMAND_FD SANDBOX_STAGE_REPORT PROJECT_CONFIG_JSON AGENT_DIR ENABLED_PLUGINS RESUME \
  WORKSPACE_MIRRORS

case "${1:-}" in
  host)
    agent_home_stage
    plugins_host_stage
    agent_host_stage
    # What the stages asked to run once every host stage is done (the credentials' minting).
    stage_run_after_host
    stage_report_spec
    stage_reported
    # Until the run is over: what stage.py asks (its `finish` runs the exit hooks).
    stage_serve
    ;;
  web)
    [ $# -eq 2 ] || die "web needs a plugin."
    plugins_web_source "$2"
    stage_report web.json "$WEB_JSON"
    stage_reported
    ;;
  web-action)
    [ $# -eq 4 ] || die "web-action needs a plugin, an action and its argument."
    plugins_web_action "$2" "$3" "$4"
    stage_reported
    ;;
  *) die "stage.sh: unknown stage '${1:-}'" ;;
esac
