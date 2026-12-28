# Claude Code

Anthropic's Claude Code CLI, started with every permission prompt off, in a terminal or behind the web UI's chat.

**What it runs with.** Either your login on this machine: the web UI's **Sign in to Claude** runs Claude Code in a container of its own and writes the login into `~/.claude`; one that you made with `claude auth login` serves too.
Or a `claude-token` authentication (`claude setup-token`), which a profile names:

```json
{"groups": ["work"], "agents": {"claude": {"profiles": [{"name": "team", "auth": "team-token"}]}}}
```

| Setting | Of | What it is |
|---|---|---|
| `homeMount`, `homeDir` | this machine | on by default: each run has a copy of your `~/.claude` (or of `homeDir`), without its login; nothing of the copy comes back |
| `auth` | profile | the token; not needed with your login |
| `env` | profile | variables Claude Code runs with. They enter the container: no secrets |
| `mcp` | role, per project group | the claude.ai connectors and the MCP servers of your `~/.claude.json` that a run may reach; none by default |

A role may name the model and the reasoning effort.

- After changing `homeDir`, run `./install.sh` again. What you change in `~/.claude.json`, an MCP server that you add on this machine say, counts from the next `./install.sh` or restart of the machine on: the sandbox has that file as it was then.
- Behind a proxy that opens TLS the web UI's first sign-in cannot build the image: sign in with your own Claude Code on this machine, or start with a token.

**Security.** Your login, the token and the MCP servers' own tokens stay on this machine: the credential proxy adds them to Claude Code's requests, and lets through only the servers and connectors that the role names.
