# The agent service

It is where the plugins and the agent of a run meet without knowing each other: a plugin says here that it brings the agent's credentials, and the agent asks. It also keeps each run's
copy of the agent's home, so that a resumed run finds its conversation again, and has the agents' own commands run: a sign-in with its link and its code, whether somebody is
signed in, which models there are.

It opens no file of the user's itself: the login of an agent is read, locked and written by a job of the stack's executor.

`container/` is its other half, in the image: the briefing that the plugins add to, the agent's managed policy put together from their fragments, their MCP servers
(`mcp_tools.py`), and what an agent's chat bridge finds its SDK and its program with (`chat-bridge.mjs`).

**Its log:** `sudo journalctl -t claude-sandbox-agent`, the journal's lines of its container (`-f` follows them, `-p warning` leaves out the rest). With
`CLAUDE_SANDBOX_LOG=debug` in the environment and `./install.sh --env CLAUDE_SANDBOX_LOG` it writes debug lines too.

Its ops are in `host/contract.py` with their arguments, which is what whoever is built on it goes by; what each does is at the head of
`host/daemon.py`, and what holds for it is in `spec/`. What every service does alike is [the service interface's](../interface/README.md).
