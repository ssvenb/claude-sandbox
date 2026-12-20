---
tests: [ASM-30]
verdict: confirmed
---

# 030: the broker's Engine API path /v1.41 creates isolated networks as /v1.48 does

## Assumption

> **[NET]** A network created through Docker's Engine API at the broker's version path (`/v1.41`, `src/broker/sandbox_api.py`) with `Internal: true` and the option `com.docker.network.bridge.gateway_mode_ipv4: isolated` gets no address on the host's bridge (as at `/v1.48`), or the daemon refuses it at `/v1.41` and accepts it at `/v1.48`.

Source: [ASM-30](../../research/assumptions.md), page
[research/compose-stack/findings/02-networks.md](../../research/compose-stack/findings/02-networks.md)
(condition C1). The broker's path: `ENGINE = "/v1.41"`, `src/broker/sandbox_api.py:50` at 1805d052.

## Hypothesis

The gateway mode is a driver option, an opaque map the API passes through regardless of the version
path. So `POST /v1.41/networks/create` with `Internal: true` and the option gives a network whose
bridge has no IPv4 address, whose container a host process of another uid cannot reach, and whose
members reach each other, exactly as at `/v1.48`. The losing alternatives: the same body without the
option (expected: the bridge gets an address), and a daemon older than the mode (Engine 27, expected
to refuse or to ignore the option). The hypothesis fails if `/v1.41` silently drops the option.

## Criteria

- Confirmed: either `/v1.41` gives the isolated network (no bridge address, uid 4242 kept out) as
  `/v1.48` does, or it refuses loudly while `/v1.48` accepts.
- Refuted: `/v1.41` answers 201 but the bridge has an address, or a host process gets in.
- Inconclusive: the stand-ins cannot run.

## Timebox

20 minutes. Used: about 15.

## Setup and versions

- Stand-in hosts as in [025](../025-isolated-host-out/README.md#setup-and-versions), plus Engine 27.5.1
  (`docker:27-dind@sha256:aa3df78e…`, from before the isolated mode existed): 27.5.1 (iptables),
  28.0.4 (iptables), 29.10.2 (iptables, nftables).
- [api.py](api.py) speaks Docker's API as the broker does: `http.client` over `/var/run/docker.sock`
  (the broker's `_UnixHTTP`, rewritten here, not imported), `POST /<ver>/networks/create` with
  `Driver: bridge`, `Internal: true`, `EnableIPv6: false`, both gateway-mode options `isolated`, an
  explicit `/24`, and an owner label. That is the body the design's `network.create` op names. It then
  reads back what the daemon recorded.
- Versions: `/v1.41` (the broker), `/v1.44`, `/v1.48` (Engine 28.0's API). Each network gets a server
  container ([srv.py](srv.py), uid 1000, `--cap-drop ALL`) and the probes of 025.

## How to run

`./run.sh` (needs Docker that can run `--privileged`; about 2 minutes; writes [results/run.log](results/run.log)).

## Results

Raw: [results/run.log](results/run.log).

```text
=== Engine 27, iptables ===
  daemon API: 1.47 (min 1.24)
POST /v1.41/networks/create -> 400 {"message": "failed to parse com.docker.network.bridge.gateway_mode_ipv4 value: isolated (unknown gateway mode isolated)"}
POST /v1.48/networks/create -> 400 {"message": "client version 1.48 is too new. Maximum supported API version is 1.47"}
  recorded at /v1.41: Internal=True EnableIPv6=False Options={} IPAM=[{'Subnet': '10.30.9.0/24'}]
  host bridge br-45f02c73323e: br-45f02c73323e DOWN 10.30.9.1/24
=== Engine 28, iptables ===
  daemon API: 1.48 (min 1.24)
POST /v1.41/networks/create -> 201 {"Id": "64fca38a…", "Warning": ""}
  recorded at /v1.41: Internal=True EnableIPv6=False Options={'com.docker.network.bridge.gateway_mode_ipv4': 'isolated', 'com.docker.network.bridge.gateway_mode_ipv6': 'isolated'} IPAM=[{'Subnet': '10.30.1.0/24'}]
  host bridge br-64fca38a01f8: br-64fca38a01f8 DOWN
  host uid 4242 -> 10.30.1.1: FAILED TimeoutError timed out (uid 4242)
  container on iso-1.41 -> 10.30.1.1: CONNECTED listener=0.0.0.0%- local=10.30.1.1 peer=10.30.1.2 (uid 0)
  without the option, at /v1.41:
  recorded at /v1.41: Internal=True EnableIPv6=False Options={} IPAM=[{'Subnet': '10.30.9.0/24'}]
  host bridge br-ea266a69301f: br-ea266a69301f DOWN 10.30.9.1/24
=== Engine 29, iptables ===
  daemon API: 1.57 (min 1.40)
POST /v1.41/networks/create -> 201 {"Id": "c5fbeb67…", "Warning": ""}
  host bridge br-c5fbeb67a72e: br-c5fbeb67a72e DOWN
  recorded at /v1.41: Internal=True EnableIPv6=False Options={} IPAM=[{'Subnet': '10.30.9.0/24', 'Gateway': '10.30.9.1'}]
  host bridge br-9b4c0d404410: br-9b4c0d404410 DOWN 10.30.9.1/24
```

(`DOWN` only means no container was attached yet when the address was read. The address is what counts.)

Observed:

- On 28.0.4 and 29.10.2 (both backends), `/v1.41`, `/v1.44` and `/v1.48` all answered 201 and recorded
  the options. The bridge had no IPv4 address, uid 4242 timed out, and a member connected. The same body
  without the option gave the bridge `.1/24`.
- **The recorded `Gateway` does not tell isolated from open.** For the open network (no option), Engine
  28.0.4 and 27.5.1 record `IPAM=[{'Subnet': '10.30.9.0/24'}]` with no gateway, exactly as for the
  isolated one, while the bridge carries `10.30.9.1/24`. Only 29.10.2 records `'Gateway': '10.30.9.1'`.
- Engine 27.5.1 **refused** the option at every path with 400 "unknown gateway mode isolated". It did
  not ignore it.

## Verdict

**Confirmed**: `/v1.41` makes the isolated network exactly as `/v1.48` does on Engine 28.0.4 and
29.10.2. An older daemon fails closed. Engine 29.10.2 still accepts `/v1.41` (its minimum is 1.40).

## Limits

- Three Engine releases, in stand-ins. A future Engine raising its minimum API above 1.41 would refuse
  the broker's path outright, which is loud, not a silent opening.
- Only `networks/create` and read-back. `connect` and `disconnect` were run through the CLI elsewhere
  (031) and carry no mode.

## Implications

The broker can stay at `/v1.41` for `network.create`. On a pre-28 daemon creation fails, so no open
network results. As defence in depth, the broker should check what it made before it answers, with
checks this log supports:

- read back `Internal: true`, `EnableIPv6: false` and `Options` holding
  `com.docker.network.bridge.gateway_mode_ipv4: isolated` (and `…_ipv6: isolated`), as recorded on 28.0.4
  and 29.10.2;
- and, since the broker runs as root on the host, check that the network's bridge `br-<id[:12]>` has no
  IPv4 address (`ip -4 addr show dev br-<id>` empty). That is the property that keeps the host out.

**Not** an empty `IPAM.Config[].Gateway`: Engine 28.0.4 records none for an open network too.
