---
tests: []
verdict: confirmed
---

# 099: program routes (a declared host by its real name and port, through Envoy and a sidecar)

## Assumption

> A client reaches a declared host by its real name and port through Envoy and a sidecar, with no program of ours in the client.

Source: the task of 2027-01-02, D. It is what [GATE-10](../../src/services/gateway/spec/REQUIREMENTS.md), [GATE-11](../../src/services/gateway/spec/REQUIREMENTS.md) and [GATE-12](../../src/services/gateway/spec/REQUIREMENTS.md) rest on.

## Hypothesis

Envoy passes the raw TCP stream unread to the sidecar (`tcp_proxy`); for several HTTPS hosts sharing port 443 it picks the sidecar destination by the TLS **SNI** (`tls_inspector`, no decryption); the sidecar (a VPN-client stand-in) connects to the real host, whose name resolves only on its side. It fails if a connection is read/altered, a name leaks to the client side, or a down sidecar lets traffic through another way.

## Criteria (from the task)

Confirmed if: HTTPS to two hosts on 443, psql to one on 5432, ssh to one on 22 all work; names resolve only on the sidecar's side; while the sidecar is down, connections fail and none goes another way.

## Timebox

120 minutes. Used: about 75.

## Setup and versions

- Envoy v1.40.2 by digest; uid 1000, no capability, read-only root, no admin interface.
- Three isolated cables: **cl** (client↔Envoy), **side** (Envoy↔sidecar), **vpn** (sidecar↔targets, the stand-in for the VPN — only the sidecar and the targets are on it).
- Targets, reachable and nameable **only on the vpn network** (Docker network-aliases there): `web1.internal`, `web2.internal` (HTTPS 443, lab-CA certs, [svc.py](../envoy-gateway/svc.py)), `db.internal` (`postgres:17-alpine`, trust auth), `ssh.internal` (`sshd` from the stand image, key auth).
- **Sidecar** = the VPN program: [sidecar.sh](sidecar.sh), `socat` listeners `4431→web1:443`, `4432→web2:443`, `5432→db:5432`, `22→ssh:22`. On the side and vpn networks.
- **Envoy** ([gen.py](gen.py)): `:443` with `tls_inspector` and a filter chain per **SNI** (`server_names`) → `tcp_proxy` to the sidecar's per-host port; `:5432` and `:22` → `tcp_proxy` to the sidecar. All `tcp_proxy` (L4), nothing decoded.
- **Client**: stock `curl`/`psql`/`ssh` plus `/etc/hosts` mapping the real names to Envoy on the cable. **No program of ours.**
- Docker 29.10.2 (`iptables`), kernel 6.8.0-163, this engineer's sandbox (a stand-in host).

## How to run

`./run.sh` (about 70 s). Raw: [results/run.log](results/run.log).

## Results

| The task's point | Observed |
|---|---|
| Names resolve only on the sidecar's side | on the client, `web1.internal`/`db.internal` resolve to the **gateway** (via `/etc/hosts`); the real targets are nameable only on the vpn network |
| HTTPS to **two** hosts on 443 (SNI-routed, never decrypted) | `https://web1.internal/` → `service=WEB1`; `https://web2.internal/` → `service=WEB2`; **`ssl_verify_result=0, http=200`** — the client's TLS verified end-to-end against the lab CA, and **Envoy holds no key** |
| **psql** to one host on 5432 | `PostgreSQL 17.12 …` — a real libpq session end to end |
| **ssh** to one host on 22 | `ssh_ok host=<target>` — SSH's own MITM-proof channel survived the passthrough |
| Sidecar **down**: connections fail, none another way (GATE-12) | `https` → connection refused (000); `psql` → "server closed the connection"; the client has no other route (the names point at Envoy, which has no upstream; the vpn net is the sidecar's alone) |
| Sidecar **back** | `https://web1.internal/` → 200 |

## Verdict

**Confirmed.** A client with only stock tools and `/etc/hosts` reached two HTTPS hosts, a Postgres and an SSH server by their real names and ports, through Envoy (unread L4) and a sidecar; SNI routing distinguished the two 443 hosts without decryption; a down sidecar failed closed.

## The simplest way from Envoy to the sidecar

**Plain `tcp_proxy`, one Envoy listener per declared `host:port` → one `socat`-style listener on the sidecar** is the simplest and is all that `psql` and `ssh` needed. The sidecar knows the target from the port it received on.

The one addition: **several hosts that share a port** (the two on 443) cannot be told apart at L4 by port alone. There `tls_inspector` + `filter_chain_match.server_names` routes by **SNI** (no decryption) to a per-host sidecar port. So: `tcp_proxy` per `host:port`, and for a shared port, SNI filter-chain matching in front of it. (Passing the SNI on to the sidecar and letting it dial the host — e.g. `socat` with `openssl` SNI, or the real VPN's own resolver — would move the per-host port out of Envoy, but needs the sidecar to parse SNI; the Envoy-side SNI match is simpler and keeps the sidecar a dumb forwarder.)

## Limits

- `iptables` backend; one run. The "VPN" is a `socat` forwarder on an isolated network, not a real tunnel (`tun`). A real VPN sidecar (SEC-166: `NET_ADMIN` + `/dev/net/tun`) would resolve and route inside the tunnel; the passthrough contract at Envoy is the same.
- GATE-11 (refuse a run whose two program-routed hosts share a port where one is not TLS) is the **sessions service's** check, not Envoy's, and was not exercised here; this experiment shows why it is needed — Envoy can separate shared-port hosts only by SNI, which a non-TLS host does not send.
- Host-key/cert trust is the client's own (lab CA for HTTPS, `StrictHostKeyChecking=no` for ssh); Envoy is not in the trust path, which is the point.

## Implications

- **GATE-10 and GATE-12 hold** with `tcp_proxy` (stable, robust to untrusted downstream) and `tls_inspector` (stable, robust to untrusted downstream **and** upstream); nothing of the client's is a program of ours.
- **GATE-11 is confirmed necessary:** two hosts on one port are separable only by SNI, so a non-TLS host sharing a port with a TLS one cannot be distinguished — the sessions service must refuse that run, as GATE-11 says.
