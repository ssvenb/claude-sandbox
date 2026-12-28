# GitHub Copilot

GitHub Copilot CLI, started with every tool, path and URL approved beforehand, in a terminal or behind the web UI's chat.

**What it runs with.** Either your Copilot login: the dashboard's **Sign in to GitHub Copilot** runs `copilot login` in a container of its own, shows the code to type in at GitHub, and the sandbox keeps the login it leaves, for every run on this machine; once it has
lapsed, sign in again. Or a `copilot-token` authentication that a profile names: a fine-grained personal access token with the permission *Copilot Requests*, or a Copilot or `gh` OAuth token. A GitHub App's installation token does not work. Nothing of your own `~/.copilot` is read.

```json
{"groups": ["work"], "agents": {"copilot": {"profiles": [{"name": "team", "auth": "copilot-pat"}]}}}
```

| Setting | Of | What it is |
|---|---|---|
| `auth` | profile | the token; not needed once you are signed in |

It takes no model and no effort from a role: they are picked in the chat.

**Security.** The login and the token enter no container that runs Copilot: the credential proxy adds them to its requests.
