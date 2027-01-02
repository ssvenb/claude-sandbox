# Requirements of `src/services/sessions`

What the sessions service shall do. What holds of more than one component is in [the root's requirements](../../../../spec/REQUIREMENTS.md). It is the one service that
starts containers: a run's agent container and its sidecars.

## Sessions

- **SBX-67** When a driver starts a run, naming a project or a project group, a role, what else the [driver interface](../../../interfaces/driver/spec/REQUIREMENTS.md) lets it choose, and the first prompt, the sessions service shall, in this order, have a job work out the run's plan, write the run's part of the policy, have its tokens minted, build its image, start the sidecars that start with the run, and start the agent's container.
- **SBX-89** What the start, the end and the deletion of a run take of another service, the sessions service shall have done by a job, since no service calls another.
- **SBX-68** If one of the steps of SBX-67 fails, then the sessions service shall start none of the later ones, remove what the earlier ones started, and end the session with an error message naming the step and why.
- **SBX-69** If a run is resumed or a run is started on it while a session of it runs, then the sessions service shall answer `conflict`, naming that session.
- **INST-02** When a driver that shows a session goes away, the sessions service shall keep the session running.
- **INST-05** When the agent's program ends, the sessions service shall end the session with its exit status.
- **SBX-70** When a driver stops a session, the sessions service shall send the agent's program SIGTERM and end its container 10 s later at the latest.
- **SBX-71** When a session ends, however it does, the sessions service shall end its sidecars with SIGTERM and, 30 s later, SIGKILL, and then remove its containers and its networks, also where the service was away when the session ended.
- **SBX-10** When the sessions service starts again, it shall take up every session whose agent container runs, with nothing that the agent printed lost or doubled, and end each whose container is gone.
- **SBX-60** The sessions service shall keep the last 1 MiB of the log of each container of a session until the session is deleted, and answer a driver with it.

### Chats

- **SBX-72** The sessions service shall keep a chat's conversation, as the events of the agent's chat bridge give it, and answer a driver that shows the chat with all of it and then with each event.
- **SBX-44** When the sessions service has accepted a prompt, it shall have it reach the agent once and in the order of acceptance, also where the service starts again meanwhile, unless the session ends first.
- **SBX-45** If a session ends before its agent has confirmed a prompt, then the sessions service shall mark the prompt in the conversation as not delivered, and hand it to the agent when the run is next resumed as a chat.
- **SBX-90** When a driver answers a question of the agent's, interrupts it or picks another model or effort, the sessions service shall hand that to the agent's chat bridge, the first answer to a question alone, and answer a later one with `conflict`.
- **SBX-61** While a question of the agent's is open, the sessions service shall give the session's status as `question`, and else as `starting`, `working`, `idle` or `ended`.

## The agent's container

### Image

A plugin, the agent and the project's settings each declare what goes into a run's image and what runs at its start.

- **SBX-73** The sessions service shall build a run's image in this order: the sandbox's base, the agent's program, the packages that are declared, each by its package manager (`apt`, `npm`, `pip`) and its name alone, and the build commands that are declared, each run as root by a shell.
- **INST-31** When a run starts and its project or project group has no image that was built from the same base, packages, commands and files, the sessions service shall build one, on the newest base image that there is, and else start the run on the one there is.
- **SBX-74** If a package cannot be installed or a build command ends with another status than 0, then the sessions service shall end the session with the last 20 lines that the build printed.
- **INST-32** The sessions service shall build one image at a time and tell a run that waits that it does.
- **INST-136** When an image was built or a session has ended, the sessions service shall remove each image that it once built, that no container uses, and that is not the newest of its project, project group, sidecar or agent's sign-in or whose project or group is gone.
- **PS-09** The base image shall have what a fresh Debian has, `sudo`, `git`, `jq`, a Docker of the container's own, and a Node.js of the sandbox's own that is not on the agent's PATH.

### Start

- **SBX-75** When the agent's container starts, the sessions service shall have it start the container's own Docker and then run the start commands that are declared, in this order: the plugins' by priority and then name, the project's, the agent's, and then the background ones; each in a process of its own, as the agent's user, in `/workspace`, and then the agent's program.
- **SBX-76** If a start command that is no background one ends with another status than 0, then the session shall end with an error message naming the command and its last 20 lines, unless the command is declared as one that only warns: then the agent shall start and be told which command failed.
- **SBX-77** Where a start command is declared as a background one, the next one shall not wait for it, and it shall be started again 5 s after it ended.
- **SBX-78** The agent, every start command and a sidecar of the run's own image shall have the variables that the plugins, the agent and the project's settings declare; if two of them declare one variable with different values, then the sessions service shall refuse the run, naming both.
- **SBX-79** The sessions service shall hand the agent one briefing: the role's text, then each plugin's, and then which start commands ran and which failed.
- **SET-36** The agent's user shall have NAME's uid in the container.

### Workspace, data and home

- **MIR-01** The sessions service shall give each run a volume of its own at `/workspace`, empty at the run's first start, and keep it until the run is deleted for good.
- **DM-01** Where the project's settings say `data`, the sessions service shall mount the project's data, one volume for all its runs, at `/data`, read-only where they say so.
- **DM-06** When a project is deleted, the sessions service shall remove the project's data with it.
- **DM-05** The README and the setting's description shall say that an agent finds in `/data` whatever the agent of an earlier run of the project left there.
- **AGS-02** The sessions service shall give each run a volume of its own for the agent's home, and keep it until the run is deleted for good.

### An agent's sign-in

- **SBX-57** When a driver starts an agent's sign-in, the sessions service shall run the agent's sign-in command in a container made from that agent's image, with an outbound network, no cable and nothing of a run's, answer the driver with the link and the code that it prints, and hand it the code that the user types in.
- **USR-23** When a sign-in has succeeded, the login that it left shall be the one that the tokens service keeps for the agent, and the container shall be gone; if it left none, the login that there was shall stay.

## Sidecars

- **SBX-80** The sessions service shall start, for a run, the sidecars that its plugins and its agent declare, each with its name, its image (the run's own, one by its name, or a recipe that the service builds), its command, its mounts (`workspace`, `data`, a volume of its own, each read-only or not), the tokens and authentications that it is handed, what it needs of SEC-166, whom it serves and at which port, when it starts, and whether it has an outbound network.
- **SBX-92** If a sidecar's name is not 1 to 30 lowercase letters, digits and `-`, or another sidecar of the run has it, then the sessions service shall refuse the run, naming it.
- **SBX-81** A sidecar shall serve exactly one of: `user` (the web UI shows it), `agent`, `gateway` (it is the target of a route) and the name of another sidecar of the same plugin.
- **SBX-82** A sidecar shall start, as it declares, with the run, when it is first asked for, or when an action of its plugin asks for it.
- **SBX-83** When a plugin's action asks for one of its sidecars, the sessions service shall start it with the arguments that the action gives, or answer with the one that runs already, and, asked so, end it or answer with its state and its log.
- **SBX-84** A sidecar shall be ready once it accepts a connection at the port it serves; if it is not within the time that it declares, 60 s where it says nothing, then the sessions service shall end it and answer `failed` with the last 20 lines of its log.
- **SBX-85** If a sidecar ends by itself, then the sessions service shall show that with its exit status and last 5 lines, leave the session running, and start it again only when it is asked for.
- **SBX-37** The sessions service shall keep a sidecar's own volume across its starts until the run is deleted for good.

## Settings

- **CFG-29** The sessions service shall keep the settings of this machine, the project groups, the projects and the roles, and change one only by a save or an import.
- **USR-19** When a driver saves a setting, the sessions service shall check it in a job against what the manifests declare and keep it whole, or refuse it, naming what is wrong.
- **USR-27** A changed setting shall hold for each session that starts after it, and for none that runs.

## Kept runs

- **SBX-17** The sessions service shall keep a record of each run: its project or project group, role, agent, parent run, own branch, target branch, when it was last started, and whether it is deleted.
- **SBX-91** When a driver deletes a session that still runs, the sessions service shall stop it first.
- **SVC-54** When the last session of a run is deleted, the sessions service shall mark the run as deleted and keep everything else of it, so that it can be resumed.
- **SVC-66** When a run that is marked as deleted is resumed, the sessions service shall take the mark away.
- **SVC-53** When the sweep asks for it, the sessions service shall delete a run for good that is marked as deleted: its record, its volumes and its conversation; if it is not marked, then it shall answer `conflict` and delete nothing.

## The policy

- **SBX-86** When a run starts, the sessions service shall put together its grants: each action, route, token and sidecar that its enabled plugins and its agent declare, less those that its role's settings deny for the project group.
- **SBX-87** The sessions service shall write the policy from the grants of the runs that are open, what each driver's manifest names, and the fixed rules of [ARCHITECTURE.md](../../../../spec/ARCHITECTURE.md#the-policy), into the gateway's files, before a container that it concerns starts, and take a run's part out once its containers are gone.
- **SBX-88** When the gateway's container has been started anew, the sessions service shall connect it to every cable within 10 s.
