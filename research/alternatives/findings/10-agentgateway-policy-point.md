**Feasibility:** open

# agentgateway as the one policy point of the levels design

Of 2027-01-01, from the PoC of pull request #618: [the shared stand](../../../lab/agentgateway/README.md) and lab/077 to 086, agentgateway v1.9.0. **Nothing is decided by this page**: neither agentgateway nor the [levels design](../../existing-projects/findings/15-levels.md#the-decisions), OpenShell or Docker Sandboxes.

**The user's question:** "Could we make the agentgateway our central policy enforcement if we move to the 'containers on different levels' architecture? So everything that is not injected into the container directly goes through the gateway?"

**The next question**, of 2027-01-02, all internal traffic through it on the trusted side too, and no security in the services: [page 11](11-central-gateway-design.md); what others use for agents: [page 13](13-zero-trust-for-agents.md); **the second PoC, which tried it: [page 14](14-central-gateway-poc.md)**. The [five settings](#defaults) below have grown since: two more from that PoC, two from page 11 ([all of them](14-central-gateway-poc.md#settings)).

## Answer

**Yes for what was tried, with two clauses open and three reservations.** Eight of ten experiments are `confirmed`, each within its limits; two are `inconclusive`, both for want of a run with a real Claude login. None is refuted.

- **It rests on Docker networks.** That there is no way round the gateway comes from a network that leads only to it (079). With one for each session the address also says who calls, and nothing is minted (078). This is against a part of the user's [decision 7](../../existing-projects/findings/15-levels.md#the-decisions): "no Docker networks of ours for access control".
  The gateway can know its callers by a secret of ours instead: a login on `CONNECT`, a client certificate or a bearer token. That is against the other part, no "self-maintained tokens".
- **Its defaults are open.** [Five settings](#defaults) have to be right.
- **It decides what passes, no more.** It starts no container, mints no token and remembers nothing. [What stays ours](#ours) follows from that.

"Everything" means HTTP, and TCP by `CONNECT` or by a port of the gateway. UDP through it was not tried. Programs that know no proxy need help (`psql`: `socat`, or a port for each database).

## The experiments

| Experiment | What it shows | Verdict | Its main limit |
|---|---|---|---|
| [077 egress](../../../lab/077-gateway-egress/README.md) ([ASM-117](../../assumptions.md)) | On the real GitHub, with a placeholder in the container: one session pushed and opened a pull request, the other was refused at the gateway. A replaced token file counted after about 1.1 s. Other hosts pass unread | **`inconclusive`** | That Claude Code answers a prompt through it is not shown. The limit to one repository does not cover GraphQL |
| [078 who calls](../../../lab/078-gateway-who-calls/README.md) | The address is enough with a Docker network for each session; nothing is minted. A login on `CONNECT`, a client certificate and a bearer token work too, each a secret of ours | `confirmed` | On a shared network, root with `NET_ADMIN` takes the other's address |
| [079 no way round](../../../lab/079-gateway-no-way-round/README.md) | Sessions reach only the gateway, and nothing when it is stopped | `confirmed` | Only with three settings that are not the default. In a sandbox; since then on a virtual machine with plain `dockerd` ([lab/095](../../../lab/095-real-host/README.md)) |
| [080 a path for each session](../../../lab/080-gateway-path-per-session/README.md) | One shared service; the other session's path is refused in 20 spellings | `confirmed` | Only with `normalize`. The service must not decode paths twice |
| [081 rules change](../../../lab/081-gateway-rules-change/README.md) | A changed file counts after about 0.3 s; the other sessions' connections go on | `confirmed` | What is open under a rule taken away goes on too |
| [082 TCP](../../../lab/082-gateway-tcp/README.md) | `ssh` and `psql` into two VPNs with the same private address, told apart by name, allowed by session | `confirmed` | The VPNs are stand-ins |
| [083 MCP by role](../../../lab/083-gateway-mcp-by-role/README.md) | Tools by caller, and a list of roles that each lead may start: one line for each lead and a shared rule of five | `confirmed` | It cannot count or remember. Server and model are stand-ins |
| [084 inwards](../../../lab/084-gateway-inwards/README.md) | The browser reaches each session's server and WebSocket at a name of its own; in Chromium, Firefox and WebKit one session's page does not reach the other's server | `confirmed` | **Save by opening it in the tab.** `http` with `.localhost` names only; no sign-in tried |
| [085 restart](../../../lab/085-gateway-restart/README.md) | Sessions outlive a restart. A second gateway takes over without a failed request | `confirmed` | Open connections survive only a handover, and only for a minimum time set beforehand. Measured with one session |
| [086 Claude's login](../../../lab/086-gateway-claude-login/README.md) | Claude Code works with a placeholder, the gateway adds the token | **`inconclusive`** | Against a stand-in of the API only |

<a id="ours"></a>
## What stays ours

- **Minting GitHub's tokens, by role and repository.** The gateway reads them from files. Where `/graphql` is open, the token is the real limit and the gateway's rules a second one.
- **Renewing Claude's login**, if it stays a login as today's. A setup token, good for a year, would need none.
- **Writing each session's rules**: about 20 lines for a session with GitHub (077), one line for a lead (083).
- **`maxSessions`, and who owns which session**: in the delegation service, which must know its caller all the same, by path (080).
- **Starting containers and their networks**, and the wall around the agent's process (**inference**, high: the gateway is a proxy).

## What to watch

<a id="defaults"></a>
**The open defaults**, and what closes them ([the stand's list](../../../lab/agentgateway/README.md)):

| By default | Setting |
|---|---|
| Docker lets the gateway's container forward packets: root with `NET_ADMIN` in a session gets out past every rule | `--sysctl net.ipv4.ip_forward=0` |
| "Open internet" includes our own services and the other sessions, and the host's services at its public addresses ([lab/095](../../../lab/095-real-host/README.md)) | `AGENTGATEWAY_DYNAMIC_BACKEND_BLOCKED_CIDRS` with the private ranges **and the host's own public addresses** |
| Every session reads the gateway's metrics | `statsAddr`, `readinessAddr` on loopback |
| `/sessions/a/../b` passes as a's | `normalize` with four rules |
| A stop cuts WebSockets and tunnels at once | `connectionMinTerminationDeadline`; for an `ssh` session of hours it must be hours |

**Two rules that fail without a word:** `mcpAuthorization` does not see a tool's arguments, though the reference lists them, so a rule there let a forbidden role through (083; `mcpGuardrails` does see them). And a `policies:` entry whose target matches nothing was ignored (084).

**GraphQL:** `gh` reads and writes at one path, `/graphql`. The gateway can refuse whatever has the word `mutation` in it, but cannot keep queries to one repository. Without `/graphql`, `gh pr …` is lost and REST remains (077).

**Two proposals, not decided** (from the report of 2027-01-01 by #618's reviewer, relayed by the lead; not in the pull request):

1. One generated base configuration for the gateway, with a test that fails when a required setting is missing.
2. Tokens by role and repository as a requirement of the design.

## Against the same design with OpenShell

"Read" means found in OpenShell's documentation or source ([pages 15](../../existing-projects/findings/15-levels.md) to [18](../../existing-projects/findings/18-vpn-per-credential.md)), not run. ASM-104 and ASM-106 to 112 are all `untested`; **agentgateway's results decide none of them**, as they name OpenShell.

| Point | agentgateway | OpenShell | Shown by |
|---|---|---|---|
| Shared service, a path for each session (ASM-111) | Shown (080) | Read | **agentgateway** |
| A TCP rule added and taken away while the session runs (ASM-111) | Shown with a raw tunnel (081), **but what is open goes on** | Read; it closes connections whose rule changed | **agentgateway**, but for the closing |
| Two VPNs with the same address (ASM-108) | Shown with stand-ins (082), without a router or name server of ours; programs must be told the way | Read: needs a router and a name server of ours; programs need no setting | **agentgateway**; ASM-108 asks more (HTTPS, no proxy setting, one VPN stopped, a third added) |
| One VPN | By the same way (082), with a `CONNECT` proxy in the VPN's container | Shown with a stand-in (ASM-82, [054](../../../lab/054-vpn-by-policy/README.md)): HTTPS, HTTP and raw TCP, no proxy setting in the programs, **but with a proxy, a name server and a supervisor image of ours** | both |
| No way round | Shown (079): TCP, UDP, DNS, other containers, also as root with `NET_ADMIN` and with the gateway stopped; in a sandbox and on a virtual machine with plain `dockerd` (095), with three settings that are not the default | In part (050): two public addresses refused without our proxy, private ones refused by our proxy; UDP not tried, nor with the gateway stopped | **agentgateway** more fully |
| Browser to a session's server (ASM-109) | Shown for a page and a WebSocket (084); VS Code not tried | Read | **agentgateway**, in part |
| MCP by tool and argument | Shown (083) | By tool: read | **agentgateway** |
| `git push` and a pull request with a placeholder | Shown (077) | Shown for `GET` alone ([050](../../../lab/050-open-internet-proxy/README.md)); push is ASM-99, `untested` | **agentgateway** |
| Open internet | By itself, HTTPS on port 443 passed on unread (077) | Shown, but by a forward proxy of ours (050) | both |
| Restart of the gateway | Sessions go on (085) | Sandboxes stop and start anew (ASM-72, [052](../../../lab/052-gateway-restarts/README.md)) | both; **the result speaks for agentgateway** |
| Claude's login by placeholder | Stand-in only (086) | Stand-in only (ASM-47, [053b](../../../lab/053b-claude-by-placeholder/README.md)) | neither |
| Who calls | **Not without either a network for each session or a secret of ours** (login on `CONNECT`, client certificate, bearer token: whoever has it passes for its owner) (078) | Without either: two sandboxes told apart by policy (054) | both; **only OpenShell fits decision 7 whole** |
| A wall around the agent's process; rules by program | None: stays with our containers | Its own (seccomp, Landlock, no root) | **OpenShell** has it; agentgateway does not offer it |
| GitHub's tokens minted by the gateway, also for polling (ASM-99, ASM-112) | Not offered, ours | Read | neither |
| KVM, the guest's internet, Docker in the VM or in Sysbox (ASM-104, 107, 110, 106) | Not tried | Read | neither |

**What OpenShell has shown and agentgateway has not** is thus callers told apart with neither Docker networks nor secrets of ours, and a VPN without any setting in the programs. The wall it brings along. Of ASM-104 and ASM-106 to 112 none has been tried with it yet.

**For the layout** (inference, medium, not tried): the limits that page 15 works around are OpenShell's, no way from one sandbox to another and no Sysbox. With networks of ours neither binds. So a KVM broker in a container of its own (decision 1), Sysbox (3 and 6) and a container for each part that the agent controls (4) would no longer be ruled out by the policy point.

## Not tested

A real VPN · a real browser beyond 084's three engines · bare metal · UDP through the gateway · `https` and other names than `.localhost` inwards.

**Tried since**, by the second PoC ([page 14](14-central-gateway-poc.md)): plain `dockerd` on a virtual machine (095), and 20 sessions of three containers on 62 networks at once (090).

<a id="answers"></a>
## The user's answers, 2027-01-01 and 2027-01-02

| Asked | Answer |
|---|---|
| A run with a real Claude token (077, 086) | "Leave it open" |
| Tunnels and WebSockets that stay open after a session's rule is taken away (081) | "Accept it": the rule counts for new connections alone, and nothing of ours is written for it |
| One session's page can open another session's server in the tab (084), answered 2027-01-02 | "This concerns only the browser? If so its acceptable" |

**The condition of the last one holds**, by [084](../../../lab/084-gateway-inwards/README.md) and its log: of eleven ways from a's page to b's server, in three browsers, only opening it in the tab got through, and every way from a's container to b's was refused. What is accepted with it: a's page learns nothing of the answer, but the browser's plain `GET` does arrive at b's server, without a click, so a server that changes something on a `GET` can be made to. Should a way from container to container be found, the answer no longer covers it.

<a id="open"></a>
## Open, for the user

1. **The real Claude login** stays open by your answer. It is **ASM-129**: one command ([086](../../../lab/086-gateway-claude-login/README.md#how-to-run)) and one short prompt; without it it is not known whether the gateway can keep Claude's token.
2. **Is the levels design to be taken further with agentgateway?** Then one part of decision 7 has to give, and you would choose which:
   - **Docker networks carry the identity**, one for each session, and nothing is minted. Recommended.
   - **A secret of ours for each session**: a login on `CONNECT`, a client certificate or a bearer token. Whoever gets hold of it passes for that session.

   The second does not do away with the networks (**inference**, high): without one that leads only to the gateway a session can go round it (079), and on a shared one sessions can reach each other unless something else keeps them apart. So it adds secrets and saves little.

**Recommendation** (inference, medium): **if** the levels design is taken further and Docker networks may carry the identity (question 2), prefer agentgateway to OpenShell as its policy point: most of what the design asks of the network is shown with it and only read with OpenShell, and its restart leaves sessions alone.
*Trade-off:* networks, minting and the wall around the agent stay ours, the defaults must be held by a test, and it is a large program with [18 advisories](04-parts.md#a-router-that-enforces-a-sandboxs-permissions). First step then: ASM-129 below; ASM-130 has been shown since. If the networks are to go, OpenShell stays the candidate, with its assumptions to be tested.

## Assumptions

| ID | In short | Shown so far |
|---|---|---|
| **ASM-129** | Claude Code answers on a subscription token that agentgateway adds, at the real API | all but the real API (086) |
| **ASM-130** | No way round the gateway on a real host | **`doable`**, by [lab/095](../../../lab/095-real-host/README.md): on a virtual machine with plain `dockerd`, not bare metal, with the host's public addresses blocked too; ping and IPv6 against the host's own addresses |

The page stays `open` for ASM-129. ASM-117 is [page 04's](04-parts.md): there the gateway passes Anthropic's host on unread and adds no token for it.

**Confidence:** high on what the experiments show, as their logs were reviewed; medium on the whole together: 085 alone had five of the ways in one gateway.
