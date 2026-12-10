# shellcheck shell=bash
# Host stage: this run's socket, which the delegation service's delegation_serve asks the user's
# orchestrator service for (it runs on its own: claude-sandbox-orchestrator.service), read-only at
# /run/delegation in the container. The limits are the role's for the run's project group.

ORCHESTRATOR_MAX=$(plugin_config .maxSessions 3)
[[ $ORCHESTRATOR_MAX =~ ^[0-9]+$ ]] && [ "$ORCHESTRATOR_MAX" -ge 1 ] \
  || die "orchestrator: maxSessions is a number from 1 on (got: $ORCHESTRATOR_MAX)."
ORCHESTRATOR_ROLES=$(plugin_config_json .roles '[]' | jq -r 'if type == "array" then map(strings) | join(",") else error("roles is a list of role names") end') \
  || die "orchestrator: roles is a list of role names."
# What serves it is the orchestrator driver's unit (drivers/orchestrator/driver.json): how to start it,
# where it does not answer (ORC-63).
delegation_serve --max-sessions "$ORCHESTRATOR_MAX" --roles "$ORCHESTRATOR_ROLES" \
  --how-to-start "start it: install.sh registers it as the systemd user service claude-sandbox-orchestrator; without a systemd user session, sudo ./install-host.sh --user NAME --checkout DIR as a system service"
echo "🎼 orchestrator: up to $ORCHESTRATOR_MAX sessions at once in the project group $SANDBOX_GROUP, as ${ORCHESTRATOR_ROLES:-any role but its own}"
