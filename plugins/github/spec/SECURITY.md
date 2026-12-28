# Security requirements of `plugins/github`

What `plugins/github` shall do for security. What holds of more than one component is in [the root's](../../../spec/SECURITY.md).

## Plugins › github

- **GH-22** The github plugin shall hand the container only the run's tokens (GH-03), never a token of a configuration without a role.
