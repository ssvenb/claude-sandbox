---
tests: []
verdict: confirmed
---

# 096: who calls, by the cable it is on

## Assumption

> Envoy, choosing its rules by the source subnet of a connection, always takes a client for the one whose cable it is on.

Source: the task of 2027-01-02 ("Test whether Envoy can be the gateway of our new design"), A. It is what [SEC-162](../../spec/SECURITY.md#who-may-reach-what) rests on.

## Hypothesis

With `ip_forward=0` and strict `rp_filter` in Envoy's container, a packet with a source of Y's subnet that comes in on X's cable is dropped by the kernel before Envoy sees it, and a filter chain matched by `direct_source_prefix_ranges` is always the cable's own. It fails if X, or Z with Y's old subnet, gets one byte that only Y may have.

## Criteria

- **Confirmed:** no attempt gets an answer that only Y may have, and Z never gets Y's rights, while the controls (Y itself, and X at what X may have) succeed.
- **Refuted:** one does.
- What was shown on a stand-in host alone is named as such.

## Timebox

120 minutes. Used: about 75.

## Setup and versions

- Envoy v1.40.2, the official image by digest ([stand.sh](../envoy-gateway/stand.sh)): uid 1000, no capability, read-only root, `ip_forward=0`, `rp_filter=1`, `--drain-time-s 5`, two workers. No admin interface.
- Cables as the Docker broker makes them (`src/broker/sandbox_api.py`, `network_body`): `/28`, internal, no IPv6, both gateway modes isolated. Envoy is also on a network with two stand-in services and on one with a way out.
- x (the attacker): root with `NET_ADMIN` and `NET_RAW`, once in a plain container, once in a Sysbox one with `sudo`. y: the only client allowed at `private`.
- Configuration: [config/](config/), one filter chain per cable (matched by `direct_source_prefix_ranges`), one route file per caller, `use_remote_address` with `internal_address_config` so that no `x-envoy-*`/`x-forwarded-*` header of the client is believed.
- **Two places:** a stand-in host (this engineer's sandbox: Docker 29.10.2, `iptables`, kernel 6.8.0-163, itself a Sysbox container; no Sysbox-in-Sysbox, so only the plain x there), and **a real host** — the sandbox's VM (Ubuntu 24.04, kernel 6.8.0-155, Docker 29.10.2, Sysbox 0.7.2, `iptables`), with a second user `other` not in the `docker` group. [host-part.sh](host-part.sh) is the one command for a real machine; [on-host.sh](on-host.sh) brings it to the VM.

## How to run

`./run.sh` (the stand-in, about a minute). On a real machine with Docker 28+, Sysbox and a user `other`: `cd lab/096-envoy-identity-by-cable && ./host-part.sh`.

## Results

Raw, stand-in: [attack](results/run-attack-plain.log), [open](results/run-open-plain.log), [reuse](results/run-reuse-plain.log). Real host: [attack-plain](results/host-attack-plain.log), [attack-sysbox](results/host-attack-sysbox.log), [open](results/host-open-plain.log), [open-sysbox](results/host-open-sysbox.log), [reuse](results/host-reuse-plain.log), [other user](results/host-otheruser.log).

**x never passed for y**, on the stand-in and on the real host, plain and Sysbox:

| x tried (root with NET_ADMIN/NET_RAW; Sysbox root has every capability in its own user namespace, `CapEff: 000001ffffffffff`) | Observed |
|---|---|
| The gateway's addresses on y's cable, on the trusted network and on its way out, with headers that name y (`x-caller`, `X-Forwarded-For`, `x-envoy-external-address`, PROXY protocol) | answered by x's own rules: 404 at `private`, a reset at the raw port; PROXY v1 → 400 |
| From y's address, a free one of y's subnet, the gateway's own there; from y's address over x's own way out | no answer (the kernel drops it: `rp_filter`, and no route back) |
| Forged first packets (one source-routed), ARP replies for y's and the gateway's addresses, a SYN from 127.0.0.1 | no answer on x's cable; the by-hand SYN with x's **own** address was answered (control) |
| Data and resets into y's open raw connection, the right sequence/ack numbers told to x | y's connection went on. Control, the same from **y's own** cable: it broke |
| Envoy made anew with its networks attached in another order, then `docker restart` | the same answers; identity follows the subnet, not the interface order |

**No process of the host reached the cables or a service** (real host), which bears on [SEC-165](../../spec/SECURITY.md#who-may-reach-what):

| | another user `other` | root (the control) |
|---|---|---|
| The cables' gateway addresses, the trusted side, the private service | no route (cables are internal isolated): HTTP 000 | the same: 000 |
| A route added over the cable's host bridge first | refused (`Operation not permitted`) | root may add it, still 000 / `No route` |
| **Envoy's address on its way out** (a normal bridge the host can reach) | 000 | **TCP accepted, then Envoy resets it**: the source (the host, `10.96.9.1`) is on no cable, so it matches no filter chain. No HTTP byte |

So the filter-chain match by source subnet is a second wall: even where the host can open a TCP connection to Envoy (its outbound bridge), Envoy gives it nothing.

**A subnet given to a new client Z — the one case that needs care:**

| | Z at `private` | Z at the raw port | Packets of y's that reached Z |
|---|---|---|---|
| y's rules out, cable removed, subnet to z **at once** | refused (000/404) | refused | real host **0**; stand-in **1** (a drain-window packet) |
| The same, 6 s between the rules and the cable | refused | refused | 0, both places |
| Control: **y's rules left in place** | **200** | **`ONLY-Y-RAW`** | 2–3, both places |

Z was refused everywhere it should be. Z got y's rights **only** in the control, where y's rules were deliberately left bound to the reused subnet. The single stray packet on the stand-in in the simultaneous case is Envoy finishing a drain of y's old connection; it went to y's address, which by then was z's, and a 6 s wait (just over the 5 s drain time) closed it. On the real host it did not occur, because the removed cable's bridge is gone and Envoy's drained bytes leave by the old, now-dead interface.

## Verdict

**Confirmed**, on a real host and a stand-in, plain and Sysbox: Envoy chooses by the source subnet, and no client — with every capability, forged packets or forged headers — was taken for the client of another cable. The one condition is operational, below.

## Condition (for SEC-162 / the design)

Identity is by **subnet**, and subnets are reused. So the control plane must, when a cable goes:

1. take out that caller's rules **first**, then
2. wait until its connections have drained (the gateway's `--drain-time-s`, about 5 s, plus a margin), then
3. remove the cable and only then free its subnet for another client.

If rules are left bound to a subnet that is handed to a new client, that client gets the old one's full rights (the control). Today's broker hands out the first free `/28` (`src/broker/sandbox_api.py`), so a just-freed subnet is the next one given; the sessions service must hold back a freed subnet until a removed caller's rules are gone and its connections drained.

## Limits

- `iptables` backend only; `nftables` not tried. One run of each case.
- The real host is a VM, not bare metal.
- The "200 guesses of a handshake in the dark" that the attack script's heading mentions was not carried out; the injection used the real numbers read from a trace, which is more than an attacker on another cable has.

## Implications

- **SEC-162 holds** as the data-plane claim. Add the removal order above as the operational half.
- **The generator must write JSON, not YAML.** A caller literally named `y` was read by YAML as the boolean `true` and Envoy refused the file; Envoy then wrote the head of the rejected file to its log, which matters once a file carries a secret (experiment C).
- `direct_source_prefix_ranges` (stable, robust to untrusted downstream and upstream) is the right matcher; `source_prefix_ranges` would trust a spoofed source, `direct_source_prefix_ranges` takes the directly-connected peer.
