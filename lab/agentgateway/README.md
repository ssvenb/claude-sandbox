# The stand of 077 to 086

Not an experiment: what these ten share. They ask one question of the user's (2027-01-01): can **agentgateway** be the one policy point of the design with containers on three levels ([15-levels](../../research/existing-projects/findings/15-levels.md#the-decisions)), in OpenShell's place?

- **Gateway:** agentgateway v1.9.0, the newest release on 2027-01-01 (published 2026-12-30), image `cr.agentgateway.dev/agentgateway@sha256:0901adf21d6f3826ecefb63724e1501704815eb7e60fd09e9382200624f10673`, commit `c6589dd8`. It runs as it is, with a `config.yaml` from a mounted directory.
- **Sessions:** plain containers ([Dockerfile.session](Dockerfile.session): Node 22, git, gh, psql 17, ssh, Claude Code 2.1.358), uid 1000, no capabilities, each on an isolated network of its own with the gateway as `.2` and itself as `.10`. Debian's packages are not pinned; the base image is by tag.
- **Services:** [svc.py](svc.py) says what it saw; [wsc.js](wsc.js) is a WebSocket client.
- **[stand.sh](stand.sh)** makes and removes all of it. Each experiment has names and subnets of its own (`10.<number>.x.0/24`), so that they run beside each other: seven of them together took 98 s, the time of the longest, 085. `KEEP=1 ./run.sh` leaves one standing.
- **Where it ran:** Docker 29.10.2 in a Sysbox sandbox, kernel 6.8.0. Not a real host: Docker's firewall rules ran in that sandbox's namespace.
- The criteria are the task's, set before the runs. These READMEs were written after the first runs, not before.

**What every gateway of ours would need besides its rules** (found in 079 and 085):

| Setting | Why |
|---|---|
| `--sysctl net.ipv4.ip_forward=0` on its container | Docker turns forwarding on; a session with root and `NET_ADMIN` then sends packets through the gateway's container past every rule |
| `AGENTGATEWAY_DYNAMIC_BACKEND_BLOCKED_CIDRS` with the private ranges | Else "open internet" includes our own services and the other sessions |
| `statsAddr`, `readinessAddr` on loopback | Else every session reads the gateway's metrics |
| `normalize` with four rules | Else `/sessions/a/../b` passes as a's |
| `connectionMinTerminationDeadline` | Else a stop cuts WebSockets and tunnels at once |
| `frontendPolicies.tcp.keepalives` of 3 s, 2 s, 2 tries (found in [087](../087-service-without-security/README.md)) | Else a caller that is gone without a word is not noticed for 15 s and more |
| `http: {version: HTTP/1.1}` towards a service that speaks no HTTP/2 (087) | Else a caller that speaks HTTP/2 gets no answer |
| The host's own public addresses in `AGENTGATEWAY_DYNAMIC_BACKEND_BLOCKED_CIDRS` too (found in [095](../095-real-host/README.md)) | Else every session reaches the host's services at them |

<a id="087-to-095"></a>
# 087 to 095: all security at the gateway

The second round, for the user's decision of 2027-01-02: agentgateway as the central component, and only application code in the containers. Each container has a network of its own whose one other member is the gateway ([own.sh](own.sh), on top of `stand.sh`).

```mermaid
flowchart LR
  B["browser"] --> WS["web server"]
  WS <--> WD["web driver"]
  H["run.sh on the host"] -. "open: decision 1" .-> G
  WS -- "session pages" --> G
  WD -- "ops, as driver" --> G
  X["run a: executor, broker"] -- "ops, about run a" --> G
  A["run a: agent, demo, editor"] -- "by rule alone" --> G
  G(("agentgateway"))
  G --> S["services, no security code"]
  G --> A
  G -- "adds the key" --> U["upstreams, internet"]
```

## Can it carry all security mechanisms?

**Yes for who may call what, for what leaves a session, and for the keys on the way out. Not for three things**, which stay ours:

1. **What depends on state**: that a run is open, that a session is the asking lead's own, how many it may start. The gateway remembers nothing.
2. **Making tokens**: GitHub's, Claude's and Copilot's logins and their renewal. The gateway reads them from files.
3. **The containers themselves**: starting them through the Docker broker, without capabilities, each on its network. The gateway's wall is these networks.

So the containers hold application code with its own checks of state, and no more keys, handshakes or lists of callers.

