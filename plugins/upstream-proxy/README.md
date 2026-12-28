# Upstream proxy

Lets the project's code call an API whose key it never has: the agent talks plain HTTP to a port of `127.0.0.1`, and the sandbox's credential proxy adds the credential outside the container.

It runs where the project's file names routes:

```json
{"plugins": {"upstream-proxy": {"routes": [
  {"name": "llm", "port": 8082, "upstream": "https://api.example.com", "auth": {"credential": "llm-key"},
   "allowMethods": ["POST"], "allowPaths": ["/v1/chat"], "containerEnv": {"LLM_URL": "http://127.0.0.1:8082"}}]}}}
```

| Field of a route | What it is |
|---|---|
| `auth.credential` | one of your authentications, an `api-key`, an `oauth2-client` or a `gcp-service-account` (on the sandbox's own identity at Google, which needs `roles/iam.workloadIdentityUser` on the account, or with an uploaded credential file); `header` names another header for an API key |
| `allowMethods`, `allowPaths` | what may be asked; none given: everything |
| `containers` | who reaches it: the `sandbox`, its `siblings` (a run's demo) or `both` |
| `containerEnv`, `credentialEnv` | variables that point the project's code at the proxy, and those an SDK insists on, set to a placeholder |
| `rewriteUrls`, `localUrl`, `maxBodyBytes` | how bodies are passed on |

`${VAR}` in `upstream` is taken from the sandbox's environment: name the variable with `./install.sh --env VAR`. The proxy runs in a container: an upstream on this machine has to listen on more than loopback, and is called `host.docker.internal`.

**Security.** The agent can do with a route all that the route allows: give it an account and paths no wider than the project needs. A sibling runs the agent's code too, so give the demo other access, not more.
