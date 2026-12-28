# Security requirements of `src/storage`

What `src/storage` shall do for security. What holds of more than one component is in [the root's](../../../spec/SECURITY.md).

## Storage port

- **SEC-93** The storage port's file backend shall keep each item in a file readable and writable by the user alone (mode 0600), in directories only the user can reach (mode 0700), tightening the mode of a file or a directory from before it when it next writes there: a run's record of its environment holds the run's secrets.
- **SEC-94** If a directory or a file on the way to an item, from `$HOME/.local/state/claude-sandbox` down, is a symbolic link or not the user's own, then the storage port's file backend shall read and write nothing through it and answer with the kind `failed`, naming the directory by its name or its path, or the file by its path or by the item's collection and key.
