# Architecture of `src/services/poll`

How `src/services/poll` is built. How the components stand together, and the rules, are in [the root's](../../../../spec/ARCHITECTURE.md).

## The polling service

```
 web UI server ───────┐  driver interface `views` (the driver alone):
 another driver ──────┘  hello · get · subscribe · want · refresh · action · status · suggest   (the service interface's wire)
                         provided(project, name, arg): the one enabled provider's action (PLG-58)
                         subscribe streams the view and, beside it, the project's events {name, branch, fields}
          ▼
 polling service (L3, a container of the stack)   at its address (poll)
   cache per project (memory) · schedule: min(interval, open wants) · compose.py: priority → map
          │ jobs of the stack's executor (JOB-01), each in a session of its own:
          │   catalog P, action P PLUGIN NAME ARG, status, suggest: a short-lived job each
          │   worker P PLUGIN NAME: one long-lived job worker per source of a project with open wants,
          │     its calls one at a time · a timeout kills that worker alone
          │   after a new catalog, old workers finish their running call and end
          │   leftover processes looked for by the job's supervisor only when a job or worker ends or is killed (POLL-36)
          │   a source with an events function: after a call that answers, fn(previous, current) in the same
          │     worker; previous kept in memory across a new catalog (none after a restart or a first poll: no call);
          │     its events, those its manifest declares alone, sent once to the project's subscribers
          ▼
 views.py job: catalog P · worker P PLUGIN NAME · action P PLUGIN NAME ARG · status P PLUGIN · suggest PLUGIN GROUP
          ▼
 plugin.py  (supervised by in_process; as plugin:<name>: view.token → credentials, view.data → plugin data)
```

| Op of stage 3 | Takes → answers |
|---|---|
| `status` | `project`, `run_id`, `session`, `url`, `status`, `before` → nothing, once each status command has run (POLL-44) |
| `suggest` | `plugin`, `group`, `value` (the setting's value, a JSON text) → the JSON object the plugin's program prints (POLL-45) |

**Whether a project is there** the service cannot know itself, since the sandbox service keeps the projects and no service asks another. The stack's executor says so, a version `null` meaning that it is not:

| When | By |
|---|---|
| a request names a project the service does not poll (POLL-48) | [the worker `watch`](../../../interfaces/driver/spec/ARCHITECTURE.md#the-worker-watch): `{"look": "project:<name>"}`, once the name is a sound one. `null`: refused (POLL-25), and nothing else runs for the name. Without an executor for 10 s: `failed` (JOB-06) |
| the service polls the project (POLL-27) | the same worker's `{"changed": "project:<name>", "version": null}`; for the group's or this machine's settings that is a change like any other |
| a catalog is made meanwhile (POLL-27) | the job `catalog`, also as it fails: `null` for the project in its `files`. That is a project gone, not a catalog that failed (POLL-30) |

A project that is polled needs no `look`, so `get` is answered from memory as ever (POLL-14); one that is gone is polled no longer, so the next request that names it asks anew.
