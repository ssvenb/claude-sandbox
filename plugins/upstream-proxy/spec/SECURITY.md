# Security requirements of `plugins/upstream-proxy`

What `plugins/upstream-proxy` shall do for security. What holds of more than one component is in [the root's](../../../spec/SECURITY.md).

## Plugins › upstream-proxy

- **UPX-07** The host proxy shall take a route's credential from the stack's executor (USR-04) and keep it, and every token it mints from it, in its own memory, so that none of them enters a container of a run or the environment of the sandbox's run.
- **UPX-30** The upstream-proxy plugin shall give the agent's SDK only a placeholder credential and the loopback address.
- **SEC-38** If a project's route's `auth` holds a key other than `credential`, `header` and `accessBoundary` (a `provider` among them), then the upstream-proxy plugin shall stop the sandbox's run with an error message before it starts the host proxy: a provider is code the proxy runs on the host, which only an agent or a plugin may name.
