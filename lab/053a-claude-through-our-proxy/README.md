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

90 minutes. Used: about 40.

## Setup and versions

- OpenShell v0.1.15 as in [050](../050-open-internet-proxy/README.md#setup-and-versions), in [the machine](../openshell-vm/README.md) (KVM).
- **Ours, the real ones**, from this checkout: the credential proxy's daemon with the claude agent's own `anthropic` route and the login kept by the agent service, held by [hold_proxy.py](hold_proxy.py) with the product's own
  acceptance fixtures; in the sandbox `credential_proxy_forward` and `forward.py`.
- Made up: the login. **A stand-in** for `api.anthropic.com` ([claude_api.py](claude_api.py)) that answers the right bearer token alone.
- Claude Code 2.1.358. The proxy runs outside the machine; a relay of bytes publishes it there on port 17814.

## How to run

`./prepare.sh` in a checkout with its `uv` environment; it prints `PROXY=… TOKENFILE=…`. Then `PROXY=… TOKENFILE=… ./run.sh` on a host that reaches it. The image needs the `sandbox-src` that `prepare.sh` makes.

## Results

Raw: [results/run.log](results/run.log), [results/api-stand-in.log](results/api-stand-in.log).

| Check | Observed |
|---|---|
| The forwarder's tunnel through one `tcp` endpoint, `tls: skip` | opens |
| The placeholder `proxied-on-the-host` | is replaced: both requests reached the API's stand-in with the login's token |
| **Claude Code** with `ANTHROPIC_BASE_URL` at the forwarder | answers the prompt, asks for no sign-in |
| A path outside our route | 403 by our proxy |
| `api.anthropic.com` directly; our proxy's port by a program that the rule does not name | refused by OpenShell |

## Verdict

**Untested for the assumption as worded** (`inconclusive` in the lab's terms): it asks for an answer on a real subscription login, and none was given. Everything before that holds; nothing pointed to a refutation.

**Exactly what is missing:** a Claude login made on the dashboard of a running claude-sandbox, whose credential proxy is published to an OpenShell host, and a run's container token for it. Then `run.sh` as it is.

## Limits

- The real API may treat a request otherwise than the stand-in. Our proxy sends it as it does for today's runs, so OpenShell adds nothing there but the relay of bytes.
- One short prompt; no long stream, no connectors (their route on the next port).

## Implications

The way of [options.md](../../research/existing-projects/options.md) is open up to the login. The credential proxy stays ours in this way.
