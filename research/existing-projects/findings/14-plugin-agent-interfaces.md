**Feasibility:** no assumptions

# Plugins and agents, if OpenShell is adopted

Of 2026-12-30. **The whole page is the lead's proposal: not decided by the user, not tested.** The user asked for it to be recorded. Adopting OpenShell is not decided either ([options](../options.md)). The containers are on [page 13](13-container-layout.md). Names in
brackets are rows of [sources.md](../sources.md).

**Since 2027-01-01:** the levels of plugins' containers, `gcp-vm`'s key and the missing root stage are taken further on [page 15](15-levels.md).

**The idea.** Plugins and agents know nothing of OpenShell. They say what a session needs through the `run` helpers. One gateway adapter in the sandbox service is the only code that knows OpenShell, and turns that into sandbox, policy, provider and exec.
Replacing OpenShell later means rewriting the adapter, not the plugins.

```mermaid
flowchart LR
  subgraph legend["Legend"]
    direction TB
    l1["OpenShell"]:::os
    l2["OpenShell with our parts"]:::mix
    l3["Ours, as today"]:::own
    l4["Ours, new"]:::new
  end

  subgraph ext["1. Plugin or agent: does not know OpenShell"]
    direction TB
    man["Manifest<br/>settings, authentications"]:::own
    hook["Host hooks: plugin.py, agent.py<br/>on_start, on_exit"]:::own
    src["Project view<br/>source, action, events"]:::own
    img["Container scripts<br/>install.sh, agent-init.sh"]:::own
    chat["Agent only<br/>launch.sh, chat.mjs"]:::own
  end

  subgraph calls["2. Calls: what the session needs"]
    direction TB
    c1["pass_env, pass_files, pass_volume"]:::own
    c2["allow_host<br/>host, methods, paths, credential"]:::new
    c3["use_vpn<br/>hosts and ports"]:::new
    c4["use_docker"]:::new
    c5["credential_proxy_serve<br/>agent sign-ins"]:::own
  end

  adp["3. Gateway adapter<br/>in the sandbox service,<br/>the only code that knows OpenShell"]:::new

  subgraph osl["4. OpenShell"]
    direction TB
    sand["Sandbox<br/>image, environment, volumes"]:::mix
    pol["Policy<br/>host, port, method, path"]:::os
    prov["Provider<br/>real credential, placeholder for the agent"]:::os
    exe["exec API<br/>input and output"]:::os
  end

  subgraph help["Our containers beside it"]
    direction TB
    dk["Docker sidecar"]:::new
    vpn["VPN proxy"]:::new
    cp["Credential proxy"]:::own
  end

  ui["Web UI"]:::own

  man --> hook
  hook --> c1 & c2 & c3 & c4 & c5
  c1 --> adp
  c2 --> adp
  c3 --> adp
  c4 --> adp
  c5 --> adp
  c4 -- "starts" --> dk
  c5 -- "routes" --> cp

  adp --> sand
  adp --> pol
  adp --> prov
  adp --> exe
  img -- "built into the image" --> sand
  exe -. "runs, lossless output untested" .-> chat

  pol -. "allows" .-> dk
  pol -. "allows" .-> vpn
  pol -. "allows" .-> cp

  src -- "without OpenShell" --> ui

  classDef os fill:#2e7d32,stroke:#1b5e20,color:#ffffff
  classDef mix fill:#f9a825,stroke:#c17900,color:#000000
  classDef own fill:#1565c0,stroke:#0d47a1,color:#ffffff
  classDef new fill:#6a1b9a,stroke:#4a148c,color:#ffffff
```

The diagram is as it was handed over: the parser that CI pins takes it unchanged.

## What becomes of today's interface

Left the proposal, right what the check against our code at `f091ae43` and OpenShell v0.1.15 gave. Where no source is named, the right side is **inference** (medium).

