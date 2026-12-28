# The storage port's backend

Plain files under `~/.local/state/claude-sandbox`, one for each item, for the storage port of `src/orchestration`, which is the only one that uses it. In the stack that directory is
part of the stack's volume.

- A file is its user's alone (mode 0600, in directories of 0700), and nothing is read or written through a symbolic link.
- An item is replaced in one step: a crash leaves the old one or the new one, never half of one. An append that fails is cut off again.
- Who writes holds a lock that ends with the process; who reads needs none.

Where each service's items lie is in `PLACES` at the head of `files.py`. Changing a file by hand while the services run is safe for them, but the last to write wins.
