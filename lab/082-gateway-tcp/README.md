---
tests: []
verdict: confirmed
---

# 082: plain TCP by policy, into two VPNs with the same addresses

## Assumption

> `ssh` and `psql` from a session container reach a host behind a config-level container through agentgateway, allowed for one session and refused for the other, and two VPNs that each have a host at the same private address are told apart by name.

Source: task of 2027-01-01 (the user's question whether agentgateway can be the central policy enforcement).

## Hypothesis

`CONNECT` carries the name, so it can be a route, with the VPN container as the next proxy. It fails if the gateway cannot tell the two or the callers apart.

## Criteria

- **Confirmed:** a gets into each of the two by its name with both programs, b into none.
- **Refuted:** one of these does not hold. By the task, `refuted` only after the user has answered.

## Timebox

30 minutes. Used: under 15.

## Setup and versions

The [stand](../agentgateway/README.md): agentgateway v1.9.0, Docker 29.10.2. Each VPN container is a stand-in: a small `CONNECT` proxy ([proxy.py](proxy.py)) and, inside, 10.50.0.10 with sshd and PostgreSQL 18. No real VPN.

## How to run

`./run.sh`

## Results

Raw: [results/run.log](results/run.log).

| | a | b |
|---|---|---|
| `ssh host.vpn-a`, `host.vpn-b` | each answers with its own host name | 403 |
| `psql`, the same two | each its own database | refused |
| A port that no rule names (80); the address in place of the name | 403; 404 | 403; 404 |

**How the programs get there:** `ssh` by `ProxyCommand nc -X connect`. **`psql` knows no such proxy**; two ways worked: `socat` in the session, or a port of the gateway for each database, with nothing in the session.

## Verdict

**`confirmed`**.

## Limits

The name is the user's `host.vpn-a`, mapped to an address in the rules; a name that only the VPN knows was not tried. UDP was not tried. With a port for each database the gateway sees a connection, not a name.

## Implications

**One VPN container for each credential needs no router of ours and no name server**, unlike with OpenShell ([15-levels](../../research/existing-projects/findings/15-levels.md#exceptions)). The VPN container has to offer a `CONNECT` proxy, as `openconnect-proxy` does by its documentation.
