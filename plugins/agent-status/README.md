# Agent status

Shows whether the agent is working, idle or waiting on a question, outside the session too:

- The terminal that `run.sh` runs in gets the state as a user variable, `agent_status` (iTerm2 and WezTerm show it; other terminals ignore it).
- A webhook gets a JSON POST, with a link to the session, when a session that the web UI runs goes idle or needs you.

It works by hooks in the agent's managed settings, so it runs only with an agent whose manifest has the feature `settings-hooks`, and is left out, without an error, with any other.

Switched on per project, in the project's file:

```json
{"plugins": {"agent-status": {"enabled": true, "webhook": "https://hooks.slack.com/services/…"}}}
```

| Setting | What it is |
|---|---|
| `webhook` | the URL that is told; none: nobody is |
| `webhookType` | `generic` (the default): `{text, content, project, run_id, status, url}`, which Slack, Mattermost and Discord show; `google-chat`: `{text}` alone |

The post is made on this machine, not in the container.
