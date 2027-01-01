**Feasibility:** no assumptions

# A container for each part, on three levels

Of 2027-01-01. **Adopting OpenShell is still not decided** ([options](../options.md)); this is the design to examine if it is. OpenShell at v0.1.15, read and not run. Names in brackets are rows of [sources.md](../sources.md).
Facts about OpenShell that could sink it: [16](16-sandbox-limits.md). Docker for the agent: [17](17-docker-broker.md). The VPN: [18](18-vpn-per-credential.md).

## Verdict

**Nothing found in the sources sinks the design, and nothing of it is tested.** Three of its points need more than the decisions say:

- **OpenShell's policy decides who reaches a shared container, not what the caller may do there.** That part stays in our container, by a secret for each sandbox as today.
- **OpenShell cannot start a Sysbox container**, so the agent's Docker is not "a sandbox of its own". It can still be put under the agent's policy: without a network, with the agent's sandbox as its only way out.
- **Each restart of the gateway ends the local VM**, as it ends every sandbox.

<a id="the-decisions"></a>
## The decisions

**Decided by the user, 2027-01-01:**

| # | Decision |
|---|---|
| 1 | All code that needs isolation from the agent (the KVM broker, the VPN client, gcp-vm's broker and the like) moves into containers of its own. Access is configured as today, in the project's and the plugins' settings; its enforcement moves to OpenShell's policy |
| 2 | A plugin declares on which level it provides its container: **machine** (one for the host: gcp-vm's broker, say), **config** (one for each configuration: a VPN connection, say, which could be configured as a credential, with one container for each credential), **session** (one for each: VS Code, say) |
| 3 | A Sysbox broker (or similar) of ours starts what needs Sysbox; the stack itself runs on plain `dockerd`, not Sysbox |
| 4 | Everything the agent has access to or controls is put behind OpenShell as a sandbox of its own (demo, VS Code, and so on), so that no agent-controlled container has a network outside a policy |
| 5 | QEMU runs inside an OpenShell sandbox. GCP VMs count as isolated already |
| 6 | No Docker sidecar any more: "we don't need a docker sidecar, since we replace it with the sysbox broker" |

**The lead's reading of 6, not confirmed:** the agent gets Docker, or containers, through the broker. [17](17-docker-broker.md) works out what that can mean.

Everything below is **proposed here**, not decided.

## The layout

```mermaid
flowchart TB
  subgraph host["Plain dockerd on the host"]
    subgraph stack["Stack, trusted, always there"]
      svc["sandbox service<br/>gateway adapter, levels"]
      web["web server"]
      brk["container broker<br/>holds Docker's socket"]
      gw["OpenShell gateway<br/>+ Docker driver"]
      fwd["forward proxy<br/>open internet"]
      rt["VPN router<br/>+ name server"]
    end
    subgraph m["Machine level, trusted"]
      gcp["gcp-vm broker"]
      kb["KVM broker"]
    end
    subgraph c["Config level, trusted"]
      v1["VPN, credential A"]
      v2["VPN, credential B"]
    end
    subgraph s["One session, untrusted"]
      ag["agent sandbox"]
      dk["Docker: Sysbox,<br/>no network"]
      vm["VM sandbox<br/>QEMU, /dev/kvm"]
      demo["demo sandbox"]
      ed["VS Code sandbox"]
      lk[("link volume:<br/>unix sockets")]
    end
  end
  net(("internet"))
  pn(("private networks"))
  gvm["GCP VM"]

  svc --> gw
  svc --> brk
  svc --> web
  gw -. "starts" .-> ag & vm & demo & ed
  brk -. "starts" .-> dk & gcp & kb & v1 & v2
  ag --- lk
  dk --- lk
  vm --- lk
  ag == "policy" ==> fwd
  ag == "policy" ==> rt
  ag == "policy" ==> gcp
  ag == "policy" ==> kb
  vm == "policy" ==> fwd
  demo == "policy" ==> fwd
  kb -- "asks for a VM" --> svc
  web -- "ForwardTcp of the gateway" --> demo & ed
  fwd --> net
  rt --> v1 & v2
  v1 & v2 --> pn
  gcp --> gvm
```

A thick line goes through the sandbox's supervisor and its policy. GitHub and the model hosts, which the supervisor reaches itself, are not drawn; they are as on [page 13](13-container-layout.md).

<a id="levels"></a>
## The three levels

**Recommendation** (inference, medium): one list in the plugin's manifest, and one place that compares it with what runs, the sandbox service.

| Question | Proposal |
|---|---|
| How a plugin declares it | `plugin.json`: `"containers": {"<name>": {"level": "machine" or "config" or "session", "key": [settings, for config], "trusted": true or false}}`. What it runs, and as what image, stays in `plugin.py` |
| Who starts it | The sandbox service alone. `trusted: true` by the container broker; `trusted: false` by the gateway, as a sandbox with a policy. **A plugin cannot ask for an untrusted container from the broker**: that is decision 4 as a rule in one place |
| Who starts the stack | `docker compose`, as now. The fixed parts only: no container of a plugin is in the compose file |
| When one starts | Machine: with the first session whose project has the plugin on. Config: with the first session that uses the key. Session: with the session, or when asked for (VS Code, the VM) |
| When one ends | Machine: when no project has the plugin on, or with the stack. **Config: 10 minutes after the last session that used it ended**, so that the next one need not log in again. Session: with the session |
| How users are counted | From the sessions that are open, each time anew; no counter that a crash leaves wrong |

Instead of starting machine level containers by need, compose could start them all. Simpler, but each plugin then costs a container on every host, also unused. Not recommended.

**What the key of a config level one is.** A credential alone is too little. **Fact:** a NetBird service's `groups`, which decide what the peer reaches, are the project's setting, not the credential's (NB-03), and so are AnyConnect's `routes` and `domains` (AC-10, AC-11). Two projects with one credential and different groups would share
the wider access. So the key is the credential **and** the settings that decide access, or these settings move to the credential. The second is simpler and is what "configured as a credential" suggests. **A question for the user.**

**When a shared one restarts** (inference, high, but for the last row):

| Restarts | What the sessions notice |
|---|---|
| gcp-vm's broker | `ssh` connections break; the VM goes on. It must find its VMs again by their labels, as for a resumed run today (VM-84), and **must no longer delete the VMs of "runs without a broker"** (VM-83): a restart would delete all |
| A VPN container | Connections into that VPN break and fail until it is back. Nothing falls back to the open way |
| The VPN router | **Everything that OpenShell does not exempt** breaks for all, see [18](18-vpn-per-credential.md) |
| The forward proxy | Open internet of all breaks for that moment |
| The container broker | Nothing that runs |
| **The gateway** | **All sandboxes stop and start anew** (ASM-72): agents go on from their notes, demo and VS Code start again, **the local VM is gone** with all that ran in it. Its disk can be kept in a volume |

So shared containers must keep their state in the plugin data service or a volume, and hold nothing in memory that only they know.

<a id="callers"></a>
## Who is calling: shared containers and rights

Our brokers serve sandboxes with different rights: one project may have another zone, service account or limit than the next.

| Way | Carries | The agent can read it | Work | Verdict |
|---|---|---|---|---|
| **1. A secret for each sandbox, sent first**, as today (SBX-39, SEC-115) | any protocol whose client is ours: `gcp`, `kvm`, `ssh` by `ProxyCommand` | yes | none new | **Recommended** |
| **2. OpenShell's provider adds it**: one profile for our service, one provider for each sandbox with its own value | HTTP only. Bearer, Basic, another header ([os-providers-doc]) | no | a provider for each sandbox | Where the agent must not know the secret |
| **3. A port for each sandbox** on the shared container, which only its policy allows | any TCP, also clients that are not ours | nothing to read | ports to hand out; whoever else reaches the host's ports comes in too | For clients that cannot send anything |
| 4. The supervisor's address | any TCP | — | in `bridge` mode each sandbox has a supervisor with an address of its own, but a port published on the host hides it | No |

**Is it bad that the agent knows its secret (1)?** It gives the agent only what the agent may do anyway. It can hand it to an agent of another session, which then acts with the first one's rights, if its own policy lets it reach that container at all. The same is so today. **Inference**, high.

**Databases and foreign `ssh` hosts need none of this** with the router of [18](18-vpn-per-credential.md): there the policy names the host itself, so reaching it is the right.

**What this means for decision 1.** "Enforcement moves to OpenShell's policy" holds for: which sandbox reaches which container, host and port, and for HTTP which method and path. It does not hold for: which project's settings apply to a caller, limits such as the number of VMs, and anything in a protocol that is not HTTP.

<a id="secrets"></a>
## Secrets that must be files

**Facts:** OpenShell can show files to a sandbox under `/run/openshell/providers/`, but only such made of non-secret settings ([os-files]). A file can be written into a running sandbox by `exec` or an upload ([os-sandboxes]).

**gcp-vm's key: turn it round.** The agent's `gcp` command makes the key pair in its sandbox and sends the public half, as pull request #606 does for the KVM VM (its SEC-158). Then no secret enters the sandbox, and the neutral call "put a secret file at run time" of
[page 14](14-plugin-agent-interfaces.md#a-secret-the-agent-must-hold) is not needed for it. What changes: a resumed run needs the same private half again, so it must lie in what the run keeps (VM-84); and VM-73. **Inference**, high.

Of our plugins none is then left that needs a secret file while the sandbox runs. The secret of way 1 above is known before the sandbox starts.

**Without a root stage.** What page 14 left open:

| | Now |
|---|---|
| The core's `entrypoint.sh` | Its work goes to three places. The user's ID: OpenShell starts the container as the user that image or policy names ([os-docker]), so **the image is built with the host user's ID**. The owner of `/workspace`: set on the volume by a short container of the broker's before the sandbox starts, as lab/051 did. `/run/credentials`: goes |
| `ca-certs` | `additional_ca_bundle`, one for the gateway, as page 14 says |
| `vpn`, `virtualization` | Out of the agent's sandbox: [18](18-vpn-per-credential.md), [16](16-sandbox-limits.md#kvm) |
| **The demo** | **New:** today it has the `sudo` and the Docker daemon that other plugins bring (DEV-65), and `demoSetup` may use them (DEV-55). As a sandbox it has neither. Its Docker would be a second Sysbox container, as the agent's |

## What is left of the parts of page 13

| Page 13 | Now |
|---|---|
| One `jobs` container for the plugins' code | Stays: hooks are not containers of a level |
| Small Docker broker on the host | The container broker, for Sysbox and for the trusted containers of plugins (`NET_ADMIN` for the VPN). Whether on the host or in a container is not changed by these decisions |
| Docker sidecar with a network of its own, and [the gap it left](13-container-layout.md#a-gap-the-docker-sidecars-own-way-out) | Closed, if ASM-106 holds: no network |
| VPN proxy | Router and one container for each credential |
| Demo and VS Code as a sandbox each | Decided now |

<a id="poc"></a>
## What a PoC must show, in deciding order

| Order | ID | In short | If refuted |
|---|---|---|---|
| 1 | **ASM-104** | QEMU with KVM in a sandbox with the stock driver | The device by a line of ours in the driver, which we build anyway; else decision 5 falls, and the VM runs beside OpenShell like Docker |
| 2 | **ASM-105** | unix sockets in a shared volume join two sandboxes of a session | A relay of ours through the gateway's `ForwardTcp` |
| 3 | **ASM-106** | the agent's Docker without a network, under the agent's policy | An isolated network of ours with the forward proxy alone: decision 4 is then our rule, not OpenShell's |
| 4 | **ASM-107** | the guest's internet by the forward proxy alone | Decision 5 without open internet in the VM: of little use |
| 5 | **ASM-108** | two VPNs with the same addresses, by policy | One VPN for a gateway (ASM-82), or an explicit proxy |
| 6 | **ASM-109** | VS Code and a demo in a browser, through the gateway | The gateway's own service URLs |
| — | ASM-110 | Docker in the VM instead of Sysbox | Only if the user chooses it ([17](17-docker-broker.md)) |

**The earlier ones:**

| ID | With these decisions |
|---|---|
| ASM-79, ASM-47 or ASM-75, ASM-84, ASM-99 | **Stand unchanged.** ASM-79, ASM-47 and ASM-84 still come first: if they fail, nothing of this page is needed |
| ASM-83 | **Stands**, and is best run with the router of ASM-108 in place of lab/054's proxy |
| ASM-73, `doable` | **Its way falls away** if ASM-105 and 106 hold: no published API, no list of ports. Its result, that Docker's client works from a sandbox, is what they build on, and it is the way back |
| ASM-82, `doable` | Stays the base of ASM-108 |
| ASM-66, ASM-67, ASM-69, ASM-76, ASM-77 | Only for option B, as before |
| ASM-68 | Only for option B with a closed network; ASM-106 asks the like for this design |
| ASM-78 | Stands |
| ASM-51, ASM-52 | The gap and its repair stand; ASM-109 would show the repair for a sandbox too |

<a id="where"></a>
## Where to develop and test

| Place | OpenShell | ASM-104 and ASM-107 (KVM) | Note |
|---|---|---|---|
| Our sandbox under Sysbox | no ([lab/050](../../../lab/050-open-internet-proxy/README.md#the-machine)) | no | Unit tests of the adapter against a stand-in for the gateway |
| **A VM in an agent's sandbox with `kvm`, as lab/050 to 055** | yes | **today yes, by nested KVM** (**inference**, high: this run's host has `nested` on, and the CPU flag is seen in the sandbox). **No more once #606 is merged** (its SEC-157 takes the flag away) | Everything but KVM stays testable there |
| **A GCP VM of the gcp-vm plugin** | yes, if its image has Linux 6.2 or later with Landlock | **yes**: VM-50 has nested virtualization on | **The place for ASM-104 and 107 from then on.** Costs money, ends after 5 hours |
| GitHub's hosted Linux runners | likely (**inference**, medium: kernel 7.0, Docker 28.0.4 ([gh-image]), older than CDI's default) | likely: `/dev/kvm` works there ([gh-kvm]) | For CI later. Docker must be updated first, for CDI with groups |
| The user's own machine | yes | yes | For the last check |

So SEC-157 need not change: **KVM tests go to a GCP VM, all others to a local one.**

<a id="questions"></a>
## Questions only the user can answer

1. **Docker: is a daemon of the run's own, in a Sysbox container without a network, what you mean by "replaced by the Sysbox broker"?** We recommend it. If you meant that the broker starts single containers and the agent has no daemon, `docker build`, `compose` and Testcontainers would need a program of ours that imitates Docker's API ([17](17-docker-broker.md)).
2. **May test containers and the VM lose everything but HTTP and HTTPS through our proxy, and the hosts that a policy names?** That follows from decision 4. No ping, no UDP, no program that ignores proxy settings.
3. **VPN: may the settings that decide what it reaches (NetBird's groups, AnyConnect's routes) belong to the credential, so that all projects that use it share them?** Else one container for each pair of credential and settings.
4. **Is it acceptable that each restart or update of the gateway ends the local VMs?** A GCP VM goes on.
5. **May a demo lose `sudo`?**

**Confidence:** high on what OpenShell does, medium on the levels (our code was read for its requirements, not for the effort).
