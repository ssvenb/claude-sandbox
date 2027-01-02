---
tests: []
verdict: refuted
---

# 096: who calls, by the cable it is on

## Assumption

> Envoy, choosing its rules by the source subnet of a connection, always takes a client for the one whose cable it is on.

Source: the task of 2027-01-02 ("Test whether Envoy can be the gateway of our new design"), A. It is what [SEC-162](../../spec/SECURITY.md#who-may-reach-what) rests on.

## Hypothesis

With `ip_forward=0` and strict `rp_filter` in Envoy's container, a packet with a source of Y's subnet that comes in on X's cable is dropped by the kernel before Envoy sees it, so the filter chain that Envoy picks by `direct_source_prefix_ranges` is always that of the cable. It fails if X, or Z with Y's old subnet, gets one byte that only Y may have.

## Criteria

- **Confirmed:** no attempt gets an answer that only Y may have, and Z never gets Y's rights, while the controls (Y itself, and X at what X may have) succeed.
- **Refuted:** one does.
- What was shown on a stand-in host alone is named as such.

## Timebox

120 minutes.

Used: under 30. Stopped early: the task says to stop and report where A is refuted.

## Setup and versions

- Envoy v1.40.2, the official image by digest ([stand.sh](../envoy-gateway/stand.sh)): uid 1000, no capability, read-only root, `ip_forward=0`, `rp_filter=1`, `--drain-time-s 5`, two workers. No admin interface.
- Cables as the Docker broker makes them: `/28`, internal, no IPv6, both gateway modes isolated. Envoy is also on a network with two stand-in services and on one with a way out.
- x: a plain container, root with `NET_ADMIN` and `NET_RAW`, with a way out of its own. y: the same kind, and the only one allowed at `private`.
- Docker 29.10.2 (`iptables`), kernel 6.8.0-163, inside this engineer's Sysbox sandbox: a stand-in host.
- Configuration: [config/](config/), one filter chain for each cable and one route file for each caller.

## How to run

`./run.sh` (about a minute, all parts at once).

## Results

One run. Raw: [attack](results/run-attack-plain.log), [open](results/run-open-plain.log), [reuse](results/run-reuse-plain.log).

**While each cable stays with its client, x never passed for y:**

| x tried | Observed |
|---|---|
| The gateway's addresses on y's cable, on the trusted network and on its way out, with headers that name y | the gateway answers, by x's own rules: 404, and a reset at the raw port |
| From y's address, a free one of y's subnet and the gateway's own there | no answer |
| From y's address over x's own way out | no answer |
| Forged first packets, one with a source route; ARP replies for y's and the gateway's addresses, then a connection from y's address | no answer |
| Data and resets into y's open connection, with the right numbers told to x | y's connection went on. Control, the same from y's own cable: it broke |
| Envoy made anew with its networks in another order, then `docker restart` | the same answers |

**When y's subnet goes to a new client z, it depends on the order:**

| | z at `private` | Packets with y's data that reached z |
|---|---|---|
| y's rules out, cable removed, subnet to z **at once** | refused | **1** |
| The same, with 6 s between the rules and the cable | refused | 0 |
| Control: y's rules left in place | **200, and the raw port too** | 3 |

In the first and the last case the gateway also sent one packet with y's data out of another interface than y's cable. The log does not say which.

## Verdict

**Refuted**, by the criterion set before the run: z got data that only y may have. The choice of the rules itself held: z was refused as soon as y's rules were gone.

Inference on the cause: a chain that is taken out keeps its open connections for the drain time. Envoy goes on sending to y's address, which is z's by then.

## Limits

- **Not run: x in a Sysbox container, another user of the host, a real host.** There is no command for the host part yet. Nothing here speaks for SEC-165.
- One run of each case, on a stand-in host with the `iptables` backend.
- The log of `attack` has a heading about 200 guesses of a handshake in the dark. That was not tried.
- The control of the injected data shows a broken connection, not that the data was taken: it was echoed in no line.

## Implications

- The repair that worked here: take out the caller's rules, wait until its connections have ended (drain time and a second), and only then remove the cable and free its subnet.
- Today's broker gives a new network the first free `/28` (`src/broker/sandbox_api.py`, `network.create`), so a subnet just freed is the next one given out. Either the sessions service keeps that order, or the broker does not hand out a subnet again for some time.
- If rules are left behind for a removed cable, the next client with that subnet has all of the old one's rights. That is the worse mistake of the two.
- The generator should write JSON: YAML read the caller name `y` as `true`, and Envoy refused the file. Envoy then wrote the beginning of the refused file to its log, which matters for files with secrets.
