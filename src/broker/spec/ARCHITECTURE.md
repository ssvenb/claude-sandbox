# Architecture of `src/broker`

How `src/broker` is built. How the components stand together, and the rules, are in [the root's](../../../spec/ARCHITECTURE.md).

## Layers

### The stack

<a id="whose-a-container-is"></a>
**Whose a container is** (SBX-51, SEC-119, SEC-121). Docker Compose knows the stack's containers by their labels alone, and a container has its image's labels too, those of each base image included. No request can name
such a label (the broker takes none but `claude-sandbox.…`), but a recipe or a base image can bring it. What a container labelled `com.docker.compose.project=claude-sandbox` makes Compose do (measured with Compose 5.8.1 on Engine 29.10.2):

| Such a container also has | `up --remove-orphans` | `up --force-recreate <service>` |
|---|---|---|
| no `com.docker.compose.config-hash` | Compose leaves it alone | the same |
| a hash, and a service the file does not have | stops and removes it as an orphan | nothing |
| a hash, and a service whose own container is as the file has it | removes it as one too many | as below |
| a hash, and a service whose own container is to be made anew: after each update | **removes the service's own container**, puts a new one in the stranger's place, **does not start it, and ends with status 0**: the service is down until the next `up` | the same |

None ran in a service's place, but it takes no intent to keep a service down. A container with a service's *name* makes `up` fail. So neither the label nor the name is enough: a container is a service's own only where all of this holds, which is what Compose gives each it makes.

| | A service's own container has |
|---|---|
| `com.docker.compose.project` | the stack's project, `claude-sandbox` |
| `com.docker.compose.service`, `com.docker.compose.container-number` | a service, and a number from 1 up, without a zero in front |
| its name | `claude-sandbox-<that service>-<that number>`: the number its label gives, not another |
| `com.docker.compose.config-hash` | a value; without one Compose passes the container over, and then fails at its name |
| `com.docker.compose.oneoff` | `False`: `docker compose run` makes the others |

Of two that pass for one service's, the one with the lowest number counts, since each service has one container. The sandbox makes none, which is closed twice, each without trusting the one before, and root's program takes none for a service's:

| Where | What |
|---|---|
| the sandbox service (SBX-51, SBX-53, SBX-54) | the label `com.docker.compose.project` with the stack's project as its value is one of those [the sandbox keeps for itself](../../services/sandbox/spec/ARCHITECTURE.md#what-a-plugin-may-ask). With another value it is no matter: images built by Docker Compose have it, and a plugin may build on one |
| the broker (SEC-119) | for `sandbox.create` it goes by the labels the container would have: the image's, inherited ones included, and over them the request's. It refuses `claude-sandbox.service`, a `claude-sandbox.kind` of `service` (an agent's image has that label too, `project` or `group`, which is no matter), and Compose's label with the stack's project. It refuses the name `claude-sandbox-<service>-<n>`, whatever the number, and the one Compose gives a new container for as long as the old one is there, `<the first 12 characters of the old one's ID>_claude-sandbox-<service>-<n>`: whoever took that would have the update fail. Of these two the sandbox service refuses the first itself (SBX-46). The broker makes the container of the image it looked at, by its ID, whatever the name leads to by then |
| root's `stack.py` (SEC-121) | `status`, a restart of one container and install-host.sh's "none but the services'" (INST-15, INST-151) go by the table above, and by the first of a service's. It removes no stranger: one that somebody with root's rights has made is left to them, with what the first table says it does to an update |

**Docker's own restart** (INST-15, INST-49, INST-149..INST-151). `configure-build-cache.sh` resets the start count of Docker's unit before it restarts it, since Sysbox's package has just restarted it too and systemd
refuses a unit started too often. Where Docker does not come up all the same, install-host.sh says that Docker is down, not that the build cache is not set, and goes on; the next run starts a Docker that systemd
says has failed. Where somebody stopped it, install-host.sh says so and stops, having installed packages at most (INST-146): without Docker it cannot tell the routes of the sandbox's own networks from others'. The services' containers always run, so they alone hold back neither
the build cache nor Sysbox: `stack.py make-way` looks that no other container runs, and where one does, a run's for instance, it ends with status 1 and has touched nothing.

| For | The stack's containers |
|---|---|
| the build cache | stay: Docker is only restarted, and starts them again itself (STK-46) |
| Sysbox | are removed first. Its package (0.6.7 and 0.7.1 alike) counts `docker ps -a`, and where it has to set Docker's networks, as on its first install, it ends with status 1 beside any container, running or not. The stack's command brings them back before install-host.sh ends, whatever came of the package and whatever stops the script after it |

Nothing is lost with them: what a service keeps is in the stack's volume, which goes with no container, and its diagnostics in the journal. No note is kept of it: each run of install-host.sh ends with the stack's command (INST-165), so the next one brings back what one that was cut short had removed, and so does the command by itself. **A boot does not**: Docker starts only the containers there are.

One thing nobody makes good: an `up` that is killed while it makes containers anew can leave some as `<id>_claude-sandbox-<name>-<n>`. The next `up` takes them for the stack's and ends with status 0, while `stack.py`, by the table above, does not. They are removed by hand, as the README says (STK-47, INST-166).

<a id="what-the-sandbox-service-can-reach"></a>
**What the sandbox service can reach** (SEC-111). It is the one container that can have others started. No plugin or agent code runs in it, and it takes what comes from a run's containers as hostile (SEC-08). Were it
taken over all the same, it would have:

| | |
|---|---|
| through the broker | containers of the user's from the sandbox's images, with the features a plugin may ask for, a way out to the internet, and mounts from the sandbox's own directories alone (SEC-118); every run's containers, networks and images, which it could end or run commands in |
| through its mounts | the sessions, the runs' records, the mirrors, home copies, projects' data and plugins' volumes, and the secrets of the runs; nothing of the user's home |
| through the service key, which each service has | every identity at every service: as the driver, the agents' login refresh, the credential proxy and what the other services keep; and so, as the stack's executor and as an agent's code, everything that the user has entered: the settings, the authentications with their files and the tokens signed for them (SEC-147), the agents' logins. It could change the settings, which it keeps itself, and so what later runs do |
| not | root on the host, `privileged`, a namespace, a device beyond the features, Docker's socket or a mount of the host's own (SEC-105, SEC-118); another user's containers and networks (SEC-106); the stack's definition and options, or a command in another container of it (SEC-108, SEC-119, SEC-123); the signing key (SEC-140); anything of the user's home, which no container has (USR-01) |

So it is worth the user's authentications and logins, and neither the user's account on the host nor the host. A key for each service would narrow it further; the user decided against it for stage 5.

## The runtime port

### The Docker broker

The Docker backend, layer 1 (`src/broker`). Its operations are its own, in Docker's terms.
It runs as root from `/usr/local/lib/claude-sandbox`; `sandbox.create`, `network.create` and `network.connect` become bodies for Docker's API, every other
operation a checked argv. It speaks `/v1.41` still, which makes isolated networks on Engine 28 (lab/030).

| Op | Takes | Checked beyond the fields' types and the caller's uid |
|---|---|---|
| `sandbox.create` | name, image, env, mounts, features, networks (`[{name, aliases}]`), user, workdir, entrypoint, command, labels, … | the image's tag or id, the mounts' sources, as before. It looks at the image itself, and goes by [the labels the container would have](#whose-a-container-is), its image's included, wherever this row names a label (SEC-119). **New**: each network is the caller's (SEC-106); one of the sandbox's own containers (a label `claude-sandbox.kind` of `run`, `executor` or `plugin`) must have the runs' image, for which the request says `claude-sandbox-runs` and the broker takes the one that the stack's `jobs` container runs (STK-07), the caller's uid, `drop_capabilities` and no feature, and gets from the broker by itself, no field of the request asking for it, a read-only root with a `/tmp`, `ip_forward=0`, `rp_filter=1`, [a log of its own size](#the-containers-log) and, to read alone, two files that root keeps for the stack: an `/etc/passwd` in which the caller's uid is `sandbox`, and the host's certificate authorities, unless the host has none (SEC-107, SEC-110, STK-11, STK-16, STK-40); one with the feature `kvm`, which none of these has, gets `ip_forward=0` and `rp_filter=1` likewise and nothing else of that list (SEC-149): it runs a virtual machine beside the sandbox and is on two networks, and could not set them itself, having no capability; `kind: service` and `claude-sandbox.service` it takes from nobody (SEC-119). **Gone**: `network` with Docker's shared `bridge`, and `ports` |
| `sandbox.start/stop/remove/exec/inspect/logs/list` | your own containers only | as before; of the stack's containers `inspect`, `list` and `watch` alone, and the two `network` operations (SEC-119): the sandbox service has no command to run in another service |
| `sandbox.attach` | id, `start` | `start` as the port's, `{out, err}`; your own. Docker's log and its live attach stream, both read through Docker's API, whose frames say which output a piece is of, [joined for each output by its count](#an-attachment-on-docker). Of the client's frames `in`, `resize` and `signal` |
| `sandbox.watch` | labels | your own alone: Docker's events, each answered from an `inspect` |
| `network.create` | name, labels, `outbound` | everything else is the broker's: the owner's label, Docker's name `cs-<uid>-<name>`, a `/28` from its range (INST-144), `EnableIPv6: false`; isolated: `Internal`, both gateway modes `isolated`. Read back before it answers: these options, and no address of the host's on an isolated bridge. Never by the recorded gateway, which some engines leave empty for an open network too (lab/030). At most 1024 networks for a user (SEC-105) |
| `network.connect`, `network.disconnect`, `network.remove`, `network.list` | `{network, id, aliases}`, `{network, id}`, `{network}`, `{labels}` | both the caller's by their owner's label, which the compose file gives the services' containers too (SEC-106). `remove` has every container leave first, those that do not run too, which Docker does not name as members and which could never start again without the network |
| `stack.up`, `stack.restart`, `stack.status`, `stack.token`, `stack.export`, `stack.import`, on [the stack's own socket](../../../spec/ARCHITECTURE.md#the-stacks-options) alone (SEC-123) | `up`: [the options](../../../spec/ARCHITECTURE.md#the-stacks-options), or nothing for those it has; `restart`: `{container}`, a name of the file's; `import`: what an export holds (CFG-31); the other three nothing | root's compose file alone, the name one of its containers (SEC-108); each option (SEC-122); it writes root's compose file and has Docker Compose bring it up, a release's with `--pull missing`, a clone's by the file's own `never` (STK-05); where that fails, `up` is `failed` with Docker's message. `up` and `restart` answer nothing. `status` answers `{template, docker, options, containers: {<name>: {running, ready, since, image}}}`: the version of the file's template (an integer), Docker's version, the options without a secret, and of each container whether it runs and is ready, when it started and its image's ID. `token` answers the driver's token, to a process of NAME's uid alone (SEC-125). `export` answers what the programs that the file names print in the sandbox and the credentials service's containers, `import` hands its argument to the one it names in the sweep's and answers what that put there, each as data that the broker reads nothing of (SEC-108, SEC-136) |
| `image.build` | tag, build_args, labels, target; the build context as a tar | as before |
| `image.list`, `image.remove`, `host.info` | — | `image.remove` removes an image that the sandbox's run built (INST-136), and one without a name that this broker built for the same user (SBX-53); never one a container uses. `host.info` answers `{runtimes, version, tun, kvm}`: `tun` `true` or `false`, `kvm` the ID of the device's group or `false` |

**Where a mount may come from** (SEC-118). The caller is a container that names a source by the path it sees itself. The broker takes only what lies in one of these directories, never the directory itself, and opens it in [the stack's volume](../../../spec/ARCHITECTURE.md#the-stacks-volume), component by component, a link on the way refused. No path of the host is a source any more:

| Directory, as the caller names it (`~` is its home, `/home/sandbox`) | In the volume | For |
|---|---|---|
| `~/.agent-workspaces`, `~/.local/share/claude-sandbox` | `workspaces/`, `data/` | mirrors; projects' data and plugins' volumes |
| `~/.local/state/claude-sandbox/sessions`, `…/credentials/runs` | `state/…` | the sandbox service's secrets; the runs' credentials |
| `~/.local/state/claude-sandbox/agent/homes` | `state/homes/` | home copies |

The tests give a broker of their own more with `--allow-root`, as before.

**The networks' range** (INST-144). install-host.sh writes `--network-range CIDR` into the command of the broker's unit. Without a broker the
adapter makes the networks with the user's own `docker` by the same rules, from the range `CLAUDE_SANDBOX_NETWORK_RANGE` gives in the same form, by
default `10.213.0.0/16` too. For INST-145 install-host.sh compares the range with the host's routes, leaving out those with a prefix
of /0 or /1, and those of networks with the owner's label. In the default route every range lies, and in one of the two halves
`0.0.0.0/1` and `128.0.0.0/1` too, by which a VPN takes all traffic without replacing the default route.
For INST-146 it reads Docker's version with
`docker version --format '{{.Server.Version}}'`.

<a id="an-attachment-on-docker"></a>
**An attachment on Docker** (RTM-16). Neither of Docker's two sources is enough. Its log has every byte from the first one on, but
gets a piece only at its newline, at 16 KiB or at the program's end. Its live attach stream has a piece at once, but only from the
moment it was opened, and does not say where in the output that is. The two outputs lie in another order in the log than
they were printed in (printed: out `a`, err `E\n`, out `b\n`; in the log: err `E\n`, out `ab\n`; measured on Engine 29.10.2). Within
one output both have the same bytes in the same order, so byte *n* of an output is the same byte in both, and they are joined by
each output's count, never by a count of both.

So the process that starts a container (the broker; without one, the process the adapter runs in) opens the live stream before it
starts it, reads it until the container ends, whoever is attached, and keeps at least what the log does not have yet. An
attachment takes what is older from the log and the rest from there. How much more is kept is that process's own matter.

| Output without a newline | Comes |
|---|---|
| printed while someone is attached | within 5 s, from the live stream |
| printed before anyone attached, or between two attachments | to the next attachment, without waiting for its newline: it was kept |
| after a restart of the process that started the container (or to an attachment through another process, without a broker) | with its newline, at 16 KiB or at the program's end, from the log: what was kept is gone, and a live stream opened now begins at a place nobody knows. The first newline printed after it was opened gives that place, in each output on its own; from there on the live stream counts again, and the 5 s hold |
| the container has ended | at once, from the log alone, which then has every byte of both outputs; so for an attachment from any count |

A restart of the broker ends the attachments over it. Their clients attach again with their counts, which may include bytes
the log does not have yet: the log's bytes up to the count are left out, in that output alone.

<a id="the-containers-log"></a>
**A container's log.** Each container that `sandbox.create` makes has Docker's `local` log driver, whatever the host's default, with `compress=false` and `mode=blocking`; without a broker too. One of the sandbox's own of a run (kinds `run`, `executor` and `plugin`:
[what they write](../../interfaces/driver/spec/ARCHITECTURE.md#what-a-runs-containers-are-handed)), to which nobody attaches, has `max-size=10m`, `max-file=2`, so that at least the last 10 MiB are there (STK-11); every other has `max-size=8000000t`, `max-file=1`. `json-file` cannot meet RTM-16: it keeps text, so it spoils bytes
that are none and a character that lies across two of its 16 KiB pieces. `local` keeps every byte. (Both measured on Engine 29.10.2.)

- **Size**, of those others. The options are needed: by default `local` keeps five files of 20 MB and drops the oldest, which would lose a byte an attachment
  asks for (of 150 MB printed, 87 MB were left). It takes no "unlimited", so the size is one no disk has. The log grows with what the
  container prints and goes with the container, as `json-file` without a limit did; a limit in the host's `daemon.json` does not hold for it.
- **By hand.** `docker logs [--follow] <name>` works as before. The file under Docker's directory
  (`local-logs/container.log`) is binary: `cat`, `jq` or a log collector that reads `*-json.log` finds nothing of these containers.

The broker never sets `DOCKER_IGNORE_BR_NETFILTER_ERROR` and runs no firewall command. It answers whoever may open its socket: the user, and with the user's uid the
sandbox service's container, the only one that has it mounted (SEC-111).
