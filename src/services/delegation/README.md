# The delegation service

It takes what the agent of an orchestrating run asks for (start a session on a project of its group, read it, send it a message, wait for it) and hands it to the orchestrator driver, which does it. The
agent's side is the orchestrator plugin's tools. The service checks that a request comes from a run that may ask, and that each argument is of its shape; whether the
run may reach what it names, the driver decides.

The tools, with what each takes and answers, are at the head of `host/contract.py`. A request that no driver takes is answered with a refusal that says how to look at the driver's log.

**Its log:** `sudo journalctl -t claude-sandbox-delegation`, the journal's lines of its container (`-f` follows them, `-p warning` leaves out the rest). With
`CLAUDE_SANDBOX_LOG=debug` in the environment and `./install.sh --env CLAUDE_SANDBOX_LOG` it writes debug lines too.

Its ops are in `host/contract.py` with their arguments, which is what whoever is built on it goes by; what each does is at the head of
`host/daemon.py`, and what holds for it is in `spec/`. What every service does alike is [the service interface's](../interface/README.md).
