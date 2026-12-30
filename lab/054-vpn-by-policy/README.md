---
tests: [ASM-82]
verdict: inconclusive
---

# 054: one VPN for the gateway, who may use it by policy

## Assumption

> With the stock Docker driver's `https_proxy` set to a `CONNECT` proxy of ours with a login, which alone is on a network with a stand-in for the VPN's hosts, and a name server for the supervisors that knows their names: a sandbox whose policy names such a host reaches it by its name over HTTPS, over plain HTTP and on one raw TCP port; a second sandbox, whose policy does not name it, reaches none of the three; and a container beside them that calls the proxy without the login is refused. Refuted if the first sandbox fails over HTTPS or raw TCP, or the second or the container gets there; a failure of plain HTTP alone is noted, not a refutation.

Source: [ASM-82](../../research/assumptions.md), page [research/existing-projects/findings/08-vpn-upstream.md](../../research/existing-projects/findings/08-vpn-upstream.md).

## Hypothesis

With the driver's `https_proxy` at a `CONNECT` proxy with a login, a sandbox whose policy names a VPN host reaches it by name over HTTPS, plain HTTP and raw TCP, once the supervisor's name server knows the name; a sandbox whose policy does not name it reaches nothing; a container beside them without the login is refused.

## Criteria

- **Confirmed:** all of that holds.
- **Refuted:** the first sandbox fails over HTTPS or raw TCP, or the second sandbox or the container gets there. Plain HTTP failing alone is noted only.
- **Inconclusive:** neither could be shown here.

## Timebox

120 minutes.

## State

**Not finished.** Written on 2026-12-30, before a restart of the sandbox; no result yet. How to run: [run.sh](run.sh), in [the machine](../openshell-vm/README.md).
