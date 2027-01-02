# Security requirements of `plugins/vpn`

What the vpn plugin shall do for security. What holds of more than one component is in [the root's](../../../spec/SECURITY.md).

## The VPN's other side

- **VPN-13** The sidecar shall take no connection that comes from the private network, and pass none on from there.
