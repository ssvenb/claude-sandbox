# Requirements of `plugins/orchestrator`

What the orchestrator plugin shall do. What holds of more than one component is in [the root's requirements](../../../spec/REQUIREMENTS.md). The plugin makes a run an **orchestrator**: its agent
gets work done by sessions that it starts on the projects of its project group. It only declares the actions for that; the [orchestrator driver](../../../drivers/orchestrator/spec/REQUIREMENTS.md) does them.

## Who orchestrates

- **ORC-03** A role shall orchestrate a project group where its settings for that group enable the orchestrator plugin, and nowhere else.
- **ORC-231** An orchestrator's actions shall reach every project of its project group, whether its run was started on the group or on one of the group's projects.
- **ORC-73** The setting `roles` shall name the roles that an orchestrator may start sessions as, every role where it is empty, but never one that orchestrates the same group.
- **ORC-160** The setting `maxSessions` shall say how many of an orchestrator's sessions may run at once, a whole number from 1 to 50, 3 by default.

## Actions

- **ORC-55** The orchestrator plugin shall declare these actions for `agent`, each done by the orchestrator driver; `id` is a run's ID:

| Action | Arguments | Does and answers |
|---|---|---|
| `group` | | the group's projects, the roles that may be started, each with its description, and `maxSessions` |
| `start_session` | `project`, `role`, `task`, `branch?`, `target?`, `effort?` | starts a session (ORC-68); its run ID and its branch |
| `list_sessions` | | every run whose parent run is the orchestrator's, also those that ended or are marked as deleted: ID, project, role, branch and status |
| `read_session` | `id`, `after?` | the status, the open question, the conversation's events from the index `after` on, and `next`, the `after` of the next call; an event that may still grow comes again |
| `wait_sessions` | `after?`, `ids?`, `timeout?`, 0 to 600 s, else 600 | waits for a change (ORC-96); the ID and status of each session that changed, and `next`, the `after` of the next call |
| `send_message` | `id`, `text` | gives the session a prompt |
| `answer_question` | `id`, `question`, `answers` | answers the session's open question |
| `interrupt_session` | `id` | interrupts what the agent does; the session goes on |
| `stop_session` | `id` | ends the session |
| `resume_session` | `id` | resumes a run that ended or is marked as deleted, with its conversation |
| `delete_session` | `id` | ends the session and marks its run as deleted; its branch and its pull request stay |
| `create_branch` | `project` | creates the integration branch there (ORC-181) |
| `merge_pull_request` | `project`, `number` | merges the pull request into the integration branch (ORC-186) |

- **ORC-114** The orchestrator plugin's briefing shall tell the agent that its sessions do the work and know nothing of its conversation, and that it waits for them with `wait_sessions`, handing on the last `next`, and not by sleeping or asking again and again.
