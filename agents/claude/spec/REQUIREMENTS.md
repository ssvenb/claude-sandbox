# Requirements of `agents/claude`

What `agents/claude` shall do. What holds of more than one component is in [the root's requirements](../../../spec/REQUIREMENTS.md).

## Settings

### Sandbox and agent settings

- **SET-03** Where the run's profile sets `auth`, the claude agent shall run Claude Code with the `claude-token` authentication it names, even where somebody is signed in to Claude (AGS-08) or a plugin provides the agent's credentials.
- **SET-04** If the claude agent's run has no profile or its profile sets no `auth`, the agent service keeps no login of Claude (AGS-08), and no plugin provides the agent's credentials (`agent_auth_provide`), then the sandbox shall refuse the run, saying to sign in to Claude on the dashboard or to pick a `claude-token` for the profile.
- **SET-55** Where the run's profile sets `env` (variable names and their values) and SET-56 refuses none of them, the claude agent shall run Claude Code with those environment variables, as `~/.claude/settings.json`'s `env` would.
- **SET-56** If the claude agent's profile's `env` names a variable that is not letters, digits and `_` (not starting with a digit), or one that carries Claude Code's credentials or their way (`ANTHROPIC_BASE_URL`, `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `CLAUDE_CODE_OAUTH_TOKEN`), or one the sandbox sets for Claude Code itself (`DISABLE_AUTOUPDATER`, `ENABLE_CLAUDEAI_MCP_SERVERS`), then the sandbox shall refuse the run, naming the variable.

### Model and reasoning effort

- **SET-59** When a claude run that is not resumed starts and `start_session` names no reasoning effort for it, the claude agent shall run Claude Code at the role's reasoning effort (SET-57), else at `medium`.
- **SET-60** When a claude run that is not resumed starts, the claude agent shall start Claude Code on the role's model (SET-77), else on `claude-opus-5-5`.

## Agents

### claude

- **AGT-06** The claude agent shall run Claude Code with the first of these that applies: the `claude-token` authentication the run's profile's `auth` names (`CLAUDE_AUTH`, SET-03); the login of the dashboard's sign-in, where the agent service keeps one (SET-43); the credentials a plugin supplies (`agent_auth_provide`, SET-70).
- **AGT-97** The claude agent shall declare the authentication type `claude-token` (AUTH-12), which a profile's `auth` names, with the field `token` (a secret), from `claude setup-token`.
- **AGT-100** The claude agent shall run Claude Code (`@anthropic-ai/claude-code`, npm).
- **AGT-08** The claude agent shall keep both kinds of credential on the host, behind the [credential proxy](../../../src/services/credproxy/spec/ARCHITECTURE.md#the-credential-proxy).
- **AGT-09** While the run is in a terminal (run.sh without `--chat`), the claude agent shall launch Claude Code as `claude --dangerously-skip-permissions (--session-id | --resume) <session> --effort <effort> --model <model> [--append-system-prompt <briefing>] [<task>]`, with the run's reasoning effort and model (SET-59, SET-60, SET-75), the briefing appended only where there is one, and the task (`run.sh --task`) as its first message only where there is one.
- **AGT-84** The claude agent shall give a run's conversation a session id derived from its RUN_ID alone, in a terminal and a chat alike, and, when the run is resumed and its home copy (AGS-02) holds that conversation's transcript, carry it on, else start a new conversation under the same id.
- **AGT-10** Where the claude agent runs Claude Code with a `claude-token` or the login of the dashboard's sign-in (AGT-06), the claude agent shall declare an `anthropic` route for the credential proxy to Anthropic's API, allowing only the paths `/v1/messages` and `/v1/models` with the methods `GET` and `POST`.
- **AGT-11** Where the run's profile's `auth` names a `claude-token`, the `anthropic` route shall add that token; where it names none, the login that the agent service keeps (AGS-08).
- **AGT-12** When the login's access token has lapsed or lapses within 5 minutes, the claude agent's provider (a job of the credential proxy, CPX-03) shall refresh it outside every container that runs the agent and have the agent service keep the refreshed login (AGS-08), so that every run goes on with it.
- **AGT-13** The `anthropic` route shall send the login as the agent service keeps it, so that after a sign-in on the dashboard the runs already going use the new login for every request that comes 2 s or more after it.
- **AGT-90** The claude agent shall send every HTTP request its host side makes (the refresh of the login, AGT-12; the list of models; the list of the user's claude.ai connectors, AGT-21) with the header `User-Agent: claude-cli/<version> (external, cli)`, `<version>` being one fixed Claude Code version the claude agent's code names (`2.1.351`), never the HTTP library's default User-Agent.
- **AGT-91** If the claude agent's provider (CPX-03) cannot refresh the login or is given none, then the provider job shall fail with the message that the Claude login could not be refreshed and to sign in to Claude again on the dashboard, for the credential proxy to answer with (CPX-06).
- **AGT-14** Where the claude agent declares its `anthropic` route, the claude agent's container shall get `ANTHROPIC_BASE_URL=http://127.0.0.1:47920` and `CLAUDE_CODE_OAUTH_TOKEN=proxied-on-the-host`.
- **AGT-15** Where a plugin supplies Claude's credentials itself (`agent_auth_provide`), the run's profile sets no `auth` and the agent service keeps no login of Claude, the claude agent shall declare no `anthropic` route, and its container shall get neither `ANTHROPIC_BASE_URL` nor `CLAUDE_CODE_OAUTH_TOKEN` from the claude agent.
- **AGT-85** If the claude agent is to run Claude Code on the login of the dashboard's sign-in (AGT-06) and the one that the agent service keeps has no `claudeAiOauth` with an access and a refresh token, then the sandbox shall stop the start with an error message saying to sign in to Claude on the dashboard or to pick a `claude-token`.
- **AGT-94** The claude agent shall start a run that is not resumed on a `~/.claude` that holds what the sandbox's settings, the enabled plugins and the agent's own files give the run, and nothing of the user's own home on the host.
- **AGT-96** The claude agent shall mount the run's home copy (AGS-02) at `/home/node/.claude`, so that the run's conversations and settings are there again when it is resumed.

#### MCP servers

- **AGT-16** The claude agent shall let a run reach, of the user's claude.ai connectors, only those the run's role's `mcp` setting names, in the form `{"connectors": [...]}`.
- **AGT-17** The claude agent's `mcp` setting shall be of scope `role`, so that a role sets it per project group (`groupSettings`).
- **AGT-18** If the `mcp` setting is unset or names nothing, then the run shall reach none of the user's claude.ai connectors: only the image's Playwright one and the MCP servers the enabled plugins hand the agent.
- **AGT-19** The settings form shall list the user's claude.ai connectors, with the login of the dashboard's sign-in, with a checkbox each, and the run shall reach what is ticked (agent.json's `suggest`).
- **AGT-20** The `connectors` list shall name claude.ai connectors by name or id.
- **AGT-21** When a run starts whose `mcp` setting names a connector, the host shall list the user's claude.ai connectors with the login of the dashboard's sign-in (AGS-08), whichever credential Claude Code runs with.
- **AGT-22** If the `mcp` setting names a connector and the agent service keeps no login of Claude, or the host cannot list the user's claude.ai connectors, then the sandbox shall stop the start with an error message saying that connectors need the user's Claude login (a `claude-token` cannot list them) or why they could not be listed.
- **AGT-23** The claude agent shall put each allowed connector into the run's config as an `http` server named `claude_ai_<Name>` at `http://127.0.0.1:47921/v1/mcp/<id>`, with the session headers Claude Code sends its own connectors (`X-Mcp-Client-Session-Id`, `X-Claude-Code-Session-Id`, one id per start).
- **AGT-25** The credential proxy shall forward connector requests over the route `claude-connectors` to `https://mcp-proxy.anthropic.com`, letting through only the allowed connectors' paths (`/v1/mcp/<id>`), with the login of the dashboard's sign-in.
- **AGT-26** The claude agent in the container shall list no claude.ai connectors itself (`ENABLE_CLAUDEAI_MCP_SERVERS=false`).
- **AGT-31** The run's `~/.claude.json` shall contain the allowed connectors, Playwright's and the MCP servers the enabled plugins hand the agent, and no others.
- **AGT-32** If the `mcp` setting names a connector that does not exist, then the sandbox shall stop the start, saying which ones there are.
- **AGT-86** If the `mcp` setting is not an object holding only `connectors`, a list of names, or two connectors it names would get the same name in the run's config, then the sandbox shall stop the start with an error message saying which.

```json
// roles.json
{"coder": {"groupSettings": {"work": {"agents": {"claude": {"mcp": {
  "connectors": ["Linear"]}}}}}}}
```

#### Chat bridge

- **AGT-67** If a turn of the claude agent ends early because the API failed after Claude Code's own retries (overloaded, down, rate-limited other than by a usage limit of the user's Claude plan, or an unknown API error), then the chat bridge shall prompt the agent to carry on where it left off 2 minutes after the turn ended.
- **AGT-68** If a turn of the claude agent ends early because the user's Claude plan reached a usage limit (the five-hour, a weekly or any other) and Claude Code reports a reset time in the future, then the chat bridge shall prompt the agent to carry on one minute after that reset time, instead of 2 minutes after the turn ended.
- **AGT-69** If a turn of the claude agent ends early because the user's Claude plan reached a usage limit and Claude Code reports no reset time, or one that is not in the future, then the chat bridge shall prompt the agent to carry on 30 minutes after the turn ended, instead of 2 minutes after.
- **AGT-70** When the chat bridge sets a retry (AGT-67, AGT-68, AGT-69), the chat shall show a warning that names the reason (the API failed, or a usage limit was reached) and when the next try is, both as the time left and as the time of day in UTC.
- **AGT-71** When the user sends a prompt or stops the agent while a retry is pending, the chat bridge shall cancel that retry.
- **AGT-72** While a retry is pending (AGT-67, AGT-68, AGT-69), the chat bridge shall report the session's status as `working`, as it does while the agent works: the dashboard, the orchestrator and a plugin that tells of the status do not take the session for finished.
- **AGT-73** When the user stops the agent while a retry is pending, the chat bridge shall report the session's status as `idle`.
