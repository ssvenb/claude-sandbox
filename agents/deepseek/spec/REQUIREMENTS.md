# Requirements of `agents/deepseek`

What `agents/deepseek` shall do. What holds of more than one component is in [the root's requirements](../../../spec/REQUIREMENTS.md).

## Agents

### deepseek

- **AGT-52** The deepseek agent shall run DeepSeek Harness with the `api-key` authentication the run's profile's `auth` names (`DEEPSEEK_AUTH`), else with the credentials a plugin supplies (`agent_auth_provide`).
- **AGT-99** The deepseek agent shall declare the authentication type `api-key` (AUTH-12), which a profile's `auth` names, with the field `key` (a secret).
- **AGT-102** The deepseek agent shall run DeepSeek Harness (`@deepseek-ai/dsh`, npm).
- **AGT-53** If the run's profile sets no `auth` and no plugin supplies the agent's credentials, then the deepseek agent shall stop the start with an error message saying to pick an `api-key`.
- **AGT-54** The deepseek agent shall run only as a web chat: it shall start `dsh --profile acp` and drive it over the Agent Client Protocol.
- **AGT-55** If the deepseek agent is started in a terminal (run.sh without `--chat`), then it shall stop with an error message and exit status 1.
- **AGT-56** When the deepseek agent starts a new conversation, the deepseek agent shall start it on the run's model (SET-77, SET-75), else on `deepseek-v4-pro`, where DeepSeek Harness offers a model of that name.
- **AGT-57** If DeepSeek Harness offers no model of the name AGT-56 gives, then the chat shall show a warning naming it and keep dsh's default model.
- **AGT-58** The deepseek agent shall run DeepSeek Harness with every tool call approved (`DSH_PERMISSION_MODE=danger-full-access`) and its telemetry off.
- **AGT-59** The deepseek agent shall give DeepSeek Harness the briefing as its user-global instructions (`~/.agents/AGENTS.md`).
- **AGT-60** Where the run's profile's `auth` names an `api-key`, the deepseek agent shall declare a `deepseek` route for the credential proxy to the DeepSeek API at the profile's `apiUrl` (`DEEPSEEK_API_URL`, default `https://api.deepseek.com`, a path prefix included), allowing only the paths `/anthropic/`, `/models` and `/v1/tools/` with the methods `GET`, `POST` and `DELETE`, which adds the key as `x-api-key`.
- **AGT-66** If the profile's `apiUrl` (`DEEPSEEK_API_URL`) is not an `http` or `https` URL, then the deepseek agent shall stop the start with an error message.
- **AGT-61** Where the deepseek agent declares its `deepseek` route, the deepseek agent's container shall get `DEEPSEEK_BASE_URL=http://127.0.0.1:47940/anthropic` and `DEEPSEEK_API_KEY=proxied-on-the-host`.
- **AGT-88** Where a plugin supplies the agent's credentials itself (`agent_auth_provide`) and the run's profile sets no `auth`, the deepseek agent shall declare no `deepseek` route, and its container shall get neither `DEEPSEEK_BASE_URL` nor `DEEPSEEK_API_KEY` from the deepseek agent.
- **AGT-62** The deepseek agent shall keep the run's DeepSeek Harness home (`~/.dsh`) on the host as the run's home copy in the agent service (AGS-02), until the run is deleted for good (AGT-79).
- **AGT-63** When a deepseek run is resumed, the deepseek agent shall carry on the run's conversation, and start a new one if DeepSeek Harness no longer has it.
- **AGT-64** When a deepseek run is resumed, the chat shall start without the earlier messages: DeepSeek Harness's ACP agent cannot replay them.
