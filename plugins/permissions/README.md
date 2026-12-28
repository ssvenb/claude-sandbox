# Permissions

Decides what the agent may run as root in its container, and whether `npm install -g` and `pip install` go into its home. Everything is off by default; the plugin runs as soon as one of its settings is set, in the project's file:

```json
{"plugins": {"permissions": {"tools": ["apt", "pip"], "homeInstalls": true}}}
```

| Setting | What it is |
|---|---|
| `sudo` | passwordless sudo for every command |
| `tools` | passwordless sudo for these alone: `apt`, `npm`, `pip`, `chown`, `mount`, `network`, `tcpdump`, `strace`. `mount` and `network` work only where the sandbox runs under Sysbox |
| `homeInstalls` | global npm packages and pip packages into the agent's home, without root |

**Security.** Most of these make the agent root in its container (`apt` runs a package's scripts as root): choose them for convenience, not as a boundary. The boundary is the container.
