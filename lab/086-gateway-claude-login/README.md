---
tests: []
verdict: inconclusive
---

# 086: Claude's subscription login added at the gateway

## Assumption

> Claude Code in a container that holds only a placeholder in `CLAUDE_CODE_OAUTH_TOKEN` answers a prompt on a subscription token that agentgateway adds.

Source: task of 2027-01-01 (the user's question whether agentgateway can be the central policy enforcement); [ASM-47](../../research/assumptions.md) asks the same of OpenShell ([053b](../053b-claude-by-placeholder/README.md)) and is not decided by this.

## Hypothesis

Claude Code does not check the placeholder, and the gateway replaces the header. It fails if Claude Code asks for a sign-in or the placeholder arrives.

## Criteria

- **Confirmed:** an answer of the real API, the real token nowhere in the container.
- **Refuted:** Claude Code needs the real token. By the task, `refuted` only after the user has answered.

## Timebox

30 minutes. Used: under 15.

## Setup and versions

The [stand](../agentgateway/README.md): agentgateway v1.9.0, Docker 29.10.2. Without a token: [claude_api.py](claude_api.py), a stand-in under `api.anthropic.com`'s name, which takes only the gateway's token.

## How to run

`./run.sh` with the stand-in. **With a real token:** `REAL=1 CLAUDE_TOKEN_FILE=<file with the token of claude setup-token> ./run.sh`; it costs one short prompt and writes `results/real.log`, without the token.

## Results

Raw: [results/run.log](results/run.log).

| Check | Observed |
|---|---|
| Session a | answers, holding `sk-ant-oat01-placeholder` |
| What reached the stand-in | the gateway's token, with Claude Code's `oauth-2025-04-20` header |
| Session b, without the rule | 403, by the gateway |
| Another path of that host | 403 |
| The token in the session, or in the gateway's log | 0 times |

## Verdict

**`inconclusive`**: no real token was there. Asked for one on 2027-01-01, the answer was "Leave it open". Missing is the one command above.

## Limits

The real API's answer is not known. agentgateway sends a token from a file; it **does not renew** a login. A setup token is good for a year; a login as today's needs our renewal, which would write the file.

## Implications

If it holds, the gateway keeps Claude's token, and of the credential proxy only the renewal is left, or nothing with a setup token.