| Today | Proposal | Check |
|---|---|---|
| Manifest, `source`, `action`, `events`, operations | unchanged | Holds |
| Host hooks | the same code, in the shared jobs container ([11](11-shared-trusted.md)) | Holds, but for the calls below |
| `pass_env`, `pass_files`, `pass_volume` | by the adapter into the sandbox | **The list is too short:** `pass_value` is the one used most; `pass_build_arg`, `pass_data_dir`, `workspace_mirror` and `plugin_volume` are missing too. Volumes need OpenShell's approving label ([os-runtimes]). It has no mount for single files, so `pass_files` becomes an upload or a volume |
| `credential_proxy_serve` | sign-ins stay; routes with a key can become policy and provider | Holds. Users are the three agents and `upstream-proxy`. The project's code then calls the real host, no longer a port of `127.0.0.1` |
| `credential`, timed | the token goes to the gateway, the agent has a placeholder | Two users: `github` and `token-auth`. [Below](#timed-credentials) |
| `put_credential`, `remove_credential` | not named | **Has to stay, in some form.** `vpn`'s use goes into the VPN proxy. **`gcp-vm`'s does not:** its broker hands the agent an SSH key ([below](#a-secret-the-agent-must-hold)) |
| `pass_feature` | gone | Holds: only `virtualization` (`sysbox`, `kvm`) and `vpn` (`tun`) use it |
| `root-init.sh` | gone | Six plugins have one, as said. [Below](#without-a-root-stage) |
| `install.sh` | stays | Holds: it runs as root while the image is built |
| `agent-init.sh`, `launch.sh`, `chat.mjs` | stay; started by OpenShell's exec | They stay, but three read `/run/credentials` and have to change: `github`'s, `token-auth`'s and `gcp-vm`'s. The agent could also be the sandbox's **main process**, which keeps the proxy variables that an exec has to set anew ([lab/050](../../../lab/050-open-internet-proxy/README.md)). Input and output are open either way: **ASM-84**, the biggest open point here |

<a id="timed-credentials"></a>
### Timed credentials

**The proposal has Google wrong, in our favour.** **Fact** ([os-google]): OpenShell emulates Google's metadata server and gives the client libraries placeholders, so they need no real token. It would take the place of `token-auth`'s own stand-in (TOK-31).

- `gcloud` reads a token from a file (TOK-30). The placeholder in that file should do, as `gcloud` only sends it on. **Inference**, low.
- **What does need the real token** is a program that computes with it, reads its content or sends it by another way than HTTP. Among our plugins that is `gcp-vm`'s SSH key, next; a project's code may have more.
- Our own identity at Google stays ours: our service mints and hands the token to the gateway.

<a id="a-secret-the-agent-must-hold"></a>
### A secret the agent must hold: gcp-vm's SSH key

**Fact:** the broker makes a new key for each VM, puts it into `/run/credentials` as the VM is created and removes it with the VM (VM-73). `ssh vm` signs with it, so **a placeholder does not do**. And it comes and goes while the
sandbox runs. This matters more now that a VM is to take KVM's place.

Ways, all **inference**, none tried: the adapter writes the file into the running sandbox and removes it, by exec or an upload ([os-sandboxes]); or the broker does the login itself and the agent never has a key, which changes `ssh vm`. The first is
closer to today. The key is good for one VM and 5 hours at most (VM-82). So the interface needs a neutral call "put and remove a secret file at run time".

<a id="without-a-root-stage"></a>
### Without a root stage

| Plugin | Proposal | Check |
|---|---|---|
| `vpn`, `virtualization` | move out of the sandbox | Holds |
| `permissions` | loses `sudo` | Holds. `homeInstalls` stays |
| `project-setup` | in the image build | Holds: its stage sets variables and an owner |
| `ca-certs` | in the image build | **Not enough, and a trap.** OpenShell points `SSL_CERT_FILE` and five more variables at a bundle of its own ([os-tls]); a script in the sandbox that exports them again, as this plugin's does today, would replace it, and then GitHub fails behind OpenShell's inspection. The certificates belong into `additional_ca_bundle` ([os-config]), one for the whole gateway |
| `agent-status` | another way for its terminal's owner | **Probably nothing to do:** OpenShell opens the terminal as the user the agent runs as ([os-tls]) |
| **The core's own `entrypoint.sh`** | not named | It runs as root too: it sets the user's ID, owns `/workspace` and then drops to `node`. It has to go or be split |

## New calls

`allow_host(host, methods, paths, credential)`, `use_vpn(hosts and ports)`, `use_docker()`: the names are examples. What they lack:

- **A port and the programs.** An OpenShell rule needs both; without programs it allows nothing ([os-schema]). The adapter can default to 443 and all programs (`/**`, lab/050).
- **`allow_host` must also take the host out of the forward proxy** (`NO_PROXY`). Else the agent's request goes there with the placeholder, and fails.
- **`use_docker`:** test containers answer at `host.openshell.internal`, not `localhost` ([lab/051](../../../lab/051-docker-beside-sandbox/README.md)). The project's code notices that, or a forwarder hides it.

## What else is wrong or missing

- **"The only code that knows OpenShell" holds for host code, not in the sandbox.** There the terminal's, certificates' and proxies' variables, placeholders and the Docker host's name show through. Small, but a later change of the product would touch them.
- **The adapter's place.** By the rules it belongs **behind the runtime port** (rule 36), as [options](../options.md) has it. The port has no words for policy and provider yet; they must be neutral ones, or OpenShell leaks into the services.
- **In the diagram:** `use_docker` starts nothing itself; the sandbox service has the Docker broker do it (page 13). Timed credentials, with their way to the provider, are not drawn.
- **Tools in the sandbox that talk to our services** (`orchestrator`'s, `gcp-vm`'s) need a rule each: `delegation_serve` and the brokers are not named.
- **Not worked out**, as the proposal says: calls that start containers. `register_container` (`dev-server`; VS Code's from its page server), `start_process` (`gcp-vm`) and `runtime`.
