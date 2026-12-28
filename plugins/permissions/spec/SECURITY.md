# Security requirements of `plugins/permissions`

What `plugins/permissions` shall do for security. What holds of more than one component is in [the root's](../../../spec/SECURITY.md).

## Plugins › permissions

- **PERM-10** The sandbox shall not rely on the permissions plugin's grants as a security boundary: most of them can make the agent root.
