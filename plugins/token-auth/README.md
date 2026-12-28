# Authentication methods

Mints every short-lived token of the sandbox on this machine, from what never enters a container, and hands them to the plugins that ask for one.

| Kind | Minted from | What a run has |
|---|---|---|
| `github-app` | a GitHub App's private key (`appId`, `privateKeyFile`, `host` for a GitHub Enterprise Server) | a token for its repository, and one for every repository of the App, read-only but for issues; each lives an hour and is renewed every 40 minutes |
| `gcp-service-account` | the sandbox's own identity at Google (the menu General says how to register it), which needs `roles/iam.workloadIdentityUser` on the account, or a credential file uploaded for the authentication, which needs `roles/iam.serviceAccountTokenCreator` on it or is the account's own (`serviceAccount`, `project`, `credentialFile`) | the account as the container's ambient Google identity |

It runs where its settings name a token. A run has its role's, per project group (`roles.json`); what runs without a role, the dashboard's lists, the group's own (the group's file). Neither is ever used for the other.

```json
{"coder": {"briefing": "…", "groupSettings": {"work": {"plugins": {"token-auth": {"tokens": [{"kind": "github-app", "auth": "coder", "access": "write"}]}}}}}}
```

```json
{"plugins": {"token-auth": {"hostTokens": [{"kind": "github-app", "auth": "coder", "access": "read"}]}}}
```

| Field of an entry | What it is |
|---|---|
| `auth` | one of your authentications of that kind, kept in the web UI's settings |
| `access` | `write` (the default), `merge`, `review` or `read` |
| `permissions` | the token's repository permissions one by one, in place of `access` |
| `allowedPaths`, `deniedPaths` | glob patterns of the paths that a push may and may not change |

A token never gets more than the App is installed with.

**Security.** The private key and the credential enter no container of the agent's; the container sees the current tokens alone. The path patterns are a guardrail that the branch guard checks, which `git push --no-verify` skips; `access` and `permissions` are GitHub's to
enforce.
