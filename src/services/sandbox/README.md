# The sandbox service

It holds every session and every run: the terminals and chats that stay as whoever watches them comes and goes, the containers of each run, their networks and volumes, the
run's image, and the copy of `/workspace` that is shown while the agent works. It alone has the runtime port, and through it Docker. A plugin or an
agent asks it for a container, a volume or an image, and gets what belongs to its own run and nothing else.

- **A run's containers** are the agent's, the executor's, in which the code of the plugins and of the agent runs, and one for each process that a plugin starts. They carry
  the run's id in their names; what they print is in Docker's own log of each, and once they are gone the end of it is here, with the session, for a driver to show; not in this service's log.
- **What it keeps** is in the stack's volume: what the user has entered (the settings, the roles, the project groups and the projects), the sessions with their conversations, the runs' records, the copies of `/workspace` and the projects' data. A restart of the service
  takes all of it up again: sessions go on, and prompts that were on their way arrive once.
- **A session's image** is built when something that it is made of has changed. The first start of a project therefore takes minutes, later ones seconds.

**Its log:** `sudo journalctl -t claude-sandbox-sandbox`, the journal's lines of its container (`-f` follows them, `-p warning` leaves out the rest). With
`CLAUDE_SANDBOX_LOG=debug` in the environment and `./install.sh --env CLAUDE_SANDBOX_LOG` it writes debug lines too.

Its ops are in `host/contract.py` with their arguments, which is what whoever is built on it goes by; what each does is at the head of
`host/daemon.py`, and what holds for it is in `spec/`. What every service does alike is [the service interface's](../interface/README.md).
