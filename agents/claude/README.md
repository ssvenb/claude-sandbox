# Claude Code

Anthropic's Claude Code CLI, started with every permission prompt off, in a terminal or behind the web UI's chat.

**What it runs with.** Either your Claude login: the dashboard's **Sign in to Claude Code** runs `claude auth login` in a container of its own, and the sandbox keeps the login it leaves, for every run on this machine.
Or a `claude-token` authentication (`claude setup-token`), which a profile names. Nothing of your own `~/.claude` is read:

```json
{"groups": ["work"], "agents": {"claude": {"profiles": [{"name": "team", "auth": "team-token"}]}}}
```

| Setting | Of | What it is |
|---|---|---|
| `auth` | profile | the token; not needed once you are signed in |
| `env` | profile | variables Claude Code runs with. They enter the container: no secrets |
| `mcp` | role, per project group | the claude.ai connectors that a run may reach, with your login; none by default |

A role may name the model and the reasoning effort.

Behind a proxy that opens TLS the first sign-in cannot build the image: start with a token.

**Security.** The login and the token enter no container that runs Claude Code: the credential proxy adds them to its requests, refreshes the login before it lapses, and lets through only the connectors that the role names.
