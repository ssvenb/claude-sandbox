# Requirements of `plugins/token-auth`

What the token-auth plugin shall do: it says which short-lived tokens of GitHub and Google a run gets, and mints them. When they are minted, kept and handed over is
[the tokens service's](../../../src/services/tokens/spec/REQUIREMENTS.md). What holds of more than one component is in [the root's requirements](../../../spec/REQUIREMENTS.md).

## Which tokens

- **TOK-75** The plugin shall declare these types of authentications (AUTH-12):

| Type | Fields |
|---|---|
| `github-app` | `appId`, `privateKeyFile`; optional `host`, that of a GitHub Enterprise Server |
| `gcp-service-account` | `serviceAccount`, the account's email; optional `project`, else the one in that email, and `credentialFile` (AUTH-43), else the sandbox's own identity (AUTH-39) |

- **SET-19** A role's setting `tokens` for a project group, and a project group's setting `hostTokens`, shall each be a list with at most one entry of each kind, of these fields:

| Field | Of | Value |
|---|---|---|
| `kind` | both | `github-app` or `gcp-service-account` |
| `auth` | both | the name of an authentication of that type |
| `access` | `github-app` | `write`, the default, `merge`, `review` or `read` (TOK-36) |
| `permissions` | `github-app` | a map of GitHub's repository permissions to `read` or `write`, in place of `access` |
| `allRepositories` | a role's `github-app` | `read` or `issues`; unset, the run has no such token (TOK-33) |
| `allowedPaths`, `deniedPaths` | a role's `github-app` | glob patterns of the paths that a push may and may not change (TOK-40) |

- **TOK-60** The plugin's briefing shall name, for each token of the run, its file and what it may do: a GitHub token's repositories and permissions, a Google token's service account and project.

## GitHub

- **TOK-21** Where a run or a project has a `github-app` entry and a repository, the plugin shall mint `github-token`, a token of 1 h for that repository alone, from the App's installation that owns it.
- **TOK-36** `github-token` shall have `metadata: read` and the entry's `permissions`, or, where these are unset, what its `access` names:

| `access` | Write | Read |
|---|---|---|
| `write` | contents, pull requests, issues, actions, workflows | checks, statuses |
| `merge` | contents, pull requests | issues, actions, checks, statuses |
| `review` | pull requests | contents, issues, actions, checks, statuses |
| `read` | | contents, pull requests, issues, actions, checks, statuses |

- **TOK-13** If the App's installation does not grant a permission that a token is to have, then the mint shall fail, naming each such permission and the installation, and no token with less shall be minted in its place.
- **TOK-33** Where a role's entry has `allRepositories`, the plugin shall mint `github-token-all` for its runs, for every repository of that installation, or of the App's first where the run has no repository, with what `access: read` names and, for the value `issues`, write on issues.
- **TOK-40** Where a role's entry gives write on contents, the agent's container shall have its `allowedPaths` and `deniedPaths`, one pattern a line, as `PUSH_PATHS` and `PUSH_DENIED_PATHS`.
- **TOK-43** The form of a `github-app` entry shall list GitHub's repository permissions by their readable names, each as none, read or write, show what `access` gives while `permissions` is unset, and set `permissions` at the first change.

## Google

- **TOK-28** Where a run or a project has a `gcp-service-account` entry, the plugin shall mint `gcp-token`, an access token of 1 h of its service account, directly where `credentialFile` is that account's own, else by having the entry's identity act as the account.
- **TOK-29** Where a run has `gcp-token`, its image shall have the Google Cloud CLI, and `gcloud` and Google's client libraries shall act as the service account in its project, without any set-up by the agent, also after the token was replaced.
- **TOK-31** Google's client libraries shall find `gcp-token` by `GCE_METADATA_HOST`, at a stand-in for Google's metadata server on the container's loopback, which answers with the token that the file holds at that moment and the life that it has left.
