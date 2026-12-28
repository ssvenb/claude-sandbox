# Requirements of `plugins/token-auth`

What `plugins/token-auth` shall do. What holds of more than one component is in [the root's requirements](../../../spec/REQUIREMENTS.md).

## Settings

### Plugin settings

- **SET-19** The token-auth plugin shall hold the short-lived tokens listed in `.plugins["token-auth"].tokens` (a role's, per project group): `{"kind": "github-app" | "gcp-service-account", "auth": <authentication>}`, one per kind (default none), a github-app entry with optional `"access": "write" | "merge" | "review" | "read"` (default `write`), `"permissions": {<repository permission>: "read" | "write"}`, `"allowedPaths": [<glob pattern>]` and `"deniedPaths"` (SET-65); a project group's `hostTokens` takes entries of the same shape (TOK-54); what each key does is the token-auth plugin's (TOK-03, TOK-35 to TOK-38, TOK-40, TOK-61).
- **SET-65** A role's github-app token entry (SET-19) shall take an optional `"deniedPaths": [<glob pattern>]` besides its other keys.

## Plugins

### token-auth

- **TOK-01** The token-auth plugin shall be available for any agent, and run in a configuration that has a token entry: a run whose role's `tokens` for the run's project group has one (TOK-04), or a project's configuration without a role whose project group's `hostTokens` has one (TOK-54).
- **TOK-02** The token-auth plugin shall mint every token it provides on the host, from one of the user's authentications, whose key or login never enters the container (SEC-09).
- **TOK-03** The token-auth plugin shall take from a configuration's list of token entries one entry per kind (`github-app`, `gcp-service-account`) at most, each naming by `auth` one of the user's [authentications](../../../src/interfaces/driver/spec/REQUIREMENTS.md#authentications) of that kind.
- **TOK-66** If a run's list of token entries holds a second entry of one kind, an entry of no known kind, or one whose `auth` names none of the user's authentications of its kind, then the sandbox shall stop the run with an error message naming the entry or its authentication, before any host stage runs.
- **TOK-04** The token-auth plugin shall take a run's tokens from its role's `tokens` for the run's project group (`groupSettings.<group>.plugins["token-auth"].tokens` in `roles.json`), and none for a run of a project in no group.

```json
{ "coder": { "briefing": "…", "groupSettings": { "work": { "plugins": { "token-auth": { "tokens": [
  { "kind": "github-app", "auth": "coder" },
  { "kind": "gcp-service-account", "auth": "data" } ] } } } } } }
```

- **TOK-05** The token-auth plugin shall build into the run's image the tools of no kind but those the run sets up: github-app has none of its own (`gh` is a forge's plugin's), gcp-service-account the Google Cloud CLI (TOK-27).
- **TOK-06** While a configuration has no token entry, the token-auth plugin shall not run in it, so that it builds nothing into the image and mints nothing.
- **TOK-07** The sandbox shall resolve each token entry's authentication into its kind's variable (`GH_AUTH`, `GCP_AUTH`), whose fields fill the kind's own variables (`GH_APP_ID`, `GCP_SERVICE_ACCOUNT`, …), as AUTH-18 gives for every list of `{kind, auth}` entries.
- **TOK-08** Where a run is given `run.sh --set <VAR>=<auth>` for a kind's variable (`GH_AUTH`, `GCP_AUTH`; e.g. `--set GH_AUTH=reviewer`) and the token-auth plugin runs in it (TOK-01), the token-auth plugin shall mint that kind's tokens of the run from that authentication, with the run's entry of that kind's `access`, `permissions`, `allowedPaths` and `deniedPaths` (`access` `write` where it has none).
- **TOK-09** When every host stage of a run is done, the sandbox shall mint each token registered for the run (its own `gcp-token`, and each that another plugin has minted through the token interface) for the first time, before the image is built.
- **TOK-10** When minting a github-app token for a configuration with a repo, the github-app minter shall use the App installation that owns that repo (`GET /repos/{owner}/{repo}/installation`), whichever other plugins run.
- **TOK-11** If a run's first mint of a token fails or prints no token, then the sandbox shall stop the run with an error message holding what the minter wrote to its standard error, before the image is built.
- **TOK-12** If a mint succeeds and the minter writes to its standard error, then the sandbox shall show what it wrote as a warning.
- **TOK-13** If the App's installation grants a permission a github-app token asks for at a lower level or not at all, then the github-app minter shall ask for it at the installation's level or leave it out, and name it in a warning (TOK-12; `gh pr checks` needs `checks` and `statuses`: read).
- **TOK-35** Where a github-app token entry sets `permissions` and its configuration has a repo and is not a project group's run (TOK-69), the github-app minter shall ask for the configuration's `github-token` with exactly those permissions, whatever the entry's `access` says; an empty map asks for `metadata: read` alone (TOK-37).
- **TOK-36** Where a github-app token entry sets no `permissions` and its configuration has a repo and is not a project group's run (TOK-69), the github-app minter shall ask for the configuration's `github-token` with the permissions the entry's `access` names (default `write`): `write` (contents, pull requests, issues, actions and workflows: write), `merge` (contents and pull requests: write), `review` (pull requests: write) or `read`, each with read on contents, pull requests, issues, actions, checks and statuses.
- **TOK-37** The github-app minter shall always ask for `metadata: read`.
- **TOK-38** If a run's github-app token entry's `access` is not `write`, `merge`, `review` or `read`, or its `permissions` is not a map of GitHub's repository permissions to `read` or `write`, then the token-auth plugin shall stop the run with an error message naming what is wrong.
- **TOK-67** If a run's github-app authentication has no private key file, or the user cannot read it, then the token-auth plugin shall stop the run with an error message naming the authentication.
- **TOK-14** While a run lasts, the sandbox shall mint each of its tokens again every 40 minutes in the background (tokens live 1 hour).
- **TOK-15** The sandbox shall track each token's refresh deadline in wall-clock time, checked once a minute, so that a suspended host re-mints as soon as it wakes.
- **TOK-16** If a refresh fails, then the sandbox shall keep the previous token and retry a minute later.
- **TOK-17** The sandbox shall write no refresh attempt to the agent's terminal, and the line the run shows when it first mints its tokens shall name `sudo journalctl -t claude-sandbox-credentials` (STK-11) as where the run's refreshes are logged.
- **TOK-74** When the credentials service refreshes a run's credential, it shall log the refresh in its diagnostics (LOG-08, component `credentials`), naming the run's id: a refresh that succeeds on one info line naming the credential and when it will be minted again, its refresh deadline (LOG-22), a failed one as LOG-34..LOG-36 say, its warning saying that it retries in a minute (TOK-16), and each retry on a debug line.
- **TOK-75** The token-auth plugin shall declare these authentication types (AUTH-12), which an entry of a role's `.plugins["token-auth"].tokens` (SET-19) and of a project group's `hostTokens` names:

| Type | Fields |
|------|--------|
| `github-app` | `appId`, `privateKeyFile`; optional `host` (GitHub Enterprise Server). git and `gh` in the container authenticate as the App's bot, with the token alone: an entry's `username`, which they once took, is ignored |
| `gcp-service-account` | `serviceAccount`, the account whose tokens the sandbox mints; optional `project`, `credentialFile` (an uploaded Google credential that needs nothing of the host, a key of the service account say, used in place of the sandbox's own identity: AUTH-38, AUTH-43) |

- **TOK-19** When a refresh succeeds, the sandbox shall replace the token's file atomically.
- **TOK-21** Where a run with a repo that is not a project group's run (TOK-69) has a github-app token entry (or `--set GH_AUTH`, TOK-08), the token-auth plugin shall answer a request through the token interface (PLG-33) for the run's `github-token` with an App installation token scoped to the run's repo, minted on that request with the permissions its entry asks for (TOK-35, TOK-36), unless the mint fails (PLG-36).
- **TOK-33** Where a run has a github-app token entry (or `--set GH_AUTH`), the token-auth plugin shall answer a request through the token interface for the run's `github-token-all` with an App installation token covering every repo of the App's installation, with read on contents, pull requests, issues, actions, checks, statuses and metadata, and write on issues where the run's `github-token` asks for write on any permission.
- **TOK-69** Where a configuration with a github-app token entry has no repo or is a project group's run, the github-app minter shall mint its `github-token` as `github-token-all` is minted (TOK-33), covering every repo of one installation of the App: the one that owns the configuration's repo (TOK-10) where it has one (a project group's run started on a project), else the App's first installation.
- **TOK-60** Where a run has a github-app token entry (or `--set GH_AUTH`), the token-auth plugin shall answer a request through the token interface for what the run's `github-token` is granted with the permissions it asks for, each capped at what the App's installation accepted, minting nothing (for the agent's briefing).
- **TOK-40** Where a run's github-app token entry asks for write on contents (TOK-35, TOK-36), the token-auth plugin shall hand the run the entry's non-empty `allowedPaths` patterns as the paths a push may change (`PUSH_PATHS`), and none where it has none.
- **TOK-61** Where a run's github-app token entry asks for write on contents (TOK-35, TOK-36), the token-auth plugin shall hand the run the entry's non-empty `deniedPaths` patterns as the paths a push may not change (`PUSH_DENIED_PATHS`), and none where it has none.
- **TOK-54** The token-auth plugin shall take the tokens of a project's configuration without a role (the polling service's, POLL-04, in which the operations that a driver asks for run too, PLG-56) from its project group's `.plugins["token-auth"].hostTokens` (`groups/<name>.json`): a list of entries shaped as a role's `tokens` (SET-19), one per kind, default none; a project in no group has none.
- **TOK-56** Where a project's configuration without a role has a github-app `hostTokens` entry and a repo, the token-auth plugin shall answer a request through the token interface for its `github-token` with an App installation token scoped to the project's repo, asking for the permissions TOK-35..TOK-37 give the entry, unless the mint fails (PLG-36).
- **TOK-73** The token-auth plugin shall answer a request for a configuration without a role's `github-token` (TOK-56) with a reuse time of 40 minutes (CRED-12), and a request for a run's token with none, so that a run's tokens are minted on each request (TOK-21).
- **TOK-57** If a project group's `hostTokens` entry is not of a role's `tokens` entry's shape (TOK-03, TOK-38), then the web UI server shall refuse to save the group's settings, naming the entry.
- **TOK-63** If a `hostTokens` entry in the group's file is not of a role's `tokens` entry's shape (TOK-03, TOK-38), then the token-auth plugin shall mint no token from it for the configuration without a role, without stopping the polling service, and the project's view shall say so, naming the entry.
- **TOK-65** If a role's `tokens` entry is not of the shape TOK-03 and TOK-38 describe, then the web UI server shall refuse to save the role's settings, naming the entry.
- **TOK-27** Where a run sets up the gcp-service-account kind, the token-auth plugin shall install the Google Cloud CLI in the run's image.
- **TOK-28** Where a configuration has a gcp-service-account token entry (or a run `--set GCP_AUTH`, TOK-08), the token-auth plugin shall answer a request through the token interface for its `gcp-token` with a 1-hour access token for the authentication's service account, minted with the credential that the authentication's `credentialFile` variable names (AUTH-04), of whichever type of AUTH-43 or USR-12 it is, by having it act as the service account, or directly where it is that account's own, unless the mint fails (PLG-36); an identity that is not the account's own needs on it `roles/iam.workloadIdentityUser` where it is the sandbox's, and `roles/iam.serviceAccountTokenCreator` where it is another.
- **TOK-68** If a run's gcp-service-account authentication's `serviceAccount` is not a service account's email (`…@….gserviceaccount.com`), its project can be told neither from that email nor from its `project`, or its `credentialFile` is set and cannot be read, then the token-auth plugin shall stop the run with an error message naming the authentication.
- **TOK-29** Where a run sets up the gcp-service-account kind, the token-auth plugin shall make the service account the container's ambient Google identity, so `gcloud` and every Google client library work unmodified against real endpoints with real TLS and no emulator variables.
- **TOK-30** Where a run sets up the gcp-service-account kind, the token-auth plugin shall have `gcloud` in the container read the token file on every call.
- **TOK-31** Where a run sets up the gcp-service-account kind, the token-auth plugin shall run a stand-in GCE metadata server on a free loopback port that hands the token to the client libraries, which find it through `GCE_METADATA_HOST`.
- **TOK-32** The token-auth plugin shall give the agent the current GCP token, but never anything it could mint a new one from; what the agent can do is decided by the account's IAM roles alone.

#### Choosing a role's GitHub permissions

- **TOK-41** When a role's settings show a github-app token entry for a project group, the web UI server shall ask GitHub, with the App's key, for the permissions the App's installation on each repo of the group's projects has accepted (`GET /repos/{owner}/{repo}/installation`).
- **TOK-70** When a project group's settings show a github-app `hostTokens` entry, the settings form shall ask GitHub nothing, list the token's permissions and `metadata` alone, and say that what the App's installations accepted is listed on a role's sheet.
- **TOK-42** The settings form shall list under a role's github-app token every repository permission of the union of those accepted permissions it fetched, of the token's permissions (its saved `permissions`, or while they are unset those its `access` names, TOK-52) and of `metadata`.
- **TOK-43** The settings form shall show each listed permission with its readable name (GitHub's key on hover), a **Read** and a **Write** checkbox, ticked as the token's saved `permissions` have it while they are set.
- **TOK-44** Where some of the group's repos' installations lack a listed permission, the settings form shall mark it with the repos that lack it.
- **TOK-45** When the user ticks a permission's **Write**, the settings form shall tick its **Read** too.
- **TOK-46** When the user unticks a permission's **Read**, the settings form shall untick its **Write** too.
- **TOK-71** When the user ticks a permission's **Read** or unticks its **Write**, the settings form shall set that permission to read.
- **TOK-52** While a token's `permissions` is unset, the settings form shall tick the boxes its `access` names (TOK-36), and the first change of a box shall set `permissions` to the boxes with that change.
- **TOK-48** The settings form shall show `metadata` with **Read** ticked and **Write** unticked, neither to be changed.
- **TOK-49** If the accepted permissions of some or all of the group's repos cannot be fetched (no authentication is picked, the key is unreadable, the App is not installed, the group has no GitHub repo, GitHub does not answer), then the settings form shall say why, still listing the token's permissions to edit and keeping them as saved.
- **TOK-50** While the token's permissions leave `contents`, `pull_requests`, `checks` or `statuses` below read, the settings form shall show a warning naming them that does not block saving: `gh` and the dashboard's pull requests with their CI need them.
- **TOK-51** While the token's contents permission is **Write**, the settings form shall show its allowed files (`allowedPaths`) under the contents permission; otherwise it shall hide them.
- **TOK-62** While the token's contents permission is **Write**, the settings form shall show its denied files (`deniedPaths`) under its allowed files; otherwise it shall hide them.
- **TOK-64** While the settings form shows a `hostTokens` entry's allowed or denied files, it shall note with them that they have no effect without a role: only a run's pushes are limited by them (TOK-40, TOK-61).
