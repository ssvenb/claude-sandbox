**Feasibility:** no assumptions

# The second PoC: all security at the gateway

Of 2027-01-02, from pull request #621: [the shared stand](../../../lab/agentgateway/README.md#087-to-095) and lab/087 to 095, agentgateway v1.9.0. [Plan](../plan.md#follow-up-central-gateway-poc). It tries the design that [page 11](11-central-gateway-design.md) judges from the literature and [page 13](13-zero-trust-for-agents.md) holds against other mechanisms. **Nothing is decided by this page**: neither the design nor any of its [open points](#decisions).

**The question:** can agentgateway carry all security mechanisms, so that the containers hold application code alone? It is the user's decision of 2027-01-02 on what to try, put as a question: "The agentgateway will become the central component, implementing all security mechanisms. The containers all carry only application code."

Marks: **[I]** our inference; **[E]** estimate. All else is from the README linked.

## Answer

**Yes for three things: who may call what, what leaves a session, and the keys on the way out. Three others stay ours**: what depends on state, making tokens, and the containers themselves ([below](#ours)). All nine experiments are `confirmed`, each within its limits. The services in them were stand-ins; none of ours was moved.

**All of it rests on the address a caller has, and that has not been tried fully**: whether a container can take another's is ASM-131, still `untested`.

## The experiments

| Experiment | What it shows | Verdict | Its main limit |
|---|---|---|---|
| [087 a service without security code](../../../lab/087-service-without-security/README.md) | Ops over HTTP, allowed by caller and by run: five callers × nine ops as declared. Some 30 forgeries over HTTP/1 and some 20 over HTTP/2: none passed. A new run is one line of data for each container | `confirmed` | The caller is the container, not a plugin in it. A stand-in with seven ops |
| [088 our own wire passed through](../../../lab/088-own-wire-through/README.md) | As TCP the gateway decides on a connection, not on an op. It can name the caller only by a port of the service's | `confirmed` | Our two wire modules on a small service. Keeping the wire keeps the security code |
| [089 into a session](../../../lab/089-into-a-session/README.md) | A run's broker and executor reach their own run's containers by HTTP and `ssh`, no other's. A misled broker is refused at the gateway | `confirmed` | **Only with a broker for each run.** One for all runs reached the other run |
| [090 many networks](../../../lab/090-many-networks/README.md) | 62 networks at 16 MiB. They come and go and no open connection ends. About 0.9 s of networks, connects and rule for a session of three. On to 150, nothing refused | `confirmed` | The sandbox's Docker; two of each session's three containers idle |
| [091 all depends on it](../../../lab/091-all-depends-on-it/README.md) | Stopped, nothing reaches anything. A handover, and a crash of one of two standing, failed no new call. A crash of a single one: about 8.7 s without | `confirmed` | Not with our services. Open connections end at the deadline, or at once in a crash |
| [092 credential routes](../../../lab/092-credential-routes/README.md) | The credential proxy's routes as rules, each for its own run, the key from a file | `confirmed`, **save `accessBoundary`** (UPX-15), which the generator refuses | Stand-ins, not Google. CPX-04 and CPX-06 need a writer of ours |
| [093 from the host](../../../lab/093-from-the-host/README.md) | Unix socket, client certificate, token over TLS: each serves the user and refuses another local user. Without TLS another user got the token | `confirmed` | Root and the `docker` group can do everything, as today |
| [094 the web edge](../../../lab/094-web-edge/README.md) | Chromium has the web UI, demos and editors; no driver is on a session's network | `confirmed` | No VS Code, no sign-in in front; `http` and `.localhost` names |
| [095 a real host](../../../lab/095-real-host/README.md) (**[ASM-130](../../assumptions.md)**, now `doable`) | A session gets nowhere but through the gateway, also as root with `NET_ADMIN`; another local user neither connects to a container there nor reads the traffic | `confirmed` | **A virtual machine with plain `dockerd`, not bare metal.** Ping and IPv6 against the host's own addresses only. `nftables` not tried |

<a id="ours"></a>
## What stays ours

1. **What depends on state**: that a run is open, that a session is the asking lead's own, how many it may start.
2. **Making tokens**: GitHub's, and Claude's and Copilot's logins with their renewal. The gateway reads them from files.
3. **The containers**: starting them, without capabilities, each on its network. Those networks are the gateway's wall.

## What would go, and what would have to be written

By [the stand's tables](../../../lab/agentgateway/README.md#087-to-095), which also name the requirements; **inference from reading the code**, with the line counts of whole files as they are today.

| Would go | Would have to be written |
|---|---|
| The handshake: `sealed.py` (236 lines) and its parts elsewhere | **The HTTP form of the ops**, in the services' shared half and the client. Not written |
| Service keys and tokens, the secret of a plugin's process | The generator of the gateway's file, with its check before use: 20 lines for ops and sessions, 40 for credential routes in the lab; real ones are longer |
| An op's check of its caller and run. The declaration stays, as the gateway's data | The gateway put on each container's network, also after it was made anew |
| The credential proxy's data plane: most of `proxy.py` (739), `forward.py` (169), `credential-proxy.sh` (57) | **A writer of token files**, which also closes the route when a provider fails. Not written |
| The runs' networks as they are | The way in from the host, by the user's choice |

SEC-103 (no caller by its address) says the opposite of the design and would have to be reworded with it. Page 11's estimate of the sum, [about even](11-central-gateway-design.md#against-what-we-have), is neither confirmed nor refuted: the largest piece was not written.

<a id="settings"></a>
## The settings that are not the defaults

**Seven in the PoC**: page 10's five and two more. One of the five grew.

| Setting | Found in |
|---|---|
| `net.ipv4.ip_forward=0` on its container | 079 |
| Blocked addresses: the private ranges, **and the host's own public addresses**, else every session reaches the host's services there | 079, 095 |
| `statsAddr`, `readinessAddr` on loopback | 079 |
| `normalize` with four rules | 080 |
| `connectionMinTerminationDeadline` | 085 |
| **Keepalives of 3 s, 2 s, 2 tries** | 087 |
| **HTTP/1.1 towards a service that speaks no HTTP/2**, else a caller with HTTP/2 gets no answer | 087 |

**And one rule besides, which [the stand's table](../../../lab/agentgateway/README.md) does not list**: `networkAuthorization` with the callers' addresses, on the gateway's port. Every local user of the host reaches each of the gateway's ports at its address on its way out, published or not. By the rules on routes alone such a user is answered 403 ([093](../../../lab/093-from-the-host/README.md)); with this rule the connection is cut before a request is read ([095](../../../lab/095-real-host/README.md)). In 095 it stood on the port for ops; the port for the open internet had a rule on its route alone.

**Page 11 adds two that the PoC did not set**: strict `rp_filter` (ASM-131) and the log's fields (ASM-134). With both it is nine, and the rule. Where an earlier entry of the log says "seven", it means the five and these two.

## What to watch

- **A caller that is gone without a word.** With the default keepalive the service did not notice within 15 s, with the setting after about 5 s. Closing a run hangs on it (SVC-34), and SVC-79 asks for 10 s.
- **Other local users at the gateway's ports.** They reach them at its outward address, so each port needs `networkAuthorization` ([above](#settings)); without it only the rules on the routes stand between them and the services.
- **A provider that fails.** The gateway goes on sending the old token, and a deleted key file goes on being used. So our writer has to put a fixed 502 in the route's place, and to take a credential away the route has to go.
- **`--validate-only` accepts a rule that names a field that does not exist**; that rule then refuses everybody.
- **One run's mistake holds up all.** A missing secret file makes the gateway refuse the whole new file; started anew with it, it does not start.
- **A crash of a single gateway is on the edge of ending every open run**: 8.7 s at 62 networks, against the 8 to 10 s of SVC-34. From the requirement, not run with our services.
- **One request failed once**, just after the smuggling attempts (`upstream call failed`). Cause unknown, not seen again.
- **One program reads hostile traffic, holds every key and is on every network.** Whoever takes it over has everything; today a service taken over has its part.

<a id="assumptions-touched"></a>
## What it says on the assumptions left

Only ASM-130 was decided. The others keep their status.

| | What the PoC adds | Still to show |
|---|---|---|
| ASM-129 | Nothing | Claude's real login |
| **ASM-131** | Nothing. In [078](../../../lab/078-gateway-who-calls/README.md) one try from a network of its own had failed; the stand leaves Docker's `rp_filter` as it is | With strict `rp_filter`, the other ways of the row, and UDP. **The design rests on it** |
| ASM-132 | Part: every caller asked for every op (087, by hand); three of four broken files found by validation (092) | Generated probes, the ten planted mistakes, `h2c`, two versions |
| ASM-133 | Large part (087): the header sent itself, twice, in capitals, with `_`, with an invalid byte, in the trailers, named in `Connection`, over HTTP/2 | A WebSocket's opening request, inside a `CONNECT`, a service with its own list |
| ASM-134, ASM-135 | Nothing | All |
| ASM-136 | Nothing measured. A session took an ended one's place once, rule taken away first (090), but old rights were not probed | All |
| ASM-137 | One gateway's memory: 16 MiB on 62 networks (090) | Thirty of them side by side |

**Not tested besides:** a real service of ours over HTTP · the gateway under `docker compose`, and who puts a new one on the open runs' networks · Google itself · bare metal · UDP · more than 150 networks · separate gateways for sessions and trusted side.

<a id="decisions"></a>
## Open decisions of the user's

The PoC asked the first three on 2027-01-02. The user put them aside for research first, which is page 13, and has not answered since. **All entries are recommendations, of the PoC's engineer or of the page; none is decided.** "–": says nothing on it.

| Decision | The PoC | Page 11 | Page 13 |
|---|---|---|---|
| **1. The way in from the host**: unix socket, client certificate, token | Unix socket: no secret; one relay container more | None; it held a secret to be needed there, which 093 shows is not so | Unix socket |
| **2. Who is a caller**: the container, a container for each plugin, a token for each plugin | The container | A container for each caller that must differ | The container, and one of its own for a plugin whose rights must differ. No token |
| **3. One gateway or two** | **Two identical ones standing**, against a **crash**. On separate ones: "as page 11 says", weighed together with this | **One for the sessions, one for the trusted side**, against a **takeover** | Two as on page 11, **but not both at once: only the sessions' gateway runs until the trusted side moves over**, and the second comes with that move. One for each session, with one for the trusted side, as the stronger form |
| 4. Do services keep their lists of callers? | Yes | Yes, a condition | Yes |
| 5. The handshake | Can go, by 087; when is not said. Reword SEC-103 with the design | Goes last | Keep for now, later a client certificate, not the address alone |
| 6. Ops over HTTP, or today's wire | Left open; by 088 the wire replaces nothing in the services | Left open | Left open; rules by op and today's handshake exclude each other |
| 7. Plain HTTP between container and gateway, readable by the host's root alone | Accept | – | – |
| 8. Routes at `http://credproxy/<route>/` in place of `127.0.0.1:<port>`; projects' settings change | Accept | – | – |
| 9. A broker always belongs to one run | Make it a rule | – | – |
| 10. `accessBoundary` at Google. **Dropped, the route has the account's whole token** | Keep it by a job of ours if anybody uses it; until then refuse the field, never ignore it | – | – |
| 11. How long open streams go on when a gateway is replaced | As short as ours connect again; an `ssh` session of hours needs hours | – | – |
| 12. Follow a new version about every month? | – | Needed, else do not adopt | – |
| 13. May the gateway's log hold every request? | – | Asks; calls it the best side effect | – |

**On 3, the two "twos" are different things** [I, high]. Two identical gateways each hold all keys and paths, so they do not help against a takeover. One for each side is still single on its side, so its crash stops that side. They can be combined: a standing pair for each side is four containers, about 64 MiB [E, four times 090's figure]. Not tried.

## Recommendation

[I, medium] **All five of page 11's conditions stand after the PoC, which corrected two of its points** (a plain crash is not harmless, the way in from the host needs no secret). **Before the user decides on adoption, ASM-131 should be run**: if it is refuted the address cannot be the identity and a [certificate for each container](12-mesh-for-docker.md) takes its place. *Trade-off:* one more experiment before a decision. What is then left is mostly work and choice: the HTTP form of the ops, and the table above.

**Confidence:** high on what each experiment shows, as scripts and logs were reviewed; medium on the whole together, since no one run had all of it and none a service of ours.
