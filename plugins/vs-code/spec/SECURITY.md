# Security requirements of `plugins/vs-code`

What the vs-code plugin shall do for security. What holds of more than one component is in [the root's](../../../spec/SECURITY.md).

## VS Code

- **WEB-114** VS Code shall open the workspace in restricted mode without asking, and neither the user's settings nor anything in the workspace, which the agent writes, shall be able to switch that off.
