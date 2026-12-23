**Feasibility:** doable

# 6. The web UI: relays, demos, VS Code, the OAuth callback

Code at commit e6cb91fc. Builds on docker-stack's
[05-networking](../../docker-stack/findings/05-networking.md) and lab/009, lab/010 and lab/011
(ASM-09..11: host networking reaches `127.0.0.1`-published ports and a bridge does not, a
host-networked server on loopback is reached from the host, host networking keeps the hostname).
All three were confirmed. A′ took host networking for the web UI from them. Here the web UI may not
use host networking (C2 in [03](03-identity.md)), so its relays have to work another way.

## What the web server reaches today, and how it would without host networking

| What | Today | In the compose stack |
|---|---|---|
| the browser reaches the web UI | `127.0.0.1:8787` without a login (WEB-02, WEB-144; `drivers/web/main.py:18,87`), or behind `serve-oauth.py` on `127.0.0.1:8786` with oauth2-proxy on `0.0.0.0:4180` (WEB-15) | `web` publishes `127.0.0.1:8787` (or `--bind`'s address) from a static **front** network. Behind sign-in, an `oauth2-proxy` container publishes `0.0.0.0:4180` and reaches `web` on an isolated internal network of its own. Every local user still reaches `127.0.0.1:8787`, as today |
| the OAuth callback `https://<host>/oauth2/callback` (WEB-18) | oauth2-proxy on the host's `:4180` | unchanged from outside: a published port. **Fact**: a port published without a host address is "accessible via port 8080 on the host's IP addresses" in the page's example (port-publishing page) |
| the Host-name allowlist (WEB-242) | `hostname -I` (`drivers/web/main.py:63`) | in a bridged container that lists the **container's** addresses. The unit hands the host's names and addresses to the container in its environment instead (a code change, no assumption) |
| demo subdomains `<run>-<port>.<host>` and the 3 s probe | relayed to the live item's `upstream`, `127.0.0.1:<published>` (`drivers/web/domain/plugins.py:259-281`; `proxy.py:21-60`); demos published on `127.0.0.1` (DEV-59, WEB-23) | `upstream` names the demo container's **address and container port on run R's sibling network**, which `web` joins as a client. **No published port.** The demo container is also on `egress` for its outbound traffic, where the host has an address, so other local users are kept off its ports only by root's firewall rule (C6, ASM-38). Without the rule they reach it as today, at its egress address instead of a published port |
| an agent container's own ports (`pass_port`) | published on `127.0.0.1` (`src/broker/sandbox_api.py:169`) | the same, on run R's box network, where `web` is a client |
| VS Code | the plugin server `vscode.py` on a unix socket in a 0700 directory (WEB-116), relayed under `/plugins/vs-code/<RUN_ID>/` (WEB-143) | `vscode.py` in a container of its own, listening on an isolated network shared with `web` only. WEB-116's 0700 socket becomes "a listener on an isolated network only the web server is on". The VS Code sibling container is on run R's sibling network |
| git-workspace's `changes.py` (`docker exec` into the run's container, SEC-12) | a process of the web server | in a web-commands container. It needs Docker, so either the broker's socket (as today, rule 28's client widens) or a sandbox-service op for "exec in my run's container" (cleaner under the user's layering) |
| the gcp-vm broker's `host_id` (`gethostname()`, `plugins/gcp-vm/host/broker.py:304-306`) | the host's hostname | in a bridged container it is the container's. The broker's `stack.run` sets the container's hostname to the host's (`Hostname` in the create body, as `docker run --hostname` does). This is the docker-stack ASM-11 concern, which host networking solved there |

## The `web` container's networks

- **front** (static, non-internal: it must hold the published port, so it has a pool subnet). Only
  `web` (and `oauth2-proxy` where used) is on it.
- the services' **driver networks** (static, isolated), as a client.
- each run's **box** and **sibling** networks (per run, isolated), **as a client only**: no
  listener of `web` is bound there (C4), so an agent or demo container on them cannot reach the
  web API. **lab/036 makes this a condition**: with the web server's listener on `0.0.0.0`, the agent on
  the same run network reached it. Its listener must be bound to the `front` interface
  (`SO_BINDTODEVICE`, the interface found by its address at start), so a later `network connect` to a
  run network does not widen it. One more network connect per run and kind, about 0.1 s each (N5).

**Inference** (medium-high): this removes A′'s need for host networking and the published ports of
demos and agent ports. It closes their exposure to every local user only together with root's
firewall rule on `egress` (ASM-38), because those containers keep an address there that the host
reaches. The cost is a connect and disconnect per run and a
`upstream` that names a network address instead of a host port.

**Terminal runs** (`run.sh` without the web UI) lose the `127.0.0.1:<port>` demo URL (DEV-59 for
a run started from a terminal). Either the web UI relays them too, or the broker keeps publishing
on `127.0.0.1` for those (an open decision, D7 in [../decisions.md](../decisions.md)).

## Assumption to prove

Row of [../../assumptions.md](../../assumptions.md).

- **ASM-36**, `doable` with that condition ([lab/036](../../../lab/036-web-relay-run-network/README.md), Engine 29.10.2): the web server, in its container on a run's isolated network as a client, relays HTTP and WebSocket to a demo container's port there with no port published, and an agent container on that network cannot reach any listener of the web server.
