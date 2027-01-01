# The service interface

What every service is built on, and how anybody speaks to one.

- **A service** (`server/`) is one daemon in a container of its own, which listens at the port that its `service.json` gives. It declares its operations with their arguments and who may call
  them, and gets the rest from here: the checks before it listens, the callers told apart, the runs it has open, its jobs, its log.
- **A connection** (`sealed.py`, `connection.py`) is encrypted with a key that both sides work out from the caller's token, so whoever is not who it says it is gets no answer.
- **The wire** (`wire.py`) is one JSON object a line: a request names an operation and its arguments, the answer is `{"ok": …}` or `{"error": {"kind", "message"}}`. `hello` answers which operations there are.
  It is language-neutral: a client can be written in anything that has TLS 1.3 with pre-shared keys.
- **A job** (`server/jobs.py`) is code that a service has run elsewhere, in the executor of a run or of the user, since no service runs a plugin's or an agent's code itself.

**A new service** is a directory beside this one with a `service.json` (name, description, command, port), a `host/daemon.py` that makes a `Service` and calls its `main()`, a `host/contract.py`
with its operations, and its own `spec/` and `tests/`. A caller uses the service client (`src/interfaces/service`), never this directly.

To look at a service that does not come up: `sudo journalctl -t claude-sandbox-<name>`, then `sudo docker compose -f /etc/claude-sandbox/compose.yml ps --all`. A service that cannot start says in one line why.
