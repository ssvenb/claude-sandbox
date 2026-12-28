# Security requirements of `plugins/data-mounts`

What `plugins/data-mounts` shall do for security. What holds of more than one component is in [the root's](../../../spec/SECURITY.md).

## Security model

- **SEC-18** Where `data-mounts` is switched on, the sandbox shall hand the run's container the project's own directory under `~/.local/share/claude-sandbox/data` and nothing else of it, read-only if the user says so, and the run's sibling containers that same directory read-only, all but one that takes nothing of what the plugins hand the containers beside the sandbox (an editor's, say), which gets nothing of it (SBX-09).
- **SEC-19** While `data-mounts` is not switched on, the sandbox shall mount nothing under `~/.local/share/claude-sandbox/data` into the run's container.
- **SEC-20** The sandbox shall document that `data-mounts` lets each run of a project find, by design, what any agent of an earlier run left in the project's data, and that it should be switched on only where the user would let the agent have and change all of that.
