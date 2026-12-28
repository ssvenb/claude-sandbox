# Requirements of `drivers/orchestrator`

What `drivers/orchestrator` shall do. What holds of more than one component is in [the root's requirements](../../../spec/REQUIREMENTS.md).

## Services

### The services' containers

- **STK-43** The orchestrator driver shall run as one container of the stack, `orchestrator`, from the image that STK-38 gives it (STK-30).

## Plugins

### orchestrator

#### Delegation service

- **ORC-76** The orchestrator driver shall run as one long-running process per user, in its container (STK-30), and shall use the services through the driver interface alone.
- **ORC-183** The orchestrator driver shall run no plugin code for `create_branch` and `merge_pull_request`: it shall ask for the forge operations through the driver interface (`views.provided`, PLG-58), which has the polling service run the providing plugin's function.
- **ORC-299** If another orchestrator driver is connected to the delegation service already, then the orchestrator driver shall stop with an error message and exit status 1, having taken no request and delivered no event, leaving that one running.
- **ORC-300** When the orchestrator driver starts, and whenever its connection to the delegation service has ended, the orchestrator driver shall connect to the delegation service, trying again at least every 2 s until it answers, and deliver no event (ORC-272) while it is not connected.
- **ORC-301** The orchestrator driver shall take its environment from the environment file, and refuse to start without a sound one, as INST-90, INST-91 and INST-94 say.
- **ORC-270** The orchestrator driver shall take a session's triggers from its role's `triggers` in `roles.json` as they were when the session started or was last resumed, and keep them in the session's run's record (SET-82), so that a later edit of the role, and a restart of the orchestrator driver, change them only for sessions started or resumed after it.
- **ORC-271** The orchestrator driver shall watch every session of the sandbox service, not only those an orchestrator started, whether or not an orchestrator run is open, and, while a project has a live session (one that has not ended) whose triggers (ORC-270) are not empty, subscribe to that project at the polling service (POLL-16) and want its sources, naming no plugin, no source and no interval (POLL-06).
- **ORC-272** When the polling service sends the orchestrator driver an event of a project (POLL-40), the orchestrator driver shall send each live session of that project one of whose branches (ORC-284) is the event's branch the message of each of its triggers (ORC-270) whose `event` is the event's name, filled as ORC-273 says, once for each such trigger, also where its own branch is its target branch, in the order of its triggers, at once through the sandbox service's prompt (`held.prompt`), whether the session is idle or mid-turn, each time an event comes, also where it sent that session an event of the same name, branch and fields before, keeping nothing of the event in the session's run's record.
- **ORC-273** The orchestrator driver shall fill each `{<name>}` in a trigger's message with the event's field `<name>`, and `{branch}`, where the event has no field of that name, with the event's branch, each inserted as ORC-283 says and each placeholder once: a placeholder the event has no field for stays as written, and a `{…}` in a field's value is not filled.
- **ORC-274** If an event's branch is one of the branches (ORC-284) of an ended session of the event's project and that session's triggers have an entry for the event's name, then the orchestrator driver shall send that session nothing, resume nothing and keep nothing of the event in its run's record, and write to its log (its standard error) the session's id, the event's name and its branch, without the message's text.
- **ORC-284** The orchestrator driver shall take as a session's branches, for the events of its run's record's project (SET-82), the branch its run's record works on (SET-82) and its run's target branch as that record keeps it (SET-88), and no other (for an orchestrator's session, none of the branches of the sessions it started); where the record marks the target as the repo's default branch, it shall take the branch the project's view, as the polling service last sent it to the orchestrator driver (POLL-16), marks as the repo's default branch among its `branches`, naming no plugin; and where the record keeps no target branch (a run created before SET-88), or the view marks no branch or more than one as the default branch, it shall take the branch the record works on alone.
- **ORC-275** If a role's `triggers` in `roles.json` is not a list, or an entry of it is not an object holding exactly a non-empty string `event` and a non-empty string `message`, then the orchestrator driver shall take none of those entries as a trigger, write a warning to its log naming the role and each such entry's index (or that `triggers` is not a list), and take the role's other entries.
- **ORC-276** The orchestrator driver shall treat an event's name as an opaque string: it shall compare it with a trigger's `event` for equality alone, interpret no name and apply no condition of its own, and run no plugin code to deliver it.
