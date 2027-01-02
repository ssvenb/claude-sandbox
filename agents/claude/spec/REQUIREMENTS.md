# Requirements of `agents/claude`

What the claude agent shall do. What holds of every agent is in [the agent interface's requirements](../../../src/interfaces/agent/spec/REQUIREMENTS.md).

## The agent

- **AGT-100** The claude agent shall run Claude Code (`@anthropic-ai/claude-code`, npm) with every tool approved (`--dangerously-skip-permissions`).
- **SET-60** When a run is created, the claude agent shall start Claude Code on the role's model, else on `claude-opus-5-5`, and at the role's effort, else at `medium`.
- **AGT-84** The claude agent shall give a run's conversation an ID made from its run ID alone, and go on with that conversation when the run is resumed, in a terminal and a chat alike.
- **SET-55** Where the profile sets `env`, Claude Code shall run with these variables; if one of them carries Claude Code's credentials or names where it sends them, then the run shall be refused, naming it.

## Login

- **AGT-06** The claude agent shall reach Anthropic's API by a secret route with the `claude-token` that the profile names, else with the login of the dashboard's sign-in; if there is neither, then the run shall be refused, saying how to get one.
- **AGT-97** The claude agent shall declare the authentication type `claude-token` with the field `token`, a secret, which `claude setup-token` gives.
- **AGT-10** The claude agent's route to `https://api.anthropic.com` shall let through `GET` and `POST` to `/v1/messages` and `/v1/models` alone.
- **AGT-12** The claude agent shall renew the login of the dashboard's sign-in when less than 10 minutes of its access token are left, as Claude Code itself does.
- **AGT-19** The claude agent shall list the models that the group's login or token may use, for the settings form.

## Connectors

- **AGT-16** Where a role's settings name claude.ai connectors of the user's, a run of the role shall have them as MCP servers, by a secret route of their own with the login of the dashboard's sign-in, and no other connector.
- **AGT-22** If a role names a connector that there is not, or there is no such login, then the run shall be refused, naming the connectors that there are or saying that they need the login.

## A failed turn

- **AGT-67** If a turn ends because the API failed, then the chat bridge shall have the agent go on after 2 minutes; if a usage limit ended it, one minute after the limit's reset, or after 30 minutes where no reset is known.
- **AGT-70** While such a retry is pending, the chat shall say why and when the next try is, and the session's status shall be `working`.
- **AGT-71** When the user sends a prompt or stops the agent meanwhile, the chat bridge shall drop the retry.
