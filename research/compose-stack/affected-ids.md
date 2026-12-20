**Feasibility:** no assumptions

# Affected rules and requirement IDs

Spec at commit e6cb91fc. For the [recommended design](design.md), with network-only access
control. Where the tokens stay (the fallback), the rows marked **T** do not change. The
systemd-to-container changes that A′ already listed (units, lingering, the installer, the
environment file, the update) apply here the same way. They are listed once in docker-stack's
[affected-ids.md](../docker-stack/affected-ids.md#specrequirementsmd-and-specsecuritymd) and only
summed up below. Found by reading the rules and by a sweep of `spec/REQUIREMENTS.md` and
`spec/SECURITY.md` for "socket", "token", "systemd", "pid" and "publish", then checked one by one.
**`spec/ARCHITECTURE.md` changes only on the user's explicit word (CLAUDE.md).** This page proposes.

## Layers and rules

| Rule | Today | Change |
|---|---|---|
| **7** | "A layer uses only the one below it. The one exception: layer 5 may use layer 3." | **The exception is removed.** L5 uses L4 only, because the service interface's client side (the typed wrappers) moves to L4 |
| **8** | the service interface "is the base of layer 3 …: a plugin, an agent or the driver interface reaches any service through its client wrappers on it" | split: the **server half** stays the base of L3. The **client half and its wrappers** become an L4 component beside the plugin and agent interfaces |
| **9** | the sandbox service's ops told apart by their callers (SVC-27) | callers become **network principals** (driver, run R's hooks, run R's container, run R's siblings, polling jobs, web plugin processes), the name within a principal claimed. **T**: unchanged |
| 12 | host and container sides apart; the image copies only `container/` | wording: `host/` code now runs in the stack's containers too. The agent image still copies only `container/` |
| **15** | one environment file for every host service; "systemd never reads it" | the compose file's environment, rendered by install-host.sh; the file without `PATH` (as A′) |
| **17** | holder and run job "each in a systemd scope of its own" | "each in **containers of the run's own** (`run-<R>`, `job-<R>`), outside the service's, so that re-creating a service's container ends none" |
| **28** | "The broker takes typed operations, never a `docker` command line. Its one client is layer 2" | holds. The broker table gains `network.*` and `stack.*` ([design](design.md#broker-ops)). Its one client stays layer 2: the web UI's update reaches `stack.restart` through a sandbox-service op |
| 31 | host code runs in the uv environment | the image's environment (as A′) |
| **33** | "one systemd daemon per user on the service interface … callers named by token … none runs without systemd" | "one **container** per service per user, in one compose project … callers named by the **network** they come from". **T**: "named by token" stays |
| 34 | services write their own dirs; vs-code's exception | holds; each service's container mounts only its own dir ([07](findings/07-paths.md)) |
| **35** | plugin and agent code in a service only as a job process | "**never in a service's container**: as a job of the executor in the run's job container or the `jobs` container" |
| diagrams | Layers (L5's "relaxed: uses L3 directly" arrow), Host processes, The service interface, The Docker broker | redrawn: the L4 client box, the compose project, the per-run containers, the networks |

**Two conflicts with "drivers use L5 only"** that the user must settle (D8 in [decisions.md](decisions.md)):

1. The **orchestrator driver is a service**: `drivers/orchestrator/main.py:558,630` declares
   delegation ops on the server half (L3) and listens on run sockets. Either the delegation service
   moves under `src/services/delegation/` entirely (the driver keeps only its L5 use), or drivers
   may host an L3 service.
2. **Plugin processes call Docker past the services**: `plugins/vs-code/host/vscode.py:111-116`
   and `plugins/git-workspace/host/changes.py:85-87` import `services.sandbox.host.docker` (L3,
   then L2 and the broker). Under the user's layering they need sandbox-service ops (a run's VS Code
   sibling, `exec` in a run's container).

## Requirements that change in substance

**The service interface: transport and callers** (network-only; **T** keeps the token rows):
SVC-10 (its socket in its directory → listeners on its networks), SVC-11, SVC-12 (only the
sandbox service's socket for the host CLI), SVC-13 (no service socket mounted → no listener on a
container's network but its run's), SVC-14 (`token` → a claimed `as` field; **T** unchanged),
SVC-24 (the driver: by network, or by the CLI's socket), SVC-25 (**T**), SVC-26 (run socket → run
R's box network), SVC-27 (callers → principals), SVC-28, SVC-29, SVC-30, SVC-32 and SVC-45
(**deleted**; **T** unchanged), SVC-31 (the run by network), SVC-33 (reworded: the boundaries are
the networks and the CLI's socket), SVC-39 (run sockets → listeners on run R's box network),
SVC-47, SVC-48 (the client half in L4).

**Runs, jobs and processes**: SVC-34 and SVC-37 (a run's **process** → its **container**, ASM-33),
SVC-35, SVC-38 (scopes → containers), SVC-41, SVC-42, SVC-43, SVC-44 (the job runner behind an
executor in the job containers; SVC-42's "every process it started" then needs the executor's sweep
of its container when idle, or a container per long job, lab/034), SBX-04 and SBX-05 (`on_exit` in `job-<R>`), SBX-06 (`pass_socket`
→ a plugin container listening on run R's box network), SBX-08, POLL-10 (workers in the `jobs`
executor), POLL-23, POLL-24 (the polling service's socket → its driver listener), SEC-30 and SEC-81
(hold, worded for containers), LOG-21 (names the container).

**Plugins whose sockets become listeners**: CPX-01, UPX-02, UPX-03, UPX-11 (the credential proxy's
route sockets → listeners on run R's box and sibling networks; the container side's `forward.py`
forwards TCP instead of a socket), SEC-15 (read-only sockets → separate box and sibling networks),
SEC-16 (a demo-only route's socket directory → a listener on no network the agent is on), DEV-69,
ORC-02, ORC-56, ORC-59, ORC-61, ORC-62, ORC-64, ORC-66, ORC-77, ORC-87, ORC-99, ORC-159, ORC-216
(the delegation socket at `/run/delegation` → a delegation listener on run R's box network),
SEC-82, VM-76, VM-101, VM-117, VM-122, SEC-73 (the gcp-vm broker's socket → its own container on
the box network).

**Plugin and agent code the drivers run** (into the `jobs` executor, C5): PLG-32 (the web
server runs a plugin's commands, servers and status commands), WEB-72 (the web UI server runs
`claude auth login`), AGT-78 (after-sign-in hooks), AGS-05 and the `forget_run` hooks it names.

**The web UI**: WEB-116 (VS Code's 0700 socket → the `webplug` network), WEB-15 and WEB-16
(oauth2-proxy in a container of its own), WEB-242 (host names handed in, not `hostname -I`),
DEV-59 and WEB-23 (demos relayed over the run's sibling network, no published port), WEB-64,
WEB-236 and WEB-280 (the update through `stack.restart`), SEC-12 (`exec` through a sandbox-service
op).

**Installer and units** (as A′'s list): SVC-02..SVC-08, SVC-52, INST-141, INST-142, the INST-68..75
units, lingering (SVC-04 deleted), the environment file (INST-88..94), LOG-17 and LOG-20 (the
journal).

**Rough count** (inference): about 70 IDs change in substance, about 45 with tokens kept (**T**),
plus A′'s ≈95 in wording. The behaviour the user sees stays, apart from WEB-23/DEV-59 and the
terminal runs' demo URL.

## Requirements that stay, and hold more strongly

SEC-17 (no docker group), SEC-09 (no long-lived keys in the container), TOK-18 and CRED-01
(`/run/credentials` stays a read-only files mount), DEV-73 (the host's `localhost` is not reachable
from agent containers), WEB-36 (a server restart cuts no session), SVC-01 (no service calls
another: no service is a client of another's driver network, one per service, so none can act
as another's driver. Services still share the per-run networks as servers and could call each other
there as that run's plugins, so SVC-01 stays a code rule there: [design](design.md#networks)).

## New requirements needed

Networks per client principal, isolated and internal, IPv6 off (C1, C3), and one driver network
per service. No plugin or agent code in a driver's container (C5). Root's firewall rule keeping
host processes off the egress network (C6), with a catch-all line beside TCP's (lab/038). Listeners
by **ingress device alone**, never by the peer address, with strict `rp_filter` and a peer-subnet
check (C4, lab/028). The broker's read-back of each network it makes (lab/030). The job executors'
sweep (lab/034). The web server's listener bound to `front` (lab/036). No
plugin code in a service's container (C5). Agent containers off the default bridge, with ICC off
(C6). The broker's `network.*` and `stack.*` ops and their matrix. Host prerequisites (Engine
≥ 28.0, `br_netfilter` and never `DOCKER_IGNORE_BR_NETFILTER_ERROR`, the broker's address range). Run containers and the job executor. The
update by `stack.restart`. Each goes into REQUIREMENTS.md or SECURITY.md only as a new requirement,
on the user's request (CLAUDE.md).
