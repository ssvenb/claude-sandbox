# Architecture of `src/broker`

What it must do: [REQUIREMENTS.md](REQUIREMENTS.md), [SECURITY.md](SECURITY.md). How the components stand together: [the root's](../../../spec/ARCHITECTURE.md#layers).

## The Docker broker

Layer 1's Docker backend: runs as root from `/usr/local/lib/claude-sandbox`, in Docker's terms, over Docker's API `/v1.41`.

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart LR
  svc["sandbox service,<br/>the one container with it (SEC-111)"] -- "/run/claude-sandbox/broker.sock" --> broker["broker.py<br/>typed operations, checked"]
  inst["install.sh, run.sh"] -- "/run/claude-sandbox-host/stack.sock<br/>(SEC-123)" --> stack["stack.py<br/>the stack's operations"]
  broker --> docker[("Docker")]
  stack -- "writes" --> file["/etc/claude-sandbox/compose.yml"]
  file --> compose["docker compose"]
  compose --> docker
```

| Op | Takes | Checked beyond the fields' types and the caller's uid |
|---|---|---|
| `sandbox.create` | name, image, env, mounts, features, networks (`[{name, aliases}]`), user, workdir, entrypoint, command, labels, … | the image by its ID, the [labels and names](#whose-a-container-is) (SEC-119), the [mounts' sources](#where-a-mount-may-come-from), each network the caller's (SEC-106); adds [what is the broker's own](#what-the-broker-adds) |
| `sandbox.start/stop/remove/exec/inspect/logs/list` | a container | your own; of the stack's `inspect`, `list` and `watch` alone (SEC-119) |
| `sandbox.attach` | id, `start` (`{out, err}`); frames `in`, `resize`, `signal` | your own; the output [joined by its count](#an-attachment-on-docker) |
| `sandbox.watch` | labels | your own alone: Docker's events, each answered from an `inspect` |
| `network.create` | name, labels, `outbound` | at most 1024 for a user (SEC-105); the rest is the broker's: owner's label, name `cs-<uid>-<name>`, a `/28` of its range, no IPv6; isolated: `Internal`, both gateway modes `isolated`; read back before it answers |
| `network.connect`, `network.disconnect`, `network.remove`, `network.list` | `{network, id, aliases}`, `{network, id}`, `{network}`, `{labels}` | both the caller's, by the owner's label (SEC-106); `remove` first has every container leave |
| `image.build` | tag, build_args, labels, target; the build context as a tar | as before |
| `image.list`, `image.remove`, `host.info` | — | `image.remove` removes an image that the sandbox's run built (INST-136), and one without a name that this broker built for the same user (SBX-53); never one a container uses. `host.info` answers `{runtimes, version, tun, kvm}`: `tun` `true` or `false`, `kvm` the ID of the device's group or `false` |

On the stack's own socket alone:

| Op | Takes → answers |
|---|---|
| `stack.up` | the stack's options (SEC-122), or nothing for those it has → nothing; `failed` with Docker's message |
| `stack.restart` | `{container}`, a name of the file's → nothing |
| `stack.status` | nothing → `{template, docker, options, containers: {<name>: {running, ready, since, image}}}`, the options without a secret |
| `stack.token` | nothing → the driver's token, to NAME's uid alone (SEC-125) |
| `stack.export` | nothing → what the file's export programs print, unread (SEC-108, SEC-136) |
| `stack.import` | what an export holds (CFG-31) → what its program put there |

<a id="what-the-broker-adds"></a>
### What the broker adds to a container

No field of a request asks for it:

| `claude-sandbox.kind` or feature | Gets | Must have |
|---|---|---|
| `run`, `executor`, `plugin` | read-only root with a `/tmp`, `ip_forward=0`, `rp_filter=1`, root's `/etc/passwd` and certificate authorities read-only (SEC-107, SEC-110, STK-16, STK-40) | the image that `jobs` runs (STK-07), the caller's uid, `drop_capabilities`, no feature |
| feature `kvm` | `ip_forward=0`, `rp_filter=1` (SEC-149) | |
| each | Docker's log driver `local`, [by its kind](#the-containers-log) | |

<a id="where-a-mount-may-come-from"></a>
### Where a mount may come from

SEC-118: below one of these, never the directory itself, opened in the stack's volume part by part, no link followed.

| Directory, as the caller names it (`~` is its home, `/home/sandbox`) | In the volume | For |
|---|---|---|
| `~/.agent-workspaces`, `~/.local/share/claude-sandbox` | `workspaces/`, `data/` | mirrors; projects' data and plugins' volumes |
| `~/.local/state/claude-sandbox/sessions`, `…/credentials/runs` | `state/…` | the sandbox service's secrets; the runs' credentials |
| `~/.local/state/claude-sandbox/agent/homes` | `state/homes/` | home copies |

### The networks' range

| INST-144 to INST-146 | |
|---|---|
| Given by | `--network-range CIDR` in the command of the broker's unit; without a broker `CLAUDE_SANDBOX_NETWORK_RANGE` |
| Default | `10.213.0.0/16` |
| Compared with | the host's routes, without those of prefix /0 or /1 and the sandbox's own networks' |

<a id="whose-a-container-is"></a>
## Whose a container is

SBX-51, SEC-119, SEC-121. A container is a service's own where all of this holds; of two, the lowest number counts:

| | A service's own container has |
|---|---|
| `com.docker.compose.project` | the stack's project, `claude-sandbox` |
| `com.docker.compose.service`, `com.docker.compose.container-number` | a service, and a number from 1 up, without a zero in front |
| its name | `claude-sandbox-<that service>-<that number>`: the number its label gives, not another |
| `com.docker.compose.config-hash` | a value; without one Compose passes the container over, and then fails at its name |
| `com.docker.compose.oneoff` | `False`: `docker compose run` makes the others |

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart TB
  req["a plugin asks for a container"] --> s{"sandbox service:<br/>a name or label of the sandbox's?<br/>(SBX-46, SBX-51, SBX-53, SBX-54)"}
  s -- "yes" --> no1["refused"]
  s -- "no" --> b{"broker: the labels it would have,<br/>its image's included, and its name<br/>(SEC-119)"}
  b -- "a service's" --> no2["refused"]
  b -- "not one" --> made["made, of the image looked at, by its ID"]
  other["made by root past both"] --> st["stack.py: not in the table, no service's (SEC-121);<br/>left where it is"]
```

| The broker refuses | |
|---|---|
| labels | `claude-sandbox.service`; `claude-sandbox.kind` of `service`; `com.docker.compose.project` of `claude-sandbox` |
| names | `claude-sandbox-<service>-<n>`; `<12 characters of an ID>_claude-sandbox-<service>-<n>` |

## Docker's own restart

INST-15, INST-49, INST-149 to INST-151; install-host.sh, where no container but the stack's runs (`stack.py make-way`):

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart TB
  q{"what is to be done?"}
  q -- "the build cache" --> r["Docker restarted,<br/>its unit's start count reset first"]
  r --> back["Docker starts the stack's<br/>containers itself (STK-46)"]
  q -- "Sysbox" --> rm["the stack's containers removed"]
  rm --> pkg["its package installed"]
  pkg --> up["the stack's command<br/>brings them back (INST-165)"]
```

<a id="what-the-sandbox-service-can-reach"></a>
## What the sandbox service can reach

SEC-111. Were it taken over, it would have:

| | |
|---|---|
| through the broker | containers of the user's from the sandbox's images, with the features a plugin may ask for, a way out to the internet, and mounts from the sandbox's own directories alone (SEC-118); every run's containers, networks and images, which it could end or run commands in |
| through its mounts | the sessions, the runs' records, the mirrors, home copies, projects' data and plugins' volumes, and the secrets of the runs; nothing of the user's home |
| through the service key, which each service has | every identity at every service: as the driver, the agents' login refresh, the credential proxy and what the other services keep; and so, as the stack's executor and as an agent's code, everything that the user has entered: the settings, the authentications with their files and the tokens signed for them (SEC-147), the agents' logins. It could change the settings, which it keeps itself, and so what later runs do |
| not | root on the host, `privileged`, a namespace, a device beyond the features, Docker's socket or a mount of the host's own (SEC-105, SEC-118); another user's containers and networks (SEC-106); the stack's definition and options, or a command in another container of it (SEC-108, SEC-119, SEC-123); the signing key (SEC-140); anything of the user's home, which no container has (USR-01) |

<a id="an-attachment-on-docker"></a>
## An attachment on Docker

RTM-16. Byte *n* of an output is the same in Docker's log and its live stream, so each output is joined by its own count:

```mermaid
sequenceDiagram
  participant C as client
  participant B as broker
  participant L as Docker's log
  participant S as Docker's live stream
  B->>S: opened before the container starts, read to its end
  C->>B: sandbox.attach, start {out, err}
  B->>L: what is older
  L-->>C: each output from its count
  S-->>C: what the log does not have yet, then live
  Note over B,C: a broker that restarts ends the attachment, the client attaches again with its counts
```

| Output without a newline | Comes |
|---|---|
| printed while someone is attached | within 5 s, from the live stream |
| printed before anyone attached, or between two attachments | to the next attachment, without waiting for its newline: it was kept |
| after a restart of the process that started the container (or to an attachment through another process, without a broker) | with its newline, at 16 KiB or at the program's end, from the log: what was kept is gone, and a live stream opened now begins at a place nobody knows. The first newline printed after it was opened gives that place, in each output on its own; from there on the live stream counts again, and the 5 s hold |
| the container has ended | at once, from the log alone, which then has every byte of both outputs; so for an attachment from any count |

<a id="the-containers-log"></a>
## A container's log

`local`, `compress=false`, `mode=blocking`, whatever the host's default:

| Kind | Size | So |
|---|---|---|
| `run`, `executor`, `plugin` | `max-size=10m`, `max-file=2` | the last 10 MiB at least (STK-11) |
| every other | `max-size=8000000t`, `max-file=1` | every byte, until the container goes (RTM-16) |
