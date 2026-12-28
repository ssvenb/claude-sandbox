# Security requirements of `agents/claude`

What `agents/claude` shall do for security. What holds of more than one component is in [the root's](../../../spec/SECURITY.md).

## Settings › Sandbox and agent settings

- **SET-43** While the agent service keeps a login of Claude (AGS-08) and the run has no profile or its profile sets no `auth`, the claude agent shall run Claude Code on that login through the credential proxy.
- **SEC-144** The claude agent's `models` command shall ask for the models at Anthropic's `/v1/models` alone, and send the credential nowhere else.
