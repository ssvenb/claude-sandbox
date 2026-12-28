# Orchestrator

Gives the agent of an orchestrating run tools, an MCP server, to start sessions on the projects of its project group and to steer them: read their conversations, wait for them to change, message them, answer their questions,
interrupt, stop, resume and delete them.

A role orchestrates a group where `roles.json` says so, with this plugin on beside it:

```json
{"lead": {"briefing": "…", "groupSettings": {"work": {"orchestrates": true, "plugins": {"orchestrator": {"enabled": true, "maxSessions": 3, "roles": ["coder", "reviewer"]}}}}}}
```

It is started as a run of the group, which has no repository of its own: `claude-sandbox --group work --role lead`, or the role and the group in the dashboard's start box.

| Setting | What it is |
|---|---|
| `maxSessions` | how many of the sessions it started may run at once (3) |
| `roles` | the roles it may hand out; all but its own by default |

The sessions it starts are ordinary ones, marked with their parent. They run on when it stops, are deleted with it, and a resumed orchestrator finds them again. What it asks is done by the driver `drivers/orchestrator`, a container of the
sandbox's: its lines are in `sudo journalctl -t claude-sandbox-orchestrator`.

**Security.** Each request is checked against the group, the roles and the limit above before anything is started. A role it may hand out is a privilege it holds: one that may start a role that merges can have merged what its other sessions wrote.
