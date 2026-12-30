---
tests: [ASM-75]
verdict: inconclusive
---

# 053a: Claude Code through our credential proxy as an allowed host

## Assumption

> In an OpenShell sandbox with the stock Docker driver whose policy allows our credential proxy, published on the host, as a `tcp` endpoint and none of Claude's hosts, the container's forwarder (`credential_proxy_forward`) opens its tunnel, and Claude Code, with `ANTHROPIC_BASE_URL` at the forwarder and `proxied-on-the-host` as its token, answers one prompt on a subscription login that only the proxy has. Refuted if the tunnel does not open or Claude Code asks for a sign-in.

Source: [ASM-75](../../research/assumptions.md), page [research/existing-projects/options.md](../../research/existing-projects/options.md).

## Hypothesis

The container's real forwarder opens its tunnel to our real credential proxy through one `tcp` endpoint, and a request of Claude Code arrives at the proxy's upstream with the placeholder replaced. It fails if the tunnel does not open, or Claude Code asks for a sign-in before it sends a request.

## Criteria

- **Confirmed:** Claude Code answers a prompt on a real subscription login. **Not possible here: no login was given.**
- **Refuted:** the tunnel does not open, or Claude Code asks for a sign-in.
- **Inconclusive:** neither could be shown here.

## Timebox

90 minutes.

## State

**Not finished.** Written on 2026-12-30, before a restart of the sandbox; no result yet. How to run: [run.sh](run.sh), in [the machine](../openshell-vm/README.md).

Seen so far, **without OpenShell** (a plain container, by hand; no log was kept): the forwarder's tunnel opened, and Claude Code 2.1.358 answered a prompt through our real credential proxy on a made-up login, with a stand-in for Anthropic's API behind it.
