# DeepSeek

DeepSeek Harness (`dsh`), on DeepSeek V4 Pro unless the role names another model, with every tool, path and command approved beforehand. It has no terminal interface: it runs as a web chat alone (the web UI, or `run.sh --chat`).

It needs an API key from platform.deepseek.com, an `api-key` authentication that a profile names:

```json
{"groups": ["work"], "agents": {"deepseek": {"profiles": [{"name": "team", "auth": "deepseek-key"}]}}}
```

| Setting | Of | What it is |
|---|---|---|
| `auth` | profile | the API key |
| `apiUrl` | profile | another endpoint that serves DeepSeek's API, a gateway's say, with its path; `https://api.deepseek.com` by default. The key goes there |

**Security.** The key stays on this machine: the credential proxy adds it to the requests, and lets through only the API's own paths.
