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

60 minutes.

## State

**Not finished.** Written on 2026-12-30, before a restart of the sandbox; no result yet. How to run: [run.sh](run.sh), in [the machine](../openshell-vm/README.md).
