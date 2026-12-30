---
tests: [ASM-47]
verdict: inconclusive
---

# 053b: Claude Code with a provider's placeholder as its subscription token

## Assumption

> In an OpenShell sandbox with the stock Docker driver, Claude Code started without a terminal answers one prompt with a subscription token (`claude setup-token`) that it has only as a provider's placeholder in `CLAUDE_CODE_OAUTH_TOKEN`, the policy allowing Claude's hosts alone. Refuted if it asks for a sign-in, or answers only with the real token in the sandbox.

Source: [ASM-47](../../research/assumptions.md), page [research/existing-projects/findings/04-adopting.md](../../research/existing-projects/findings/04-adopting.md).

## Hypothesis

Claude Code takes OpenShell's placeholder in `CLAUDE_CODE_OAUTH_TOKEN` without checking its form, sends it as a bearer token, and OpenShell replaces it on the way. It fails if Claude Code refuses the placeholder, or the placeholder arrives unreplaced.

## Criteria

- **Confirmed:** Claude Code answers a prompt on a real subscription token. **Not possible here: no token was given.**
- **Refuted:** Claude Code asks for a sign-in, or needs the real token in the sandbox.
- **Inconclusive:** neither could be shown here.

## Timebox

60 minutes. Used: about 25.

## Setup and versions

- OpenShell v0.1.15 as in [050](../050-open-internet-proxy/README.md#setup-and-versions), in [the machine](../openshell-vm/README.md) (KVM).
- Claude Code 2.1.358; a provider profile of ours, [claude-subscription.yaml](claude-subscription.yaml): `CLAUDE_CODE_OAUTH_TOKEN` as a bearer token for `api.anthropic.com`, three paths.
- Made up: the token. **A stand-in** for `api.anthropic.com` under its own name, by a name server of ours (a supervisor image with one variable, as in [054](../054-vpn-by-policy/README.md)) and OpenShell's `additional_ca_bundle`. Neither is needed with a real token.

## How to run

`./run.sh` with the stand-in. **With a real token** (`claude setup-token`): `REAL=1 CLAUDE_CODE_OAUTH_TOKEN=… ./run.sh`, on the stock images; this has not been run.

## Results

Raw: [results/run.log](results/run.log).

| Check | Observed |
|---|---|
| What the sandbox holds | `openshell:resolve:env:v…_CLAUDE_CODE_OAUTH_TOKEN` |
| **Claude Code** | takes the placeholder, asks for no sign-in, answers the prompt |
| What reached the API's stand-in | the real (made-up) token, with Claude Code's `oauth-2025-04-20` header |
| Other paths and hosts | refused by OpenShell. Claude Code also asked for `/api/claude_code/settings` and `/api/claude_code/policy_limits`, was refused, and went on |

## Verdict

**Untested for the assumption as worded** (`inconclusive` in the lab's terms): no real token was given. **Exactly what is missing:** a token of `claude setup-token`, for the command above.

## Limits

The real API's answer to a subscription token through OpenShell is not known. One short prompt. The token is one for a year, not a login that is renewed.

## Implications

If the real token works, OpenShell can keep Claude's token without our credential proxy. This is the simpler of the two ways; the login on our dashboard would then give way to a setup token.
