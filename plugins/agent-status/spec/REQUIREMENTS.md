# Requirements of `plugins/agent-status`

What the agent-status plugin shall do. What holds of every plugin is in [the plugin interface's requirements](../../../src/interfaces/plugin/spec/REQUIREMENTS.md).

## Telling of a session's status

- **AST-07** The agent-status plugin shall declare the action `session.status` for drivers, which takes a session's project, run ID, status and address.
- **AST-03** When that action is asked for with the status `idle` or `question` and the project's settings have a `webhook`, the agent-status plugin shall send it a JSON `POST` with the project, the run ID, the status and the address, in the form that `webhookType` names: `generic` or `google-chat`.
- **AST-02** Where the agent's program can call a command on its events, the agent-status plugin shall tell the terminal that the session is attached to `working`, `question` or `idle` as its variable `agent_status`.
