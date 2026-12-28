# GitHub Copilot

GitHub Copilot CLI, started with every tool, path and URL approved beforehand, in a terminal or behind the web UI's chat.

**What it runs with.** Either the login that `copilot login` stored on this machine, where it is in `~/.copilot/config.json` as plain text (`"storeTokenPlaintext": true` where a system keychain would take it), or a `copilot-token` authentication that
a profile names: a fine-grained personal access token with the permission *Copilot Requests*, or a Copilot or `gh` OAuth token. A GitHub App's installation token does not work.

```json
{"groups": ["work"], "agents": {"copilot": {"profiles": [{"name": "team", "auth": "copilot-pat"}]}}}
```

| Setting | Of | What it is |
|---|---|---|
| `homeMount`, `homeDir` | this machine | on by default: each run has a copy of your `~/.copilot` (or of `homeDir`), without its login; nothing of the copy comes back |
| `auth` | profile | the token; not needed with your login |

It takes no model and no effort from a role: they are picked in the chat. After changing `homeDir`, run `./install.sh` again.

**Security.** The token stays on this machine: the credential proxy adds it to Copilot's requests.
