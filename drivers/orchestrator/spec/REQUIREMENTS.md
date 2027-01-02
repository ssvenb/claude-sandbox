# Requirements of `drivers/orchestrator`

What the orchestrator driver shall do: the actions that [the orchestrator plugin](../../../plugins/orchestrator/spec/REQUIREMENTS.md#actions) declares for an orchestrator's agent (ORC-55), and the delivery of
events to the sessions whose role wants them. What holds of more than one component is in [the root's requirements](../../../spec/REQUIREMENTS.md).

## An orchestrator's sessions

- **ORC-68** When `start_session` is asked for, the orchestrator driver shall start a chat on the project as the role, with the `branch`, `target` and `effort` that it names, else by the role's settings, and with the orchestrator's run as its parent run.
- **ORC-70** The first prompt of such a chat shall be the `task` after a line that says that an agent gives it, not a person.
- **ORC-225** If `send_message` is asked for while the session has an open question, then the orchestrator driver shall answer `conflict`, naming the question and `answer_question`, and send nothing.
- **ORC-79** If `answer_question` names a question that is not open any more, because a person answered it first for example, then the orchestrator driver shall answer `conflict` and send nothing.
- **ORC-103** When an orchestrator's run is marked as deleted, the orchestrator driver shall end the sessions that it started and have their runs marked as deleted; when its session only ends, the driver shall leave them running.

## Waiting

- **ORC-96** When `wait_sessions` is asked for, the orchestrator driver shall answer once one of the orchestrator's sessions, or of those in `ids`, has changed since `after`, at once if that was before the call; without `after`, every change since the orchestrator's first start counts.
- **ORC-97** A session shall count as changed when its status has become `question`, `idle` or `ended`, and by nothing else: not by what it writes, nor by going back to work.
- **ORC-285** When `timeout` is over, or a trigger's message (ORC-272) is sent to the orchestrator itself, before a session has changed, the orchestrator driver shall answer the wait with no session and with `after` as its `next`.

## Integration branch

- **ORC-180** An orchestrator's integration branch shall be its run's own branch (SET-78), by the same name on every project of the group.
- **ORC-181** When `create_branch` is asked for, the orchestrator driver shall have the project's action `forge.create-branch` create the integration branch there, and answer with its name and whether it was there already.
- **ORC-186** When `merge_pull_request` is asked for, the orchestrator driver shall have the project's action `forge.merge` merge that pull request into the integration branch, and answer with the merge commit.

## Triggers

- **ORC-271** While a chat runs whose role has triggers, the orchestrator driver shall watch the view of that chat's project, and it shall watch no other project.
- **ORC-272** When an event of a project comes, the orchestrator driver shall send each running chat of the project whose branch (SET-80) or target branch (SET-13) is the event's the message of each of its role's triggers for that event, once, whether it is idle or working.
- **ORC-273** The orchestrator driver shall put the event's field `name` in the place of each `{name}` in a message, and its branch in that of `{branch}`, and leave a placeholder as it is for which the event has no field.
