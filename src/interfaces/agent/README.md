# The agent interface

What an agent is written against. An agent is a directory under `agents/` that packages one CLI coding agent; exactly one runs in a run, its project group's (`agent`).

| File | What it is |
|---|---|
| `agent.json` | the manifest: its `npmPackage`, its settings and authentication types, the identity its commits have (`git`: `name`, `email`, `branchPrefix`), whether it takes a model or an effort (`takes`) and the command that lists its models (`models`), its sign-in: the command (`signIn`), where that leaves the login below the container's home (`login`), how it is checked (`signedIn`) and whether it shows a code (`signInCode`: `shown`) or asks for one (`asked`, the default) |
| `agent.py` | its host side, in the run's own executor: `register(api)` names its hooks (`on_home`, `on_start`, …) |
| `install.sh` | in the image's build, as root, with `AGENT_VERSION` |
| `agent-init.sh`, `launch.sh` | sourced in the container as the agent's user: what it needs set up, then its start |
| `chat.mjs` | its chat bridge, which a web chat runs in place of the terminal; an agent without one runs in a terminal alone |

[host/agents.py](host/agents.py) has all that an `agent.py` may use. In the container [container/agents.sh](container/agents.sh) runs the stages of the agent that `AGENT` names, which is set for every run.

The version is the latest that the npm registry has, asked for on every run, unless a profile pins one (`agentVersion`); where the registry does not answer, the image keeps the one it has. An agent ties nothing to a plugin.
