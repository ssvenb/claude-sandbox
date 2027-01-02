# Requirements of `agents/deepseek`

What the deepseek agent shall do. What holds of every agent is in [the agent interface's requirements](../../../src/interfaces/agent/spec/REQUIREMENTS.md).

## The agent

- **AGT-102** The deepseek agent shall run DeepSeek Harness (`@deepseek-ai/dsh`, npm) with every tool call approved and its telemetry off.
- **AGT-54** The deepseek agent shall run only in a chat; if a run of it is started in a terminal, then the run shall be refused.
- **AGT-56** When a run is created, the deepseek agent shall start it on the role's model, else on `deepseek-v4-pro`; if DeepSeek Harness does not offer that model, then the chat shall say so and go on with its default.
- **AGT-63** When a run is resumed, the deepseek agent shall go on with its conversation.

## Login

- **AGT-60** The deepseek agent shall reach DeepSeek's API, at the profile's `apiUrl` or `https://api.deepseek.com`, by a secret route with the `api-key` that the profile names, which lets through `/anthropic/`, `/models` and `/v1/tools/` alone; if the profile names none, then the run shall be refused.
- **AGT-99** The deepseek agent shall declare the authentication type `api-key` with the field `key`, a secret.
