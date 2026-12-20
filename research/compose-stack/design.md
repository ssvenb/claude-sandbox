**Feasibility:** no assumptions

# The recommended stack

The design the findings lead to. It rests on the assumptions of
[findings 02–06](index.md#pages), ASM-25..ASM-36, none of them proven yet. Code and spec at
commit e6cb91fc. Everything here is **inference** from the findings unless it cites a source.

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
    networks: [driver, webplug]            # webplug: the vs-code server's and changes.py's Docker needs
  agent:       {<<: *service, networks: [driver]}        # volumes and command as above, its own
  credentials: {<<: *service, networks: [driver, polljobs, egress]}
  plugin-data: {<<: *service, networks: [driver, polljobs]}
  credproxy:   {<<: *service, networks: [driver, egress]}
  poll:        {<<: *service, networks: [driver, polljobs]}
  delegation:  {<<: *service, networks: [driver]}        # the orchestrator driver's service
  jobs:        {<<: *service, networks: [polljobs, egress]}   # the executor for jobs without a run
  web:
    <<: *service
    networks: [front, driver, webplug]
    ports: ["127.0.0.1:8787:8787"]         # or --bind's address; the one published service port
  vscode-server: {<<: *service, networks: [webplug]}     # vs-code's api.server
  web-commands:  {<<: *service, networks: [webplug]}     # api.command (git-workspace's changes.py)
  # oauth2-proxy: [front, oauth], ports ["0.0.0.0:4180:4180"], where serve-oauth is chosen
networks:
  driver:   &isolated {internal: true, driver_opts: {com.docker.network.bridge.gateway_mode_ipv4: isolated}}
  polljobs: *isolated
  webplug:  *isolated
  oauth:    *isolated
  front:    {}                             # holds the published port, so it cannot be internal
  egress:   {driver_opts: {com.docker.network.bridge.enable_icc: "false"}}   # ASM-29
```

Per-run containers and networks are **not** in the file. The sandbox service makes them through
the broker for each run, and they outlive any re-creation of the project's services (ASM-32,
ASM-35).

## Networks

| Network | Made by | Kind | Members (◆ listens there, ○ client only) | Principal |
|---|---|---|---|---|
| `driver` | compose | isolated internal | ◆ the 7 services, ○ web, ○ delegation (as the orchestrator driver), ○ each `run-<R>` | the driver: core code only |
| `polljobs` | compose | isolated internal | ◆ plugin-data, ◆ credentials, ◆ `jobs` (executor, for poll), ○ poll | polling jobs (`plugin:<n>`, the name claimed) |
| `webplug` | compose | isolated internal | ◆ vscode-server, ◆ web-commands, ○ web, ◆ sandbox (new ops: a run's VS Code sibling, `exec` in a run's container for SEC-12) | the web server's plugin processes |
| `front` | compose | bridge, published port | ◆ web (`:8787`), oauth2-proxy | the browser (every local user, as today) |
| `oauth` | compose | isolated internal | ◆ web, ○ oauth2-proxy | the sign-in proxy |
| `egress` | compose | bridge, `enable_icc=false` | ○ credentials, credproxy, `jobs`, each `job-<R>`, each agent and sibling container | none: outbound only, no listener |
| `hooks-<R>` | broker, per run | isolated internal, `/28` | ◆ sandbox, agent, credentials, plugin-data, credproxy, delegation (their plugin/agent ops), ◆ `job-<R>`'s executor, ○ the run job, ○ `plugin-<name>-<R>` | run R's plugins and agent (name claimed) |
| `box-<R>` | broker, per run | isolated internal, `/28` | ◆ credproxy (sandbox routes), ◆ delegation (an orchestrator run), ◆ `plugin-<name>-<R>` (gcp-vm's broker), ○ the agent container, ○ web | run R's container (`container@<R>`) |
| `sib-<R>` | broker, per run | isolated internal, `/28` | ◆ credproxy (siblings routes), ○ the demo and VS Code containers, ○ web | run R's siblings |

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
  web -- driver --> svc
  runc -- driver --> svc
  svc -- polljobs --> jobs
  jobc -- "hooks-R" --> svc
  svc -- "hooks-R" --> jobc
  agentc -- "box-R" --> svc
  web -- "box-R / sib-R" --> agentc
  web -- "sib-R" --> sib
  sib -- "sib-R" --> svc
```

**Rules every listener keeps** (C4 in [findings/03](findings/03-identity.md)): one listener per
network interface, bound with `SO_BINDTODEVICE` (ASM-27). The interface→network map is read at
start and on each connect, because interface names change across restarts (N2). Each listener
serves only its network's principal's ops: the op's declared callers (SVC-27) become network
kinds. A refusal names the network's principal and the claimed name, for example "run R's hooks
(plugin gcp-vm, claimed) may not call forget_run".

**The host CLI** keeps one unix socket: the sandbox service's `sessions/daemon.sock`, 0600 in its
0700 directory, bind-mounted at the same path (SVC-12 for that socket alone, SO_PEERCRED as
today, SVC-24). That makes it a driver, as today. It is the only unix socket left on the wire
between parts of the stack (lab/020 confirmed a thin host client reaches a daemon in a container
this way).

**Address space**: the broker picks each run network's `/28` from a range in its root-owned
configuration (default `10.213.0.0/16`: 4096 `/28`s, ≈1300 runs at 3 each). Static networks come
from compose's pools, 6 of the daemon's 31 defaults ([02](findings/02-networks.md)). Host
prerequisites, checked by install-host.sh: Docker Engine ≥ 28.0 (isolated mode), `br_netfilter`
loaded (`enable_icc=false`, N4).

## Broker ops

New typed ops in `src/broker/sandbox_api.py`, each built into a Docker API body or a checked argv
there, as today (rule 28). **Checks extended, none loosened**: every existing check stays, and
`sandbox.create`'s `network: bridge|none` stays for the systemd deployment.

| Op | Takes | Checks (beyond today's caller uid by SO_PEERCRED and owner labels) |
|---|---|---|
| `network.create` | `run` (a run id), `kind` ∈ {hooks, box, sib} | name fixed by the broker: `cs-<uid>-<run>-<kind>`. Always `Internal: true` with `gateway_mode_ipv4: isolated`, the bridge driver, and a `/28` from the broker's own range. Labels owner, run and kind are the broker's. At most N networks per uid (e.g. 3 × 64). Nothing of the body comes from the caller but `run` and `kind` |
| `network.connect` | `network`, `container`, `alias?` | both the caller's (owner label). The network was made by the broker (its label), or is one of the caller's compose project's static networks listed in the root-owned file. **A matrix by labels**: `hooks-<R>` takes only the caller's services, `job-<R>` and `plugin-*-<R>`. `box-<R>` takes the run's agent container (label run=R), credproxy, delegation, `plugin-*-<R>` and web. `sib-<R>` takes R's siblings, credproxy and web. `driver` takes only `run-<R>` containers. Nothing else, so the user's broker client cannot put an agent container on the driver network. `alias` from a fixed pattern |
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
   `open_run` on each service over `driver`, handing **its container's id** instead of its pid
   (ASM-33).
3. The sandbox service creates `job-<R>` (`stack.run kind=job`) on `hooks-<R>` and `egress`. It
   runs the run job and the run's job executor, which the credentials service and credproxy ask
   for the run's mints and providers (J3, ASM-34).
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
