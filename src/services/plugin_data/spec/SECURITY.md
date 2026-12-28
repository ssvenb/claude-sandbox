# Security requirements of `src/services/plugin_data`

What `src/services/plugin_data` shall do for security. What holds of more than one component is in [the root's](../../../../spec/SECURITY.md).

## Services › The plugin data service

- **DATA-11** If a caller asks for an entry of another plugin, or of a run its identity does not allow (DATA-05), then the plugin data service shall refuse the request with the kind `refused`, naming the caller and the op.
- **DATA-12** The plugin data service shall keep each entry in a file readable and writable by the user alone (mode 0600), in directories only the user can reach (mode 0700).
