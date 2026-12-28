# Project setup

Sets the sandbox up for the repository: what is built into its image, and what is run in `/workspace` at each boot, before the agent starts. It runs as soon as one of its settings is set, in the project's file:

```json
{"plugins": {"project-setup": {"node": "22", "apt": ["libpq-dev"], "tools": ["ruff"], "setup": ["npm ci"]}}}
```

| Setting | What it is |
|---|---|
| `tools` | the recipes built in; unset: all of them, an empty list: none |
| `node` | a Node.js, by its major or an exact release; unset: none on the agent's `PATH` |
| `apt`, `npm`, `pip` | packages built into the image; `npm` needs `node` |
| `setup` | shell commands, run in order as the agent's user. One that fails is a warning, and the boot goes on |

The tools are built in before every other plugin's part of the image, the Node and the packages after them: a change of a package builds little anew, one of `tools` nearly all, with the next run.
