# Security requirements of `src/storage`

What the file backend shall do for security. What holds of more than one component is in [the root's](../../../spec/SECURITY.md).

## Storage port

- **SEC-93** The file backend shall keep each item in a file that NAME alone can read and write, and go through no symbolic link on the way to it.
