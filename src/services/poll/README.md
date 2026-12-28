# The polling service

It keeps the view of each project that somebody looks at: what the enabled plugins' sources say of it (open pull requests, issues, branches, what runs), put together in the plugins' order. It runs no plugin itself. Each
source has a worker of its own, a process of the stack's executor that the service calls again and again, and that is ended when it takes too long.

- **Nothing is polled that nobody asked about**, and only as often as somebody wants it.
- **A source that fails** keeps its last result; the view then has a note saying why, and the log has the failure once, and once more when it is over.
- **Changes are pushed** to whoever subscribed, and so are the events that a source's plugin makes of them.

`host/compose.py` puts a view together, and says what a part of one looks like.

**Its log:** `sudo journalctl -t claude-sandbox-poll`, the journal's lines of its container (`-f` follows them, `-p warning` leaves out the rest). With
`CLAUDE_SANDBOX_LOG=debug` in the environment and `./install.sh --env CLAUDE_SANDBOX_LOG` it writes debug lines too.

Its ops are in `host/contract.py` with their arguments, which is what whoever is built on it goes by; what each does is at the head of
`host/daemon.py`, and what holds for it is in `spec/`. What every service does alike is [the service interface's](../interface/README.md).
