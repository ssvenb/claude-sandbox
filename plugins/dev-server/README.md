# Dev server

Starts the project's server in `/workspace` at every boot of the sandbox, for the agent's own checks, and, with a port, a second time in a container beside the sandbox, the **demo**, for you.

Switched on per project, in the project's file:

```json
{"plugins": {"dev-server": {"enabled": true, "command": "HOST=0.0.0.0 PORT=3000 pnpm dev", "port": 3000}}}
```

| Setting | What it is |
|---|---|
| `command` | what is run in `/workspace`; none: nothing is started |
| `run` | `false` for a project whose code an agent may read and never run: neither is started |
| `port` | the port the command listens on, at `0.0.0.0` in the demo; none: no demo |
| `demoSetup` | commands run in the demo's container alone, before the command first starts (its own credentials, seed data) |
| `ignore` | names of files and folders whose changes do not restart the demo; what git ignores never does |
| `agentHome` | the demo has the run's copy of the agent's config directory too, never your login |

The agent restarts its own server with a tool that the plugin gives it. The demo is there for a role with `demo` on, for one running session of a branch at a time. It serves the agent's checkout, is restarted
when a file changes, and is opened from the run's chat or from its branch on the dashboard: the web UI passes requests on to it, and no port of it is published.

**Security.** The agent's code never runs on this machine itself. The demo gets what the other plugins hand a container beside the sandbox, and nothing else of yours. Every local user of this machine can connect to what
the agent's and the demo's containers listen on, without a login: let the server show nothing that another user must not see.
