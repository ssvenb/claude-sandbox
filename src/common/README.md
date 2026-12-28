# What every layer shares

How the sandbox's own code writes, and where its checkout is. It uses nothing else of the sandbox, so everything may use it.

- **For whoever watches** (`host/__init__.py`): `say`, `step`, `ok` and `warn`, and the refusal `Die`, said as `❌ COMPONENT: MESSAGE` with exit status 1. No module has a function of its own for this.
- **For whoever looks into a problem later**: `get_logger("component")`. Under systemd its lines carry their level, so `journalctl -p warning` finds them; at a terminal they carry a time.
  `CLAUDE_SANDBOX_LOG=debug` turns debug lines on. `Repeated` says a failure that repeats once and not each time.
- **In a container** (`container/output.sh`): `warn` and `die` for shell scripts. Load it from `${SANDBOX_LIB:-/usr/local/lib/sandbox}/common/container/output.sh`, never from a copy.

`bare_url()` and `failed_command()` keep credentials out of what is written: use them for a URL or a command's output.
