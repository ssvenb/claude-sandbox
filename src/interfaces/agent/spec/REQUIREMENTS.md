# Requirements of `src/interfaces/agent`

What `src/interfaces/agent` shall do. What holds of more than one component is in [the root's requirements](../../../../spec/REQUIREMENTS.md).

## Settings

### Sandbox and agent settings

- **SET-70** Where a plugin provides the agent's credentials (`agent_auth_provide`), the run has no profile or its profile sets no `auth`, and the agent service keeps no login of the agent (AGS-08), an agent that has a sign-in (AGT-92) shall leave its credentials to that plugin, adding none of their own.

## Agents

- **AGT-01** The sandbox shall run exactly one agent in a run's container: the run's agent (SET-48, SET-54), which the host hands the run's stages as `AGENT`.
- **AGT-03** The sandbox shall support each agent that has a directory under `agents/`, whose manifest names the npm package of its CLI (`npmPackage`).
- **AGT-04** When the image is built, the sandbox shall ship every agent's files in the image but run only the selected agent's `install.sh`, so that an unused agent's binaries stay out of the image.
- **AGT-05** The sandbox shall give the images of two agents' sessions of the same project or project group different tags (INST-33), so that a session of one agent neither rebuilds nor replaces the image of another's.
- **AGT-89** The sandbox shall start each run's container with an init process as its PID 1 (Docker's `HostConfig.Init`), which reaps every process of the container whose parent has exited, so that no exited process of the container stays a zombie while the run goes on.

### The agent interface

An agent's host side is Python: its `agent.py`, whose `register(api)` declares its host hooks, as a
plugin's `plugin.py` does. Its container side stays shell (`install.sh`, `agent-init.sh`, `launch.sh`).
See [ARCHITECTURE.md](ARCHITECTURE.md#agentpy--registerapi).

- **AGT-74** The sandbox shall call the running agent's `agent.py` `register(api)` and take the agent's host hooks from what `register` registered alone.
- **AGT-75** When a run starts, the sandbox shall run the agent's home hooks (`api.on_home`) before any plugin's host stage.
- **AGT-76** When every enabled plugin's host stage is done, the sandbox shall run the agent's host hooks (`api.on_start`), before the functions registered with `after_host_stages` (PLG-19).
- **AGT-77** The sandbox shall give the agent's home and host hooks the same `run` it gives a `plugin.py`'s host hooks (PLG-21: `pass_env`, `pass_value`, `pass_volume`, `pass_files`, `on_exit`, `after_host_stages`, `credential_proxy_serve`, `die` and the rest), each with the same effect, but for those that are a plugin's alone, which the services refuse the agent (`plugin_volume`, `delegation_serve`, `agent_auth_provide`), plus `agent_auth_provided` (whether a plugin called `agent_auth_provide` in this run).
- **AGT-78** When a sign-in of the agent on the dashboard has succeeded, the sandbox shall run the agent's after-sign-in hooks (`api.after_sign_in`), if it registered any.
- **AGT-79** When a run is deleted for good (SVC-53, SVC-57: its last session deleted and nothing keeping it), the sandbox shall run the agent's forget-run hooks (`api.forget_run`) with the run's RUN_ID, if it registered any.
- **AGT-80** If the agent's `agent.py` has no `register(api)`, or its `register(api)` or one of its home or host hooks raises an exception or calls `die`, then the sandbox's run shall stop the run before the run's container starts, with an error message naming the agent and the exception's message (or the missing `register(api)`).
- **AGT-81** If an agent's after-sign-in or forget-run hook raises an exception, then the sandbox shall report the hook as failed, naming the agent and the exception's message, and leave the sign-in signed in and the run deleted.
- **AGT-82** Every agent under `agents/` shall have its host side in its `agent.py` alone: none shall have a `home.sh`, `host.sh`, `after-sign-in.sh` or `forget-run.sh`.
- **AGT-83** If an agent has a `home.sh`, `host.sh`, `after-sign-in.sh` or `forget-run.sh`, then the sandbox shall refuse to load it, naming the file and saying that an agent's host side is its `agent.py`.
- **AGT-92** If an agent's manifest declares a `signIn` without a `login` (the path of its login file below its container's home), a `login` that is absolute or holds `..`, a `signInCode` other than `asked` (the default) and `shown`, or a `userFiles`, then `tests/unit/test_manifests.py` shall fail, naming the manifest and the key.