**What would go, and what would come** (inference, from reading the code; line counts of today's files):

| Goes | Files | Requirements |
|---|---|---|
| The handshake | `src/services/interface/sealed.py` (236), its part of `connection.py`, `server/__init__.py` | SEC-97, 98, 102, 104; SVC-28, 75, 86 |
| Keys and tokens | their part of `wire.py`, of root's `stack.py`, of the sandbox service and the executors | SEC-99, 101, 125, 116 and parts of 124; SVC-24, 29, 30, 32, 45 |
| An op's check of its caller and run | in `server/__init__.py`; the declaration stays, as the gateway's data | SVC-25, 26, 27 move to the gateway; of SVC-31 "its run is open" stays |
| The credential proxy's data plane | most of `proxy.py` (739), `forward.py` (169), `credential-proxy.sh` (57) | CPX-01, 07, 08 become rules; CPX-02, 03, 05, 09, 10 stay, with the generator; **CPX-04 and 06 stay with the writer of the token files**: if it does nothing when a provider fails, the gateway goes on with the old token, so it has to put a fixed 502 in the route's place (shown in 092) |
| The runs' networks as they are, a plugin process's secret | in the sandbox service | NET-01 to 04, 06; SEC-115 |
| **Would be contradicted** | | **SEC-103**: no caller by its address |

| Comes | Size in the lab |
|---|---|
| The generator of the gateway's file, and its check before it is used | 20 lines for ops and sessions (090), 40 for credential routes (092); real ones are longer |
| The HTTP form of the ops, in the services' shared half and the client | not written |
| The gateway on each container's network, also after it was made anew | one connect for each |
| A writer of token files from the providers' jobs, which also closes the route when one fails | not written |
| The way in from the host | by decision 1 |

**What it costs in return:** one program reads hostile traffic, holds every key and is on every network. Whoever takes it over has everything; today a service taken over has its part.

<a id="decisions"></a>
## Decisions of the user's

**Asked on 2027-01-02, put aside by the user for further research first.** No verdict depends on them.

| | Ways, with what was measured | Recommendation |
|---|---|---|
| **1. The way in from the host** ([093](../093-from-the-host/README.md)) | **Unix socket**: no secret, no port; one relay container more. **Client certificate**: nothing more to run; a CA and two certificates to make and renew. **Token over TLS**: a token and a certificate; without TLS another user got the token | the unix socket |
| **2. Who is a caller** ([087](../087-service-without-security/README.md)) | **The container**: nothing minted; which plugin of a run asks is unproven, so one could read another's private data. **A container for each plugin**: proven; about 0.6 s and a network more for each (inference from 090). **A token for each plugin**: today's distinction, and today's minting | the container: by SEC-29 a run's plugins and agent code share one process with no boundary already. The experiments went on with this |
| **3. One gateway or two** ([091](../091-all-depends-on-it/README.md)) | **One**: about 8.7 s without any call after a crash at 62 networks. **That is on the edge of ending every open run**: a service closes a run 8 to 10 s after its last connection ended (SVC-34). **Two standing**: no new call failed; 16 MiB and one connect (0.12 s) for each container more | two |

**Smaller ones, met on the way:**

| | Recommendation |
|---|---|
| 4. Plain HTTP between a container and the gateway, readable by root of the host alone (095) | accept |
| 5. One gateway for the sessions and the trusted side, or one for each, so that what reads hostile traffic is not what guards the services. Not tried. [Page 11](../../research/alternatives/findings/11-central-gateway-design.md), written at the same time, recommends one for each | as page 11 says; weigh it together with 3 |
| 6. Routes at `http://credproxy/<route>/` in place of `127.0.0.1:<port>`: projects' settings change (092) | accept |
| 7. A broker is always of one run (089) | make it a rule |
| 8. `accessBoundary` at Google (UPX-15) has no counterpart (092). **Dropping it gives each such route the account's whole token.** Ways: a job of ours mints the narrowed token into a file; or the field goes, and an account of its own with few rights takes its place | keep it by the job if anybody uses it; until then refuse the field, never ignore it |
| 9. How long open streams and tunnels may go on when a gateway is replaced (091) | as short as ours connect again; an `ssh` session of hours needs hours |
| 10. SEC-103 says the opposite of this design | reword it with the design |
| 11. Services with no check at all, as tried here, or with their own list of callers kept as a second wall, which [page 11](../../research/alternatives/findings/11-central-gateway-design.md) makes a condition | keep the list: it is there already, and by 087 the caller's name in the header can be compared with it |

**Not claimed here:** ASM-131 to ASM-136 came with page 11 while this ran, and stay `untested`. 087 covers a part of ASM-133 (not a WebSocket's opening request, the inside of a `CONNECT`, or a service with its own list). **ASM-131 matters most**: all of this rests on the address, and the stand leaves Docker's `rp_filter` as it is, not strict.

**Still open besides:** a real Claude login through the gateway (ASM-129, left open by the user); the gateway under `docker compose`; a real service of ours over HTTP; UDP.
