# Security requirements of `plugins/token-auth`

What `plugins/token-auth` shall do for security. What holds of more than one component is in [the root's](../../../spec/SECURITY.md).

## Plugins › token-auth

- **TOK-18** The sandbox shall deliver each of a run's tokens in a file of its own in a host directory only the user can reach (mode 0700), mounted read-only at `/run/credentials` in the container.

- **TOK-55** The token-auth plugin shall never answer a run with a role from `hostTokens`, nor a configuration without a role from a role's `tokens`.
- **TOK-58** The credentials service shall keep a configuration without a role's github-app token (TOK-56) at most 40 minutes (TOK-73), reusing it in that time, in its memory alone (CRED-12): the token-auth plugin keeps no token itself.
- **TOK-59** The token interface shall hand a plugin a token alone, never the authentication it is minted from (an App's private key, a service account's credentials, the authentication file).
- **SEC-35** The token-auth plugin shall answer a request for the host its github-app tokens are for (`host`) with a host name alone, never a token, since that answer enters the container as it is (`GITHUB_HOST`).
