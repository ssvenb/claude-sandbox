**Feasibility:** open

# The container layout, if OpenShell is adopted

Of 2026-12-30. Worked out by the user with the lead. **Not a decision to adopt OpenShell:** that is still open ([options](../options.md)). Names in brackets are rows of [sources.md](../sources.md).

**Since 2027-01-01** the user has decided more about it ([15](15-levels.md#the-decisions)): no Docker sidecar, and no tokens or Docker networks of ours for access control, so no secrets for each run. **Only proposed there, not decided:** the credential proxy goes too, **if ASM-47 holds** (`inconclusive` so far); else it stays as an exception.

- **Decided by the user:** the web server, each driver and each service have a container of their own. The CLI is the exception; it stays a program on the host.
- **Proposed by the lead, not decided, not tested:** everything else below, that is
  - the colours: what is OpenShell's, what is built on it and kept up by us, what is ours;
  - one `jobs` container for the plugin code of all runs, and one gcp-vm broker for all ([11](11-shared-trusted.md));
  - the small Docker broker, still on the host, for the stack, the sidecars and image builds, as OpenShell cannot start a Sysbox container ([06](06-broker.md#what-cannot-go));
  - the demo and VS Code as a sandbox each;
  - the sandbox service as the gateway's only client.

```mermaid
flowchart TB
  subgraph legend["Legend"]
    direction LR
    l1["Entirely OpenShell"]:::os
    l2["OpenShell as foundation,<br/>parts maintained by us"]:::mix
    l3["Entirely ours"]:::own
  end

  subgraph stack["Shared stack: one per installation"]
    direction TB
    si["sign-in<br/>oauth2-proxy, optional"]:::own
    web["web-server<br/>frontend"]:::own
    subgraph drivers["Drivers: one container each"]
      direction LR
      dweb["web backend"]:::own
      dorc["orchestrator"]:::own
      dswp["sweep<br/>hourly cleanup"]:::own
    end
    subgraph services["Services: one container each"]
      direction LR
      sbx["sandbox<br/>+ gateway adapter"]:::own
      agt["agent"]:::own
      cred["credentials"]:::own
      del["delegation"]:::own
      pdata["plugin-data"]:::own
      poll["polling"]:::own
    end
    jobs["jobs<br/>plugin code"]:::own
    brk["small Docker broker<br/>program on the host, no container<br/>stack, sidecars, image builds"]:::own
    gw["OpenShell gateway<br/>sandboxes, policies,<br/>holds the GitHub App key, mints tokens"]:::os
    drv["Docker driver<br/>upstream source, built by us"]:::mix
    cp["credential proxy<br/>agent sign-ins"]:::own
    vm["gcp-vm broker"]:::own
    fwd["forward proxy<br/>open internet"]:::own
    vpn["VPN proxy"]:::own
  end

  subgraph s1["Session 1: coder, with Docker and VPN"]
    direction TB
    a1["agent sandbox<br/>our image, OpenShell isolation"]:::mix
    p1["supervisor<br/>+ our DNS setting, our policy"]:::mix
    d1["Docker sidecar<br/>Sysbox, dockerd, test containers"]:::own
    w1[("workspace 1")]:::own
  end

  subgraph s2["Session 2: reviewer, with a demo"]
    direction TB
    a2["agent sandbox<br/>our image, OpenShell isolation"]:::mix
    p2["supervisor<br/>+ our DNS setting, our policy"]:::mix
    e2["demo sandbox<br/>our image, OpenShell isolation"]:::mix
    q2["demo's supervisor<br/>+ our DNS setting, our policy"]:::mix
    w2[("workspace 2")]:::own
  end

  gh(["GitHub"]):::ext
  cli["CLI: run.sh<br/>program on the host, no container"]:::own

  si --> web --> dweb
  drivers --> services
  cli --> sbx
  sbx --> jobs
  sbx -- "G1: repo IDs, permissions<br/>for this session's role" --> gw --> drv
  sbx --> brk
  drv -. "starts" .-> s1
  drv -. "starts" .-> s2
  brk -. "starts" .-> d1

  a1 == "G4: git, gh with placeholder" ==> p1
  a2 == "G4: git, gh with placeholder" ==> p2
  e2 ==> q2
  a1 --- w1
  d1 --- w1
  a2 --- w2
  e2 --- w2

  p1 --> d1
  p1 --> cp
  p1 --> fwd
  p1 -- "allowed by policy" --> vpn
  p1 -- "allowed by policy" --> vm
  p2 --> cp
  p2 --> fwd
  q2 --> fwd

  gw -- "G2: signed app JWT,<br/>gets a token for 1 hour" --> gh
  gw -. "G3: token, write" .-> p1
  gw -. "G3: token, read,<br/>write on pull requests" .-> p2
  p1 == "G5: real token added" ==> gh
  p2 == "G5: real token added" ==> gh

  classDef ext fill:#eeeeee,stroke:#616161,color:#000000
  classDef os fill:#2e7d32,stroke:#1b5e20,color:#ffffff
  classDef mix fill:#f9a825,stroke:#c17900,color:#000000
  classDef own fill:#1565c0,stroke:#0d47a1,color:#ffffff
```

The diagram is as it was handed over: the parser that CI pins takes it unchanged.

## Where the diagram differs from what was found

| In the diagram | Found |
|---|---|
| Supervisors reach GitHub directly (G5); only session 1 has a line to the VPN proxy | **Fact** ([lab/054](../../../lab/054-vpn-by-policy/README.md)): the VPN proxy is set for the whole gateway. **All** that a supervisor sends out goes through it, GitHub and the demo's traffic too, but for the hosts in `no_proxy` (here our proxies and services). The policy decides who reaches the VPN's hosts, not who uses the proxy. So that proxy is in the way of every session, and **a single point of failure for all of them**. Naming the public hosts (GitHub, the model hosts) in `no_proxy` should avoid it: untested (**inference**, medium) |
| G1 has repository IDs and permissions | The provider also needs the App's **client ID, installation ID and private key**, or the name of a secret that the gateway keeps ([os-app]) |
| `sweep` among the drivers | It uses the driver interface but is no driver of `drivers/`; it has a container of its own already (STK-30) |
| VS Code, and how a browser reaches the demo | Not drawn |

What the layout means for plugins and agents: [14](14-plugin-agent-interfaces.md).

## GitHub tokens (G1 to G5)

**Facts** from OpenShell's documentation and source at v0.1.15 ([os-app]). **Not tested**: the PoC handed in a finished token ([lab/050](../../../lab/050-open-internet-proxy/README.md)).

| Step | What happens |
|---|---|
| G1 | A provider for the session: installation ID, repository IDs, the role's permissions, and the key or its secret's name |
| G2 | The gateway signs the App's JWT and gets a token, good for an hour at most |
| G3 | The token goes to the session's supervisor |
| G4 | The sandbox has a placeholder. Git needs a credential helper that answers `x-access-token` and the placeholder |
| G5 | The supervisor checks the request against the policy and puts the token in |

- **Refresh:** five minutes before the end in the example profile, a setting and no fixed value. A routine refresh keeps the placeholder.
- **A change of permissions or repositories** withdraws the token at once, and running programs need a restart. So a session's role is fixed at its start.
- **The key once, not for each provider:** as a workspace secret, bound to the installation's address. Off by default (`enable_workspace_secrets`).
- **The example profile allows no push.** Token and policy both have to allow a write, so we need profiles of our own.

**Limits:**

- **1 to 500 repositories, each named.** The token for all repositories (TOK-33) needs a second provider with a list that we keep up. It is **not read-only** in every run: it may write issues where the run's own token may write anything. The second provider has to follow that.
- **Installation and repository IDs** we must look up ourselves; today's minter goes by the repository's name (TOK-10).
- **Corrected on 2027-01-01:** the next point is not so. The gateway hands a trusted client the minted token ([15](15-levels.md#exceptions), ASM-112).
- **Polling and the orchestrator** need tokens outside any sandbox. So a small minter of ours stays, and **the App's key lies in two places**. **Inference**, high.

**ASM-99** tests it. It needs a test App's key.

## A gap: the Docker sidecar's own way out

**A way to close it** was found on 2027-01-01: proposed are Docker in the agent's VM ([17](17-docker-broker.md)), or a Sysbox container [without a network](17-docker-broker.md#no-network).

OpenShell's policies hold for the sandbox, **not for the sidecar**, which has a network of its own. Without a restriction of ours a test container reaches what the agent's policy forbids, and the agent controls the test containers. What limits the damage
(**inference**, high): the sidecar has no token, and our VPN proxy refuses it without the login. What does not: the local network, the host's published ports and any host that a policy was to keep from the agent. A rule of ours on
the sidecar's network is needed wherever a policy is meant to forbid something, not only to hold credentials.
