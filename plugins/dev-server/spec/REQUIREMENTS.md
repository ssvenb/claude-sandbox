# Requirements of `plugins/dev-server`

What `plugins/dev-server` shall do. What holds of more than one component is in [the root's requirements](../../../spec/REQUIREMENTS.md).

## Plugins

### dev-server

- **DEV-01** The dev-server plugin shall be available for any agent.
- **DEV-02** If the project's `.plugins["dev-server"].command` is unset or empty, then the dev-server plugin shall start no server in the sandbox, no demo container, and give the agent no `dev-server` MCP tools.
- **DEV-93** If the project's `.plugins["dev-server"].run` is `false` (default `true`), then the dev-server plugin shall start neither the project's server in the sandbox (DEV-51) nor a demo container (DEV-54), and give the agent no `dev-server` MCP tools: for a project whose code an agent must only read, never run.
- **DEV-94** If the project's `.plugins["dev-server"].run` is set to anything but `true` or `false`, then the dev-server plugin's host stage shall refuse the run and the web UI server shall refuse to save the project, naming `.plugins["dev-server"].run`.
- **DEV-97** If the project's `.plugins["dev-server"].port` is set to anything but a whole number from 1 to 65535 (`null` included), then the dev-server plugin's host stage shall refuse the run, naming `.plugins["dev-server"].port`, whether or not the run has a demo.
- **DEV-98** If the project's `.plugins["dev-server"].demoSetup` is set to anything but a list of strings, then the dev-server plugin's host stage shall refuse the run, naming `.plugins["dev-server"].demoSetup`, whether or not the run has a demo.
- **DEV-101** If the project's `.plugins["dev-server"].port` is set to anything but a whole number from 1 to 65535 (`null` included), or its `.demoSetup` to anything but a list of strings, then the web UI server shall refuse to save the project, naming the setting.
- **DEV-105** If the project's `.plugins["dev-server"].ignore` is set to anything but a list of strings, or to a list with an entry that is empty or holds a `/`, then the dev-server plugin's host stage shall refuse the run, whether or not the run has a demo, and the web UI server shall refuse to save the project, naming `.plugins["dev-server"].ignore`.

The plugin runs the project's server (`.plugins["dev-server"].command`) in the sandbox, unpublished, for the agent's own checks, and, for a run with a demo (DEV-74), a second time in a demo container beside the sandbox, published for the user. What the demo container mounts is in [ARCHITECTURE.md](../../../src/services/sandbox/spec/ARCHITECTURE.md#what-a-plugin-may-ask).

#### In the sandbox

- **DEV-50** The sandbox shall publish no port of the agent's container on the host; what a process of the host can still reach there is SEC-113's.
- **DEV-51** Where the dev-server plugin is enabled, its `command` is set and its `run` is not `false` (DEV-93), the dev-server plugin shall run the project's server (`.plugins["dev-server"].command`) in the sandbox at every boot, in `/workspace`, after the project's own setup has run, unpublished (DEV-50), for the agent's own checks.
- **DEV-52** Where the dev-server plugin runs the project's server in the sandbox (DEV-51), the dev-server plugin shall give the agent `dev-server` MCP tools `status`, `start`, `stop`, `restart` and `log` to control the in-sandbox server.
- **DEV-53** The dev-server plugin shall provide the command `/opt/plugins/dev-server/bin/sandbox-server start|stop|restart|status|log` in the sandbox, with the same effect as the MCP tools, usable from the sandbox's shell.

#### The demo container

- **DEV-54** Where the run has a demo (DEV-74), when the run's container is up, the dev-server plugin shall start a sibling container `sandbox-demo-<RUN_ID>` on the host from the same image, with the run's checkout (its mirror, MIR-01) at `/workspace`.

```json
{ "plugins": { "dev-server": { "command": "pnpm dev --host 0.0.0.0 --port 3000", "port": 3000,
                               "demoSetup": ["./scripts/seed-demo-data"] } } }
```

- **DEV-55** Where `demoSetup` is set, the dev-server plugin shall run the `demoSetup` commands in order, once each time the demo container starts, in its `/workspace` once the checkout is there, before the server command first starts (for what the demo needs and the sandbox must not have, e.g. its own credentials, seed data).
- **DEV-99** If a `demoSetup` command fails, then the dev-server plugin shall warn in the demo container's output, naming the command, and go on with the next one and the server command.
- **DEV-56** The dev-server plugin shall run in the demo container the same `command` as in the sandbox.
- **DEV-57** When a file under the demo container's `/workspace` changes, the dev-server plugin shall restart the demo server, except for a file under a directory named `.git`, `node_modules`, `.venv`, `__pycache__` or `dist`, at any depth, and except as DEV-106 and DEV-107 say.
- **DEV-106** When a file under the demo container's `/workspace` changes and its name, or that of a directory it is under there, at any depth, matches an entry of the project's `.plugins["dev-server"].ignore`, a list of shell name patterns (`*`, `?`, `[...]`; e.g. `.next`, `next-env.d.ts`, `*.tsbuildinfo`), the dev-server plugin shall not restart the demo server for it, whether or not git tracks the file.
- **DEV-107** When a file under the demo container's `/workspace` changes that git ignores (an untracked file that git's standard ignore rules match, which `git ls-files -co --exclude-standard` leaves out), the dev-server plugin shall not restart the demo server for it, whatever the project's settings, except as DEV-108 says.
- **DEV-108** If git cannot say which files under the demo container's `/workspace` it ignores (e.g. it fails there), then the dev-server plugin shall treat no file as ignored by git, so that a change restarts the demo server as DEV-57 and DEV-106 alone say: too often rather than never.
- **DEV-58** While the demo server is not running, the dev-server plugin shall try to start it again every 10 seconds.
- **DEV-59** The dev-server plugin shall list the demo in the run's live items with the demo's `port` and its container's name on the network it shares with the web UI's container (NET-03), by which alone the web UI server finds it and relays to it, and have no port of it published on the host.
- **DEV-60** The dev-server plugin shall show the demo's link as a button in the run's chat, and on the dashboard as a **demo** tag on the heading of the run's branch.
- **DEV-61** The dev-server plugin shall register the demo container as tied to the run's session (SBX-13), so that the sandbox service removes it when the session ends (SBX-14), and shall take its button and tag (DEV-60) away when the run's container is gone (PLG-20).

  Note: the button and the tag go in a Python exit hook, so they stay listed where the run's job itself is
  killed (PLG-20's note), until the run is deleted for good (DATA-08). The demo container goes all the same.
- **DEV-62** The demo container's output shall be available through `docker logs sandbox-demo-<RUN_ID>`.
- **DEV-63** The demo server command shall listen on all addresses in the demo container (e.g. `--host 0.0.0.0`) to be reachable.
- **DEV-64** The dev-server plugin shall run the agent's code only in the demo container, never on the host.
- **DEV-65** The dev-server plugin shall give the demo container what the [sibling plugins](../../../src/services/sandbox/spec/ARCHITECTURE.md#what-a-plugin-may-ask) hand the containers beside the sandbox and run their container stages: the routes that are for these containers, the certificates, sudo, Sysbox and the Docker daemon, whichever plugins bring them, so that what the demo starts stays inside it.
- **DEV-66** Where `.agentHome` is true (default false), the dev-server plugin shall mount the agent's home (its settings and conversations, no login) in the demo container.
- **DEV-95** If the project's `.plugins["dev-server"].agentHome` is set to anything but `true` or `false`, then the dev-server plugin's host stage shall refuse the run and the web UI server shall refuse to save the project, naming `.plugins["dev-server"].agentHome`.
- **DEV-103** Where the run has a demo (DEV-74) and a plugin has the project's data directory mounted (SBX-09), the demo container shall get that directory at `/data` read-only, whether or not the agent may write it, through the sibling mount the sandbox service adds (SBX-09), the dev-server plugin mounting nothing of it itself, since the demo restarts on every change and runs the agent's code.

#### Which roles get a demo

- **DEV-74** Where the run's role has `demo` on (a switch at the top of the role in `roles.json`, beside its `label`, for every project group alike), the dev-server plugin is enabled for the run and the project's `.plugins["dev-server"]` sets `command` and `port` and does not set `run` to `false` (DEV-93), the run shall have a demo: the dev-server plugin shall start its demo container (DEV-54).
- **DEV-75** Where the run's role has `demo` off or unset (the default), or the run has no role, the dev-server plugin shall start no demo container for the run, whatever the project's dev-server settings.
- **DEV-100** Where the project's `.plugins["dev-server"]` sets no `port`, the dev-server plugin shall start no demo container for the run, whatever its role's `demo`.
- **DEV-76** If a role's `demo` is set to anything but `true` or `false`, then the web UI server shall refuse to save the role and run.sh shall refuse the run, naming the role and `demo`.
- **DEV-77** When a stopped run is resumed, the sandbox shall decide whether it has a demo by its role's `demo` and the project's dev-server `run`, `command` and `port` (DEV-74) as they are at the resume, not at its start.
- **DEV-78** The example coding role (`examples/roles/coder.json`) shall have `demo` on.
- **DEV-79** The example requirements-engineer, reviewer and orchestrator roles (`examples/roles/requirements-engineer.json`, `reviewer.json`, `lead.json`) shall leave `demo` unset.
- **DEV-96** The example quality-engineer role (`examples/roles/quality-engineer.json`) shall leave `demo` unset.
- **DEV-102** The example researcher role (`examples/roles/researcher.json`) shall leave `demo` unset.
- **DEV-104** The example PoC-engineer role (`examples/roles/poc-engineer.json`) shall leave `demo` unset.

#### One demo per branch

- **DEV-80** The sandbox shall let at most one running session at a time have a demo on a given branch of a project: that session holds the branch's demo lock, keyed on the project's name and the branch's name.
- **DEV-81** When a session with a demo (DEV-74) is started or resumed on an existing branch (`run.sh --branch`, the start box's branch pick, `start_session`'s `branch`, a resumed session's branch), the sandbox shall give it that branch's demo lock before it starts any container of the run.
- **DEV-82** Where a session with a demo works on a branch of its own (SET-78, the start box's **New branch**), the sandbox shall have it hold that branch's demo lock from the moment its branch is known until it ends: before that, no other session can be on its branch, so it is refused nothing.
- **DEV-83** If a session with a demo is started or resumed on a branch of a project whose demo lock another running session holds, then the sandbox shall refuse to start it, start no container of it and add no session to the session list.
- **DEV-84** When the sandbox refuses a start for a branch's demo lock (DEV-83), its error shall say that the branch's demo is held by another session, and name the branch and that session's RUN_ID, role and title.
- **DEV-85** If the web UI's start of a session is refused for a branch's demo lock (the start box, an issue's **Resolve**, a session's resume), then the web UI shall show the error (DEV-84) where the start was asked (the start box, keeping its message; the issue; the ended session).
- **DEV-86** If `run.sh`'s start or resume of a session is refused for a branch's demo lock, then run.sh shall print the error (DEV-84) and exit with status 1.
- **DEV-87** If the orchestrator's `start_session` or `resume_session` is refused for a branch's demo lock, then the delegation service shall answer the tool call with the error (DEV-84) and start nothing.
- **DEV-88** If two sessions with a demo are started on the same branch of a project at the same time, then the sandbox shall start one of them and refuse the other (DEV-83).
- **DEV-89** The sandbox shall start a session without a demo (DEV-75) on any branch whoever holds that branch's demo lock, and give it no lock.
- **DEV-90** When the session holding a branch's demo lock ends (stopped, deleted, its agent ended, it failed), the sandbox shall free the lock once the session's demo container is removed (DEV-61).
- **DEV-91** If the session holding a branch's demo lock is no longer running (the session list shows it ended, or its container is gone: a crash, a reboot), then the sandbox shall treat the lock as free, so that no lock outlives its session.

#### Host access

- **DEV-69** Unix sockets created in a container shall be reachable from the host with Docker Engine on Linux, and not through Docker Desktop's VM.
