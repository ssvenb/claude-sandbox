**Feasibility:** no assumptions

# The recommended stack

The design the findings lead to. It rests on the assumptions of
[findings 02–06](index.md#pages), ASM-25..ASM-38. The PoC engineer's verdicts (2026-12-20,
[results.md](results.md)): ten shown or settled, ASM-28 and ASM-34 refuted as stated (folded in below:
C4 by ingress device alone, the executor's sweep), and ASM-25, -29, -37 and -38 still to run on a real
host. Code and spec at commit e6cb91fc. Everything here is **inference** from the findings unless it cites a source.

## Compose layout

One project per user, `claude-sandbox-<NAME>`, from a root-owned file that install-host.sh renders
([05](findings/05-who-runs-compose.md)). A sketch, with the fixed parts per service written once:

```yaml
# /etc/claude-sandbox/NAME/compose.yml (root:root 0644), rendered by install-host.sh
x-service: &service
  image: claude-sandbox-host:NAME          # built by the user through image.build (ASM-15)
  user: "UID:GID"
  userns_mode: host                        # where the daemon has userns-remap (ASM-14)
  init: true
  cap_drop: [ALL]
  security_opt: [no-new-privileges]
  read_only: true
  sysctls: {net.ipv4.conf.all.rp_filter: 1, net.ipv4.conf.default.rp_filter: 1}   # C4 defence in depth (lab/028)
  restart: unless-stopped
  labels: {claude-sandbox.owner: "UID", claude-sandbox.kind: service}
  environment: {HOME: /home/NAME}
services:
  sandbox:
    <<: *service
    command: [python3, /home/NAME/claude-sandbox/src/services/sandbox/host/daemon.py]
    volumes:                               # same paths only (findings/07-paths.md)
      - /home/NAME/.local/state/claude-sandbox/sessions:/home/NAME/.local/state/claude-sandbox/sessions
      - /home/NAME/claude-sandbox:/home/NAME/claude-sandbox
      - /run/claude-sandbox:/run/claude-sandbox          # the broker's socket (layer 2's client)
    networks: [drv-sandbox, webplug]       # webplug: the vs-code server's and changes.py's Docker needs
  agent:       {<<: *service, networks: [drv-agent, runless]}      # volumes and command as above, its own
  credentials: {<<: *service, networks: [drv-credentials, runless, egress]}
  plugin-data: {<<: *service, networks: [drv-plugin-data, runless]}
  credproxy:   {<<: *service, networks: [drv-credproxy, egress]}
  poll:        {<<: *service, networks: [drv-poll, runless]}
  delegation:                              # the orchestrator driver: a service, and a driver of the others
    <<: *service
    networks: [drv-delegation, drv-sandbox, drv-agent, drv-credentials, drv-plugin-data, drv-credproxy, drv-poll, runless]
  jobs:        {<<: *service, networks: [runless, egress]}   # the executor for plugin and agent code without a run
  web:
    <<: *service
    networks: [front, webplug, runless, drv-sandbox, drv-agent, drv-credentials, drv-plugin-data, drv-credproxy, drv-poll, drv-delegation]
    ports: ["127.0.0.1:8787:8787"]         # or --bind's address; the one published service port
  vscode-server: {<<: *service, networks: [webplug]}     # vs-code's api.server
  web-commands:  {<<: *service, networks: [webplug]}     # api.command (git-workspace's changes.py)
  # oauth2-proxy: [front, oauth], ports ["0.0.0.0:4180:4180"], where serve-oauth is chosen
networks:
  drv-sandbox: &isolated                   # one driver network per service (C3); IPv6 off (C1, ASM-37)
    internal: true
    enable_ipv6: false
    driver_opts: {com.docker.network.bridge.gateway_mode_ipv4: isolated,
                  com.docker.network.bridge.gateway_mode_ipv6: isolated}
  drv-agent: *isolated                     # … and drv-credentials, drv-plugin-data, drv-credproxy,
  drv-delegation: *isolated                #     drv-poll the same
  runless:  *isolated
  webplug:  *isolated
  oauth:    *isolated
  front:    {enable_ipv6: false}           # holds the published port, so it cannot be internal
  egress:                                  # outbound only; host processes kept off by root's rule (ASM-38)
    enable_ipv6: false
    driver_opts: {com.docker.network.bridge.enable_icc: "false"}   # ASM-29
```

Per-run containers and networks are **not** in the file. The sandbox service makes them through
the broker for each run, and they outlive any re-creation of the project's services (ASM-32,
ASM-35).

