# Security requirements of `src/broker`

What the Docker broker shall do for security. What holds of more than one component is in [the root's](../../../spec/SECURITY.md).

## The Docker broker

- **SEC-123** The Docker broker shall have two sockets: one for containers, which the sessions service alone has, and the host socket, `/run/claude-sandbox-host/stack.sock`, which NAME alone can open, which is in no container, and which takes nothing but STK-50.
- **SEC-105** The Docker broker shall refuse a container that is privileged, has a namespace, a device, a capability or a port of the host that SEC-166 does not allow, or mounts anything but a part of the stack's volume that is there for runs.
- **SEC-106** The Docker broker shall refuse an operation on a container, a network or an image that the sessions service did not have it make, as if there were none, but for connecting the gateway to a cable.
- **SEC-170** The Docker broker shall set what a container may do by itself, from the kind that the request names (agent, sidecar, sidecar of the gateway, virtual machine), and take no option of Docker's from a request.
