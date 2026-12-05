# shellcheck shell=bash
# Host stage: this run's delegation server (the delegation service's delegation_serve starts the
# driver that serves the contract, drivers/orchestrator, one per run) and its socket, read-only at
# /run/delegation in the container. The limits are the role's for the run's project group.

ORCHESTRATOR_MAX=$(plugin_config .maxSessions 3)
[[ $ORCHESTRATOR_MAX =~ ^[0-9]+$ ]] && [ "$ORCHESTRATOR_MAX" -ge 1 ] \
  || die "orchestrator: maxSessions is a number from 1 on (got: $ORCHESTRATOR_MAX)."
ORCHESTRATOR_ROLES=$(plugin_config_json .roles '[]' | jq -r 'if type == "array" then map(strings) | join(",") else error("roles is a list of role names") end') \
  || die "orchestrator: roles is a list of role names."
delegation_serve --max-sessions "$ORCHESTRATOR_MAX" --roles "$ORCHESTRATOR_ROLES"
echo "🎼 orchestrator: up to $ORCHESTRATOR_MAX sessions at once in the project group $SANDBOX_GROUP, as ${ORCHESTRATOR_ROLES:-any role but its own}"
