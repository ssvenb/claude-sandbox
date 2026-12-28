# Security requirements of `plugins/vpn`

What `plugins/vpn` shall do for security. What holds of more than one component is in [the root's](../../../spec/SECURITY.md).

## Plugins › vpn

An AnyConnect service's session cookie is the one credential the container gets that need not stop working
within 24 hours: the server, not the sandbox, decides how long it is valid. The user has accepted that the
agent can reuse it while it is valid, beyond the run where the host cannot log the session out (AC-16).

- **SEC-79** Where an AnyConnect service is listed, the sandbox shall hand the container the session cookie of the host's login (AC-08), which may stay valid beyond 24 hours and is not single-use, as the one deliberate exception to SEC-10's short-lived credentials, in a file of its own in `/run/credentials`, mounted read-only.
- **SEC-80** The sandbox shall document that an AnyConnect service lets the agent reuse its session cookie, inside the container or out of it, for as long as the server keeps the session valid, which may be beyond the run and beyond 24 hours, a risk the user accepts by listing the service, and that it should be listed only for a VPN the user would let the agent use in their name.
