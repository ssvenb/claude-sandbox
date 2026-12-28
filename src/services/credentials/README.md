# The credentials service

It gives each run its `/run/credentials`: files that a plugin or the agent puts there, and timed credentials, which it has minted once the run's host stages are done and minted
again before they end. It also passes on tokens: a plugin asks for one of a type, and whichever enabled plugin provides that type answers, neither knowing the other.

Each mint is a job in the run's own executor. The service sees the token, never what it is minted from.

A mint that fails as a run starts stops the run, with what the minter said. One that fails later leaves the last credential in place and is tried again each minute: the log says so once,
and again once it succeeds.

**Its log:** `sudo journalctl -t claude-sandbox-credentials`, the journal's lines of its container (`-f` follows them, `-p warning` leaves out the rest). With
`CLAUDE_SANDBOX_LOG=debug` in the environment and `./install.sh --env CLAUDE_SANDBOX_LOG` it writes debug lines too.

Its ops are in `host/contract.py` with their arguments, which is what whoever is built on it goes by; what each does is at the head of
`host/daemon.py`, and what holds for it is in `spec/`. What every service does alike is [the service interface's](../interface/README.md).
