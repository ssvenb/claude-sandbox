# Requirements of `plugins/agent-status`

What `plugins/agent-status` shall do. What holds of more than one component is in [the root's requirements](../../../spec/REQUIREMENTS.md).

## Plugins

### agent-status

- **AST-01** The agent-status plugin shall run only for an agent whose manifest has the feature `settings-hooks`, which the plugin names as its `requiredAgent` (PLG-08).
- **AST-02** Where the agent-status plugin is enabled, it shall tell the terminal `run.sh` runs in the agent's status as the iTerm2/WezTerm user variable `agent_status`: `working` once a prompt or a tool call other than a question starts, `question` while a question (`AskUserQuestion`, `ExitPlanMode`) or a permission prompt waits on the user, `idle` once the agent stops.
- **AST-06** If the agent-status plugin cannot tell the terminal the agent's status (no terminal, a failed write), then it shall print nothing and leave the agent undisturbed.
- **AST-03** Where `webhook` (a URL matching `https?://\S+`) is set, when a session the web UI runs turns idle (nothing left running in the background, as its dot shows) or waits on the user's answer, the agent-status plugin shall send the webhook a JSON POST with a link to the session, except for the idle its start-up ends in.
- **AST-04** Where `webhookType` is `generic` (the default), the webhook body shall be `{text, content, project, run_id, status, url}`, its `status` `idle` or `question`, and its `text` and `content` naming the project, the RUN_ID and the status, with the link.
- **AST-05** Where `webhookType` is `google-chat`, the webhook body shall be `{text}` alone.
