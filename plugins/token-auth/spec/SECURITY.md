# Security requirements of `plugins/token-auth`

What the token-auth plugin shall do for security: [the root's](../../../spec/SECURITY.md), and this.

## Tokens

- **TOK-55** The plugin shall mint a run's tokens from its role's `tokens` for the run's project group alone, and the tokens of what runs for a project without a run (its view, its actions) from its group's `hostTokens` alone.
