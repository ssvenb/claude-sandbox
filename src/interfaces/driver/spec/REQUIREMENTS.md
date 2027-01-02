# Requirements of `src/interfaces/driver`

What the driver interface shall do: it is what every driver starts and shows sessions by, and it works out what a run is. What holds of more than one component is in
[the root's requirements](../../../../spec/REQUIREMENTS.md).

## Drivers

- **CMP-23** A driver's manifest, `driver.json`, shall declare its containers, its options of install.sh, and each operation of a service, each action and each kind of sidecar that it may reach.
- **DRV-01** If a driver asks for an operation that its manifest does not declare, then it shall get `refused`.
- **DRV-02** The driver interface shall give every driver the same functions, so that what one starts any other can show, resume and stop.

## Settings

A setting belongs to this machine, a project group, a project or a role. A project belongs to one group; a role has a part of its settings for each group.

- **SET-30** The driver interface shall take the settings that there are from the core's own list and the manifests of the plugins and agents, each with its type, its scope, its default and its description, and a form shall show what they declare.
- **CFG-18** If a setting is set in another scope than it declares, is not declared at all, or has a value of another type, then it shall be refused, naming it and where it belongs.
- **CFG-19** If a project names no group or one that there is not, then it shall be refused.
- **SET-89** A project's settings shall have `repo`, a git URL or none, `packages`, `buildCommands`, `startCommands`, `variables` and `data`, all optional.
- **SET-90** If a name in `packages` holds anything but letters, digits and `@._+:/~^=<>-`, then it shall be refused.
- **SET-46** An agent shall have profiles on this machine, each with a name, an authentication or none for its login, and a version of its program or none for the newest; a project group shall name its agent and the profile.
- **SET-57** A role's settings for a project group shall have the model, the reasoning effort, the target branch, the plugins' settings of that scope and `deny`, the names of actions, routes, tokens and sidecars that the role does not get.
- **SET-91** A role shall have a name, a description, a briefing and `triggers`, a list of entries, each with the name of an `event` and the `message` that a session of the role gets when it comes, neither of them empty.
- **SET-64** If a role sets a model or an effort for a group whose agent does not take one, then it shall be refused.

## Runs

- **SET-78** When a run is created, the driver interface shall give it a run ID of 6 hexadecimal digits that no other run has and a branch of its own, `<prefix>/<yyyymmdd>-<run ID>`, its prefix the project group's or else the agent's.
- **SET-80** The branch that a run works on shall be the one that it was started on, where a driver named one, else its own.
- **SET-13** A run's target branch shall be the one that it was started with, else its role's for the project group, else the repository's default branch.
- **SET-54** When a run is resumed, it shall have the project, the role, the agent, the branches and the parent run that it was created with, and the model and the effort that it last had.
- **CFG-04** The agent's container shall have the repository's URL, the run's branch, its target branch and its run ID as `REPO_URL`, `RUN_BRANCH`, `TARGET_BRANCH` and `RUN_ID`.
- **CFG-05** Where a project has no repository, or a run is a project group's own, `/workspace` shall be an empty git repository without a remote.

## The sweep

The sweep is a driver without a user: it deletes for good what nobody needs any more.

- **SVC-57** Once an hour, and within 60 s after a run was marked as deleted, the sweep shall have each run that is marked as deleted deleted for good, in every service, unless SVC-59 or SVC-58 keeps it.
- **SVC-59** The sweep shall keep a run while the view of its project has an item that is not done on its branch (an open pull request), or a run that it started is there.
- **SVC-58** If a run has a project whose view is not there, or one of its sources failed last, then the sweep shall keep the run until the next time.
