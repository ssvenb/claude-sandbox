# The plugin data service

It keeps what plugins have to remember on this machine, as entries of a key and a text: those of one run, which stay until the run is deleted for good, and those of the plugin itself, across
runs and projects. Each plugin reaches its own entries alone. A log is an entry that lines are appended to.

A plugin uses it through `run.data` and `view.data` of the plugin interface. An entry holds 16 MiB at most.

**Its log:** `sudo journalctl -t claude-sandbox-plugin-data`, the journal's lines of its container (`-f` follows them, `-p warning` leaves out the rest). With
`CLAUDE_SANDBOX_LOG=debug` in the environment and `./install.sh --env CLAUDE_SANDBOX_LOG` it writes debug lines too.

Its ops are in `host/contract.py` with their arguments, which is what whoever is built on it goes by; what each does is at the head of
`host/daemon.py`, and what holds for it is in `spec/`. What every service does alike is [the service interface's](../interface/README.md).
