# The orchestrator driver

It does what an orchestrator's tools ask ([plugins/orchestrator](../../plugins/orchestrator/README.md)): starts sessions on the projects of the run's project group, reads and steers them, creates the integration branch and merges pull
requests into it. And it delivers the events of the projects' views (CI has passed, a review came) as messages to the sessions whose role has a `triggers` entry for them, whether or not an orchestrator runs.

It has no settings and no command of its own. `./install.sh` brings it up as the container `orchestrator`; `./install.sh --skip orchestrator` leaves it out: a run whose role orchestrates its group is then refused
as it starts, and no event is delivered.

- The sessions it starts are sessions like any other: `claude-sandbox --list` and the web UI show them, and a person may answer a question there first.
- It connects to the delegation service by itself, and again within seconds after either was restarted; meanwhile a tool's call fails saying so.
- Its log: `sudo journalctl -t claude-sandbox-orchestrator`.
