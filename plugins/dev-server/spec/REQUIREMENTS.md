# Requirements of `plugins/dev-server`

What the dev-server plugin shall do. What holds of more than one component is in [the root's requirements](../../../spec/REQUIREMENTS.md).

It runs the project's server in the agent's container, for the agent's own checks, and a second time in a [sidecar](../../../src/services/sessions/spec/REQUIREMENTS.md#sidecars), the **demo**, for the user.

## Settings

- **DEV-02** The dev-server plugin shall have these settings of a project:

| Setting | Is |
|---|---|
| `command` | required: starts the server, in `/workspace`; it has to listen on all addresses |
| `port` | the port that the server listens on; none: no demo |
| `demoSetup` | a list of commands for the demo alone, such as one that puts in seed data; none |
| `ignore` | a list of name patterns (`*`, `?`, `[...]`) of files and directories whose changes do not restart the demo; none |

## In the agent's container

- **DEV-51** The dev-server plugin shall run `command` in the agent's container as a background start command (SBX-77), its output in `/tmp/dev-server.log`.
- **DEV-53** The dev-server plugin shall brief the agent on the command, the port and the log file, and that the server starts again 5 s after the agent has ended it.

## The demo

- **DEV-54** Where `port` is set, a run shall have a demo, started when the user first asks for it: a sidecar for the user from the run's own image, with the workspace, the project's data read-only, the variables that the project declares and an outbound network.
- **DEV-55** When the demo starts, it shall run the commands of `demoSetup` in their order, going on after one that fails, and then `command`.
- **DEV-57** When a file in `/workspace` changes, the demo shall start its server anew within 5 s, unless the file is in `.git`, git ignores it, or its name or that of a directory above it matches a pattern of `ignore`.
- **DEV-58** When the demo's server ends by itself, the demo shall start it again 5 s later.
