# Security requirements of `plugins/vs-code`

What `plugins/vs-code` shall do for security. What holds of more than one component is in [the root's](../../../spec/SECURITY.md).

## Web UI › VS Code

- **WEB-114** VS Code shall open the checkout in restricted mode without asking to trust it, with the user settings that say so handed to its container as a read-only secret (PLG-70), so nothing in VS Code can switch workspace trust off.
- **SEC-131** No process in a VS Code container shall be able to open a connection to the host, at whatever address.
