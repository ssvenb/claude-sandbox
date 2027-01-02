# Security requirements of `src/orchestration`

What the two ports shall do for security. What holds of more than one component is in [the root's](../../../spec/SECURITY.md).

## Ports

- **SEC-95** The runtime port and the storage port shall put nothing of an item's content or of a container's environment into an error message.