## Networks

| Network | Made by | Kind | Members (◆ listens there, ○ client only) | Its client principal |
|---|---|---|---|---|
| `drv-<service>`, one per service | compose | isolated internal | ◆ that service alone, ○ web, ○ delegation (as the orchestrator driver), ○ each `run-<R>` | the driver: core code only. **No service is a client of another's** driver network, so no service can act as another's driver (SVC-01 is a boundary here) |
| `runless` | compose | isolated internal | ◆ plugin-data, credentials and agent (their ops for code without a run), ◆ `jobs` (the executor), ○ poll, web and delegation (asking the executor) | plugin and agent code without a run: polling jobs (`plugin:<n>`) and the agent and plugin commands the drivers run today ([01](findings/01-inventory.md#plugin-and-agent-code-the-drivers-run-today)), the name claimed |
| `webplug` | compose | isolated internal | ◆ vscode-server, ◆ web-commands, ○ web, ◆ sandbox (new ops: a run's VS Code sibling, `exec` in a run's container for SEC-12) | the web server's plugin processes |
| `front` | compose | bridge, published port | ◆ web (`:8787`), oauth2-proxy | the browser (every local user, as today) |
| `oauth` | compose | isolated internal | ◆ web, ○ oauth2-proxy | the sign-in proxy |
| `egress` | compose | bridge, `enable_icc=false` | credentials, credproxy, `jobs`, each `job-<R>` (no listener of theirs bound here, C4); each agent and sibling container (**their listeners are the agent's code**) | none: outbound only. The host has an address here, so **root's firewall rule keeps host processes from opening connections into it** (C6, ASM-38) |
| `hooks-<R>` | broker, per run | isolated internal, `/28` | ◆ sandbox, agent, credentials, plugin-data, credproxy, delegation (their plugin/agent ops), ◆ `job-<R>`'s executor, ○ the run job, ○ `plugin-<name>-<R>` | run R's plugins and agent (name claimed) |
| `box-<R>` | broker, per run | isolated internal, `/28` | ◆ credproxy (sandbox routes), ◆ delegation (an orchestrator run), ◆ `plugin-<name>-<R>` (gcp-vm's broker), ○ the agent container, ○ web | run R's container (`container@<R>`) |
| `sib-<R>` | broker, per run | isolated internal, `/28` | ◆ credproxy (siblings routes), ○ the demo and VS Code containers, ○ web | run R's siblings |

**Servers on a shared network**: on `hooks-<R>`, `box-<R>`, `sib-<R>` and `runless` several services
listen side by side, so each could connect to another's listener there and be served as that
network's *client principal*. The services are core code with no plugin code in them (C5), so this
is trusted code acting as a lesser principal (run R's plugins, say). It is not a way in for anything
untrusted. It is a residual: a service compromised through its own listener (credproxy parses the
agent's HTTP) could call the other services as run R's plugins, but never as their driver, because
the driver networks are one per service.

```mermaid
flowchart LR
  subgraph static["compose project claude-sandbox-NAME"]
    svc["7 services"]
    web["web"]
    jobs["jobs executor"]
  end
  subgraph run["per run R (broker-made)"]
    runc["run-R: holder + run process"]
    jobc["job-R: run job + executor"]
    agentc["agent container"]
    sib["demo / VS Code"]
  end
  web -- "drv-*" --> svc
  runc -- "drv-*" --> svc
  svc -- runless --> jobs
  web -- runless --> jobs
  jobc -- "hooks-R" --> svc
  svc -- "hooks-R" --> jobc
  agentc -- "box-R" --> svc
  web -- "box-R / sib-R" --> agentc
  web -- "sib-R" --> sib
  sib -- "sib-R" --> svc
```

**Rules every listener keeps** (C4 in [findings/03](findings/03-identity.md)): one listener per
network interface, bound with `SO_BINDTODEVICE` (ASM-27, `doable`). The interface→network map is read
at start (by each interface's address or MAC) and on each connect, because interface names follow
connection order and change across restarts (N2, lab/027). **The caller's network is the ingress
device alone, never the local or the peer address**: on isolated networks a `NET_ADMIN` client can
complete a connection with a spoofed peer address in another network's subnet (lab/028, ASM-28
refuted), though it still arrives on its own network's listener. Defence in depth: strict `rp_filter`
in every service (the `sysctls:` above, no capability; the kernel takes the maximum of `all` and the
interface's value, so networks joined later are strict too), and each listener refuses and logs a peer
outside its network's subnet. The web server's listener is bound to the `front` interface, never
`0.0.0.0` (lab/036). Each listener
serves only its network's principal's ops: the op's declared callers (SVC-27) become network
kinds. A refusal names the network's principal and the claimed name, for example "run R's hooks
(plugin gcp-vm, claimed) may not call forget_run".

**The host CLI** keeps one unix socket: the sandbox service's `sessions/daemon.sock`, 0600 in its
0700 directory, bind-mounted at the same path (SVC-12 for that socket alone, SO_PEERCRED as
today, SVC-24). That makes it a driver, as today. It is the only unix socket left on the wire
between parts of the stack (lab/020 confirmed a thin host client reaches a daemon in a container
this way).

**Address space**: the broker picks each run network's `/28` from a range in its root-owned
configuration (default `10.213.0.0/16`: 4096 `/28`s, ≈1300 runs at 3 each). The 12 static networks
get explicit subnets from the same kind of range in the rendered compose file (`ipam`), so none
takes one of the daemon's 31 default pools ([02](findings/02-networks.md)). **IPv6 is off on every
network** (`enable_ipv6: false`, and the isolated mode for IPv6 too), so that a daemon's
`default-network-opts` cannot give a bridge an IPv6 gateway address the host reaches (C1, ASM-37).
Host prerequisites, checked by install-host.sh: Docker Engine ≥ 28.0 (isolated mode; Engine 27
refuses the option outright, so an older engine fails closed, lab/030), `br_netfilter` loaded
(`enable_icc=false`, N4, lab/029; without it Docker refuses the network, and nothing of the stack
ever sets `DOCKER_IGNORE_BR_NETFILTER_ERROR`, under which Docker records the option and leaves ICC on),
and **root's firewall rule for `egress`**: an nftables table of the broker's own that rejects new
connections from the host's own processes (the `output` hook) to the egress subnet, TCP with a reset
and every other protocol with a catch-all line (a TCP-only rule left UDP open, lab/038). Containers keep
their outbound traffic and its answers (ASM-38). Where `nftables.service` or firewalld reload the
ruleset, the table is installed by a unit ordered after them. Where `br_netfilter` is unwanted, the
same root-owned file can carry a `bridge` table and an inet `forward` rule that keep egress members
apart instead of `enable_icc=false` (lab/029, stand-ins only).

## Broker ops

New typed ops in `src/broker/sandbox_api.py`, each built into a Docker API body or a checked argv
there, as today (rule 28). **Checks extended, none loosened**: every existing check stays, and
`sandbox.create`'s `network: bridge|none` stays for the systemd deployment.

| Op | Takes | Checks (beyond today's caller uid by SO_PEERCRED and owner labels) |
|---|---|---|
| `network.create` | `run` (a run id), `kind` ∈ {hooks, box, sib} | name fixed by the broker: `cs-<uid>-<run>-<kind>`. Always `Internal: true`, `EnableIPv6: false`, `gateway_mode_ipv4` and `gateway_mode_ipv6` both `isolated`, the bridge driver, and a `/28` from the broker's own range. Labels owner, run and kind are the broker's. At most N networks per uid (e.g. 3 × 64). Nothing of the body comes from the caller but `run` and `kind`. **Read back before answering** (lab/030, lab/037): `Internal: true`, `EnableIPv6: false`, both modes `isolated` in `Options`, and no IPv4 address on `br-<id[:12]>` (the broker is root on the host); never the recorded `IPAM` gateway, which 28.0.4 leaves empty for an open network too. `/v1.41` suffices on Engine ≥ 28 |
| `network.connect` | `network`, `container`, `alias?` | both the caller's (owner label). The network was made by the broker (its label), or is one of the caller's compose project's static networks listed in the root-owned file. **A matrix by labels**: `hooks-<R>` takes only the caller's services, `job-<R>` and `plugin-*-<R>`. `box-<R>` takes the run's agent container (label run=R), credproxy, delegation, `plugin-*-<R>` and web. `sib-<R>` takes R's siblings, credproxy and web. the `drv-*` networks take only `run-<R>` containers. Nothing else, so the user's broker client cannot put an agent container on a driver network. `alias` from a fixed pattern |
| `network.disconnect`, `network.remove`, `network.list` | `network` (`container`) | the caller's own. `remove` disconnects the services first |
| `stack.run` | `kind` ∈ {run, job, plugin}, `run`, `name`, `command`, `env`, `mounts`, `networks` | image **fixed** to `claude-sandbox-host:<NAME of the caller>`. `User` forced to the caller's uid:gid, `CapDrop: ALL`, `no-new-privileges`, `Init`, read-only root, no ports, no features, no runtime. Mounts through `Sources.open` as today, plus the broker socket for `kind=run` only. `networks` through the matrix above. `Hostname` set to the host's for `kind=plugin` (gcp-vm's `host_id`, [06](findings/06-web.md)). Labels owner, run and kind are the broker's |
| `sandbox.create` (extended) | `networks: [name…]` beside `network` | only the caller's `box-<R>` or `sib-<R>` for that run (by the `run` label the caller sets on the container) and the stack's `egress`. The agent container is no longer on the shared default `bridge` (N3) |
| `stack.restart` | `service` | `service` from the root-owned compose file's own list. The broker runs `docker compose -p claude-sandbox-<NAME> -f /etc/claude-sandbox/<NAME>/compose.yml up -d --force-recreate <service>` |
| `stack.status` | — | the project's containers, as `sandbox.list` shapes them |

**Inference** (medium-high): these keep the broker's promise. The caller names kinds, runs and its
own containers, never an image other than its own host image, a capability, a host path outside
`Sources.open`, or a network that is not internal and isolated. The matrix in `network.connect` is
the new security-relevant code. It deserves the broker's own unit tests, as `Sources.open` has.

## Per-run containers and the spawner

From [04-processes](findings/04-processes.md):

1. The driver (web, delegation, the CLI through the sandbox service) asks the sandbox service to
   start a run, as today.
2. The sandbox service creates `hooks-<R>`, `box-<R>` and `sib-<R>` (`network.create`), connects
   the services to them, and creates `run-<R>` (`stack.run kind=run`): `holder.py DIR -- argv` with
   the session's folder at its same path. The holder runs the run's process, which calls
   `open_run` on each service over its `drv-<service>` network, handing **its container's id** instead of its pid
   (ASM-33).
3. The sandbox service creates `job-<R>` (`stack.run kind=job`) on `hooks-<R>` and on `egress` for outbound traffic only (no listener bound there). It
   runs the run job and the run's job executor, which the credentials service and credproxy ask
   for the run's mints and providers (J3, ASM-34). The executor sweeps its container of stray
   processes whenever no job runs, since a double-forked escapee outlives `jobs.kill()` in a
   container (lab/034); the static `jobs` executor does the same, and a long job may get a container
   of its own.
4. A hook that starts a process of its own (gcp-vm) asks the sandbox service for
   `plugin-<name>-<R>` (a new op, `run.start_process`, rule 3). That replaces `Popen` with
   `pass_socket` and `token_fd`.
5. The run's process builds the image and creates the agent container through layer 2 with
   `networks: [box-<R>, egress]`. credproxy and delegation listen there in place of run sockets.
6. When the run ends, the sandbox service has `job-<R>` run the `on_exit` hooks (SBX-04, SBX-05),
   then removes `job-<R>`, `run-<R>`, `plugin-*-<R>` and the three networks.

On restart, a service connects itself to `hooks-<R>` (and `box-<R>`, `sib-<R>`) for each run it
takes back (ASM-32). The broker's `stack.restart` never touches run containers.

## Layers in this design

The user's layering ([affected-ids.md](affected-ids.md#layers-and-rules)): L5 (driver interface)
uses L4 only. L4 holds the plugin interface, the agent interface and **the service interface's
client side** (the typed wrappers of SVC-47, SVC-48). L3 keeps the services and the server half.
The job executor is the server half's job runner (`jobs.py`) behind a listener of its own. It
belongs to L3 and runs in the job containers.
