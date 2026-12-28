# Security requirements of `plugins/dev-server`

What `plugins/dev-server` shall do for security. What holds of more than one component is in [the root's](../../../spec/SECURITY.md).

## Plugins › dev-server

- **DEV-67** The dev-server plugin shall never give the demo container Claude's login route, the App key or the host's Docker socket.
- **DEV-68** The sandbox and demo containers shall reach the host's services at `host.docker.internal` when those services listen on an address other than loopback.
- **DEV-73** The host's `localhost` shall not be reachable from the sandbox and demo containers.
