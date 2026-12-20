**Feasibility:** doable

# 5. Networking

Code at commit 075e1c18.

## What the host side does on the network today

| What | Where | Evidence |
|---|---|---|
| The web UI listens on `127.0.0.1:8787` by default, or on `--bind HOST` without a login | `drivers/web/main.py:93,105,123`; WEB-02, WEB-03, WEB-144 | |
| It accepts as Host names the machine's own names and IPv4 addresses, found with `hostname -I` | `drivers/web/main.py:55-63`; WEB-242, WEB-05 | |
| It probes a demo's published port at `127.0.0.1:<port>` every 3 s | `drivers/web/domain/plugins.py:250` | |
| It relays demo subdomains `<run>-<port>.<host>` to `127.0.0.1:<published>` (HTTP and WebSocket) | `drivers/web/front.py:47-49`, `drivers/web/proxy.py:53`; WEB-20..24 | |
| Agent containers publish ports on the host's `127.0.0.1` by default | `src/broker/sandbox_api.py` (`PORT` `host_ip` default `127.0.0.1`) | |
| dev-server publishes on `SANDBOX_WEB_BIND` (or 127.0.0.1 behind serve-oauth) | `plugins/dev-server/plugin.py:121-131`; DEV-59 | |
| serve-oauth.py runs oauth2-proxy on `0.0.0.0:4180` and the server on `127.0.0.1:8786` | `drivers/web/serve-oauth.py:98-113`; WEB-15 | |
| VS Code is reached over a **unix socket**, not TCP | `drivers/web/proxy.py:50`; WEB-116, WEB-143 | |
| The services speak unix sockets only; jobs reach out (GitHub, GCP, the APIs credproxy fronts, webhooks, the gcp-vm's port 22) | the Explore sweep; `src/services/credproxy/host/proxy.py:329,391,410` | |

## Experiments ([E3](../experiments/e3-loopback.md))

| Web UI container | Reaches the agent's `127.0.0.1:<published>` | Reached on the host's `127.0.0.1:8787` |
|---|---|---|
| `network_mode: host` | **yes** (200) | **yes** (200) |
| default bridge | no (connection refused: its loopback is its own) | only with `-p 127.0.0.1:8787:8787` |
| bridge + `host.docker.internal:host-gateway` | no: the port is published on the host's loopback, not the gateway | — |

## Is `network_mode: host` required?

**Yes, for the web UI (high confidence).** Without it, every relay to a run's published port
breaks: demos, dev-server items, the 3-second probe. The only bridged alternative publishes agent
ports on the Docker bridge's gateway address and points the web UI at `host.docker.internal`. That
makes every run's dev server reachable from **every other container on that bridge, agent
containers included**. That is a regression against DEV-68, DEV-73 and WEB-23 ("demos on 127.0.0.1
only"). Also `hostname -I` (WEB-242) would list the container's addresses, not the machine's.

With host networking the semantics stay exactly as today: same bind address, same login rule
(WEB-144, WEB-13/14), same Host-name list, and the same hostname, which the gcp-vm broker's VM
label depends on ([E5](../experiments/e5-hostname.md)). Docker documents that host mode shares the
host's network namespace and ignores `-p` ("Published ports are discarded when using host network
mode"), supported on "Docker Engine on Linux" (docs.docker.com/engine/network/drivers/host/,
accessed 2026-12-20).

Constraints that follow:

- userns-remap is incompatible with `--network=host` (userns-remap docs), so set
  `userns_mode: host` (see [problem 3](03-uid-broker.md)).
- Under rootless Docker, `--net=host` meant RootlessKit's namespace before Engine v29.5
  (rootless troubleshooting page). Out of scope, as [problem 3](03-uid-broker.md) says.
- In option B, only the web container strictly needs host networking. The others need outbound
  traffic only. **Inference**: putting all of them on host networking is simpler and costs
  nothing, since they listen on unix sockets only.

The OAuth callback (`https://<host>/oauth2/callback`, WEB-18) is unaffected: oauth2-proxy listens
on the host's `0.0.0.0:4180` as before. It must be **in the services image** (today it is
"installed separately" on the host, WEB-16).

## Assumptions to prove

Each is a row of [assumptions.md](../../assumptions.md), with the full wording there. E1–E6 ran in this research's nested sandbox (Docker inside a user namespace), not on a real host and not as `lab/` experiments, so they did not decide the rows. The `lab/` experiments of 2026-12-20 did (ORC-263); their verdicts are in [assumptions.md](../../assumptions.md) and folded in on [lab-verdicts](../lab-verdicts.md).

- **ASM-09**: the web UI reaches `127.0.0.1`-published ports only under host networking. [E3](../experiments/e3-loopback.md) (a)–(c) already settle it. **Lab verdict:** confirmed → doable, [lab/009-loopback-reach](../../../lab/009-loopback-reach/README.md) (2026-12-20).
- **ASM-10**: a host-networked server on `127.0.0.1` is reachable from the host and not from a bridged container. [E3](../experiments/e3-loopback.md) (d) and (e) already settle it. **Lab verdict:** confirmed → doable, [lab/010-loopback-listen](../../../lab/010-loopback-listen/README.md) (2026-12-20).
- **ASM-11**: host networking keeps the host's hostname. [E5](../experiments/e5-hostname.md) already settles it. **Lab verdict:** confirmed → doable, [lab/011-hostname](../../../lab/011-hostname/README.md) (2026-12-20).
