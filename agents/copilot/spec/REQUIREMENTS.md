# Requirements of `agents/copilot`

What `agents/copilot` shall do. What holds of more than one component is in [the root's requirements](../../../spec/REQUIREMENTS.md).

## Settings

### Sandbox and agent settings

- **SET-09** Where the run's profile sets `auth`, the copilot agent shall run Copilot with the `copilot-token` authentication it names, even where somebody is signed in to Copilot (AGS-08) or a plugin provides the agent's credentials.
- **SET-10** If the copilot agent's run has no profile or its profile sets no `auth`, the agent service keeps no login of Copilot (AGS-08), and no plugin provides the agent's credentials (`agent_auth_provide`), then the sandbox shall refuse the run, saying to sign in to Copilot on the dashboard or to pick a `copilot-token` for the profile.

## Agents

### copilot

- **AGT-33** The copilot agent shall run Copilot CLI with the first of these that applies: the `copilot-token` authentication the run's profile's `auth` names (`COPILOT_AUTH`, SET-09); the login of the dashboard's sign-in, where the agent service keeps one (SET-44); the credentials a plugin supplies (`agent_auth_provide`, SET-70).
- **AGT-98** The copilot agent shall declare the authentication type `copilot-token` (AUTH-12), which a profile's `auth` names, with the field `token` (a secret): a fine-grained PAT with "Copilot Requests", or a Copilot/`gh` OAuth token.
- **AGT-101** The copilot agent shall run GitHub Copilot CLI (`@github/copilot`, npm).
- **AGT-36** The copilot agent shall keep both kinds of credential on the host, behind the [credential proxy](../../../src/services/credproxy/spec/ARCHITECTURE.md#the-credential-proxy).
- **AGT-37** While the run is in a terminal (run.sh without `--chat`), the copilot agent shall launch Copilot CLI as `copilot --allow-all [--additional-mcp-config <plugins' MCP servers>] (--resume= | --name=)sandbox-<RUN_ID> [-i <first message>]`, the first message being the briefing followed by the task (`run.sh --task`) where there is one, else by a request to wait for the user's task, and passed only where there is a briefing or a task.
- **AGT-87** When a copilot run is resumed, the copilot agent shall carry on the run's session (`sandbox-<RUN_ID>`), in a terminal and a chat alike, and, where Copilot CLI has no session of that name, start a new one under that name.
- **AGT-38** The copilot agent shall mount the run's home copy, kept by the agent service (AGS-02), at `/home/node/.copilot`.
- **AGT-39** The copilot agent shall keep the run's sessions (`session-state/`) in the run's home copy across its starts until the run is deleted for good (AGT-79), and write every other file of the copy afresh at each start.
- **AGT-43** Where the copilot agent runs Copilot CLI with a `copilot-token` or the login of the dashboard's sign-in (AGT-33), the copilot agent shall declare a `github-api` route for the credential proxy to GitHub's API, allowing only its `/copilot_internal/` paths with `GET` and `POST`.
- **AGT-44** Where the copilot agent runs Copilot CLI with a `copilot-token` or the login of the dashboard's sign-in (AGT-33), the copilot agent shall declare a `copilot-api` route for the credential proxy to the Copilot API GitHub names for the account (`/copilot_internal/user`'s `endpoints.api`), asked on the host at each start.
- **AGT-45** If the host cannot ask GitHub for the account's Copilot API endpoint, or GitHub names one that is not an `https` URL on a host under `githubcopilot.com`, then the `copilot-api` route shall use `https://api.githubcopilot.com`.
- **AGT-46** Where the run's profile's `auth` names a `copilot-token`, both Copilot routes shall add that token; where it names none, the token of the login that the agent service keeps (AGS-08), of the account that it says was last signed in, a changed one for every request that comes 2 s or more after the sign-in.
- **AGT-47** If the copilot agent is to run Copilot CLI on the login of the dashboard's sign-in (AGT-33) and the one that the agent service keeps holds no token in plain text, then the sandbox shall stop the start with an error message saying to sign in to Copilot on the dashboard or to pick a `copilot-token`.
- **AGT-48** Where the copilot agent declares its routes, the copilot agent's container shall get `COPILOT_DEBUG_GITHUB_API_URL=http://127.0.0.1:47930`, `COPILOT_API_URL=http://127.0.0.1:47931` and `COPILOT_GITHUB_TOKEN=proxied-on-the-host`, so that Copilot CLI (1.0.120) sends every request of both APIs through the proxy.
- **AGT-50** Where a plugin supplies the agent's credentials itself (`agent_auth_provide`), the run's profile sets no `auth` and the agent service keeps no login of Copilot, the copilot agent shall declare neither Copilot route, and its container shall get none of `COPILOT_DEBUG_GITHUB_API_URL`, `COPILOT_API_URL` and `COPILOT_GITHUB_TOKEN` from the copilot agent.
- **AGT-93** The copilot agent shall have a sign-in (AGS-11, AGS-16): `copilot login`, run in a container of its session image with `CI=true` in its environment, so that it shows an address and a code and waits for no browser of its own, and with a configuration that has Copilot CLI store its token in plain text, its login file being the `config.json` that this leaves, and its manifest saying that it shows a code (`signInCode`); the sandbox shall refresh no such login: one that has lapsed another sign-in replaces.
- **AGT-95** The copilot agent shall start a run that is not resumed on a `~/.copilot` that holds what the sandbox's settings, the enabled plugins and the agent's own files give the run, and nothing of the user's own home on the host.
