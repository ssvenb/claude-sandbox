**Feasibility:** open

# A container for each part, all access by OpenShell

Of 2027-01-01. **Adopting OpenShell is still not decided** ([options](../options.md)); this is the design to examine if it is. OpenShell at v0.1.15, read and not run. Names in brackets are rows of [sources.md](../sources.md).
More on: [KVM, a guest's network, connections into a sandbox](16-sandbox-limits.md) · [Docker for the agent](17-docker-broker.md) · [VPN](18-vpn-per-credential.md)

**The same design with agentgateway as the policy point**, tried in a PoC on 2027-01-01, and the two compared: [alternatives, page 10](../../alternatives/findings/10-agentgateway-policy-point.md). The user then decided (2027-01-02) to try agentgateway as the centre of everything, weighed on [page 11](../../alternatives/findings/11-central-gateway-design.md). Adopting it is not decided either; the assumptions below name OpenShell and stay `untested`.

## Verdict

**The design holds by the sources, with few parts of ours; nothing of it is tested.**

- **Shared containers work without secrets of ours**: OpenShell's rules by path let each sandbox reach only its own part of a broker.
- **Recommended: the agent's VM in the agent's own sandbox**, as OpenShell joins no two sandboxes. Then the KVM broker is not needed. **This goes against decision 1**, which gives that broker a container of its own, **and decision 4**, which gives all that the agent controls a sandbox of its own. Decision 7 speaks for it. Its price: every program of the agent reaches `/dev/kvm`. The user has to choose ([question 2](#questions)).
- **Docker fits the rule only inside that VM.** A Sysbox container is beyond OpenShell. So this page also recommends **against** decisions 3 and 6 as they stand ([question 1](#questions)).
- **Two larger things of ours stay as exceptions**: the forward proxy for open internet, and what a VPN needs (a name server, and a router where there is more than one). The smaller ones are [listed](#exceptions).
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
| 7 | **The rule for the new architecture, later the same day: all access is handled through OpenShell. No more self-maintained tokens and no Docker networks of ours for access control. We adapt to OpenShell; we do not adapt OpenShell to our current setup.** |

**What follows from 7, as the lead passed it on:** where OpenShell can control the access of single sandboxes only with a container for each session, the container is session level. An identity that OpenShell itself adds counts, one that we mint does not.

**The lead's reading of 6, not confirmed:** the agent gets Docker, or containers, through the broker ([17](17-docker-broker.md)).

Everything below is **proposed here**, not decided.

## The layout

```mermaid
flowchart TB
  subgraph stack["Stack on plain dockerd, trusted"]
    svc["sandbox service<br/>gateway adapter, levels"]
    poll["polling, orchestrator"]
    gw["OpenShell gateway + Docker driver<br/>policies, all credentials"]
    fwd["forward proxy<br/>open internet, exception"]
    rt["VPN router + name server<br/>exception, from the 2nd VPN on"]
  end
  subgraph m["Machine level, trusted"]
    gcp["gcp-vm broker"]
    del["delegation service"]
  end
  subgraph c["Config level, trusted"]
    v1["VPN, credential A"]
    v2["VPN, credential B"]
  end
  subgraph s["One session, untrusted: OpenShell sandboxes"]
    subgraph ag["agent sandbox"]
      a["agent"]
      vm["QEMU: the agent's VM,<br/>Docker in it"]
    end
    demo["demo"]
    ed["VS Code"]
  end
  br["user's browser"]
  net(("internet"))
  api["GitHub, model hosts"]
  pn(("private networks"))
  gvm["GCP VM"]

  svc --> gw
  gw -. "starts" .-> s
  svc -. "starts" .-> gcp & v1 & v2
  a -- "localhost" --> vm
  ag == "its path only" ==> gcp
  ag == "its path only" ==> del
  ag == "ssh, while the VM exists" ==> gvm
  ag == "credential added" ==> api
  ag == "named hosts" ==> rt
  ag & demo & ed ==> fwd
  br -- "service URL" --> gw
  gw --> demo & ed
  poll -- "asks for a token" --> gw
  rt --> v1 & v2
  v1 & v2 --> pn
  fwd --> net
  gcp --> gvm
```

A thick line goes through the sandbox's supervisor and is allowed by its policy.

<a id="callers"></a>
## Telling callers apart with OpenShell alone

**Facts:**

- A rule names host, port and program, and for HTTP also **method, path and query** ([os-rules]). `enforcement: enforce` must be set; the default only logs ([os-schema]).
- OpenShell brings each path into one form before it checks it, and sends on what it checked: `..`, `%2e%2e`, `//` and `;x` do not get round a rule ([os-path]).
- A rule on TCP knows only host, port and program.
- OpenShell can add a credential to HTTP requests. Its own **proof of identity** for a sandbox (SPIFFE) needs an identity service beside it ([os-spiffe]); not needed here.

**So: a shared service of ours speaks HTTP and has one path for each session**, `/sessions/<id>/…`. The policy of that session's sandbox allows that path alone. The id is no secret: knowing another's helps nobody. The service looks up the project's settings by the id, from what the sandbox service told it. **ASM-111.**

**What it rests on:** whoever does **not** come through OpenShell could name any path. Agent-controlled containers cannot: they have no network but by policy. What is left are trusted containers and programs on the host itself ([exceptions](#exceptions)).

| Container | Can OpenShell tell and limit its callers? | Level |
|---|---|---|
| **gcp-vm's broker** | **Yes**, by path for `up`, `down` and `status`. `ssh` no longer goes through it: the VM has an address of its own (VM-77), and the sandbox service adds a rule "this address, port 22" to that one sandbox when the VM is up, and takes it away after. Rules can change while it runs ([16](16-sandbox-limits.md#change)) | **machine** |
| **Delegation service** (the orchestrator's tools) | **Yes**, by path; for MCP even by tool ([os-rules]) | **machine** |
| **KVM broker** | Recommended: none, with QEMU in the agent's sandbox, against decisions 1 and 4 ([16](16-sandbox-limits.md#kvm)). If it stays: **yes**, by path, as gcp-vm's | —, else **machine** |
| **VPN** | **Yes, with the router**: the policy names each host and port inside ([18](18-vpn-per-credential.md)). As an explicit proxy no: OpenShell then sees only that the VPN is used, not for what | **config**, by credential |
| **Demo, VS Code** | They are the agent's side: a sandbox each | **session** |
| **Docker in a Sysbox container** | **No**: TCP only, and its own way out is beyond OpenShell | **session**, and an exception ([17](17-docker-broker.md)) |
| Forward proxy | Whether a sandbox may use it: yes. What it asks for there: no | machine, as all may have the same |

**What is lost at gcp-vm:** its broker no longer sees `ssh` connections, by which it knows that a VM is used (VM-79). It can count the logins in the VM itself, where it looks for processes already (VM-80).

<a id="levels"></a>
## The three levels

**Recommendation** (inference, medium):

| Question | Proposal |
|---|---|
| How a plugin declares it | In `plugin.json`: `"containers": {"<name>": {"level": "machine" or "config" or "session", "key": [the credential's setting], "trusted": true or false}}`. What it runs stays in `plugin.py` |
| Who starts it | The sandbox service, which compares what the open sessions need with what runs. `trusted: false` always becomes a sandbox; no plugin can ask for an untrusted container outside OpenShell. Trusted ones are plain containers, as a sandbox cannot be reached from a sandbox; the small Docker broker of [13](13-container-layout.md) starts them, which also builds images |
| Who starts the stack | `docker compose`, the fixed parts only |
| When one starts | Machine and config: with the first session that needs it. Session: with the session, or on request |
| When one ends | Machine: when no project uses the plugin. **Config: 10 minutes after the last session that used it**, so that the next need not log in again. Session: with the session |
| How users are counted | Each time anew from the open sessions, no counter |

**When a shared one restarts:**

| Restarts | What the sessions notice |
|---|---|
| gcp-vm's broker | Nothing but failed calls; `ssh` and the VM go on. It finds its VMs again by their labels (VM-84), and **must no longer delete VMs of "runs without a broker"** (VM-83): a restart would delete all |
| A VPN container | Connections into that VPN break and fail until it is back |
| Router, forward proxy | What goes through them breaks for all |
| **The gateway** | **All sandboxes stop and start anew** (ASM-72): agents go on from their notes, demo and VS Code start again, **the local VM and its Docker are gone**; their disk can stay in a volume |

<a id="exceptions"></a>
## What of ours goes, and what would be an exception

| Piece of ours | Verdict | Reason |
|---|---|---|
| **Per-run secrets** (SBX-39, SEC-115) | **Drop** | Rules by path |
| **Credential proxy for agents' sign-ins** | **Drop, if ASM-47 holds** | The gateway keeps the credential, the agent has a placeholder. Claude by a token of `claude setup-token`; Copilot has an example profile ([os-profiles-15]); DeepSeek's key needs a profile of ours. No sign-in through OpenShell's own pages: that was declined (#3331). If ASM-47 fails, our proxy is an exception (ASM-75) |
| **GitHub minter**, also for polling and the orchestrator | **Drop** | **Fact:** a trusted client with an operator's certificate gets a usable token from the gateway, refreshed when needed: `GetProviderCredentials` ([os-getcred]). The App's key then lies in the gateway alone. This **corrects [13](13-container-layout.md#github-tokens-g1-to-g5)**, which kept a small minter. **ASM-112** |
| **Docker networks of ours** (NET-01 to NET-07) | **Drop as access control** | No agent-controlled container has a network |
| **Tokens between our services** (SVC-25, SEC-116, SEC-117) | **Drop, if nobody else uses the host** | They kept runs and plugins apart, and trusted code may share ([10](10-users-answers.md#the-answers)). **What they still keep out: other programs and users of the host**, which reach a container's port. Question 4 |
| VS Code's secret (SEC-114) | **Drop** | The gateway's service URL |
| **Forward proxy for open internet** | **Exception** | OpenShell allows no "any public host" (#3856, open). Who may use the proxy is OpenShell's rule; that it refuses private addresses and the host is ours. Without it: no open internet, a list of hosts |
| **Name server for VPN names**, with one line in the supervisor's image | **Exception**, with the first VPN | A supervisor resolves names itself and knows none of the VPN's (lab/054). The line is a setting that OpenShell reads, but the driver has no field for it |
| **VPN router** | **Exception, only from the second VPN on** | OpenShell has one upstream proxy for a gateway. The router decides no access, it only finds the way |
| The login of the upstream proxy | **Exception**, small | OpenShell's own setting (`proxy_auth_file`), one for the gateway. It tells no sandboxes apart, it keeps out others on the host. Falls with the tokens above |
| **Our identity at Google** (signed by our key) | **Exception for now** | OpenShell's own way is in review (#5937). Else a service account's key in the gateway |
| `ssh` key into a GCP VM | Stays | The VM's own sign-in, on the internet. Made by the agent, below |
| Sysbox container for Docker | **Exception, or Docker in the VM** | [17](17-docker-broker.md) |
| The web UI's own sign-in | Stays | It is for people, not for containers |

<a id="secrets"></a>
## Secrets that must be files, and no root stage

**gcp-vm's key: turn it round.** The agent's `gcp` makes the key pair in its sandbox and sends the public half, as pull request #606 does for its VM. Then no secret enters a running sandbox, and [page 14](14-plugin-agent-interfaces.md#a-secret-the-agent-must-hold)'s call for that is not needed. The private half must lie in what a resumed run keeps (VM-84). **Fact:** OpenShell
can show files to a sandbox, but only non-secret ones ([os-files]). Of our plugins no other needs a secret file while the sandbox runs.

| Without root | |
|---|---|
| The core's `entrypoint.sh` | OpenShell starts the container as the user that image or policy names ([os-docker]), so **the image is built with the host user's ID**. `/workspace` gets its owner from a short container before the start, as in lab/051. `/run/credentials` goes |
| `ca-certs` | `additional_ca_bundle`, one for the gateway ([14](14-plugin-agent-interfaces.md#without-a-root-stage)) |
| `vpn` | Out of the agent's sandbox |
| `virtualization` | `/dev/kvm` comes with the sandbox; QEMU starts as the agent's user |
| **The demo** | **New:** today it has the `sudo` and the Docker daemon that other plugins bring (DEV-65). As a sandbox it has no `sudo`, and Docker only with a VM of its own |

<a id="poc"></a>
## What a PoC must show, in deciding order

| Order | ID | In short | If refuted |
|---|---|---|---|
| 1 | **ASM-104** | QEMU with KVM in the agent's sandbox, `ssh` at `localhost` | The device by a line of ours in the driver, against the rule; else no local VM, only GCP's |
| 2 | **ASM-110** | Docker in that VM, used from the agent's shell | Sysbox as an exception: ASM-106 |
| 3 | **ASM-107** | the VM's internet by the forward proxy | VM and Docker with listed hosts alone |
| 4 | **ASM-111** | one shared HTTP service, each sandbox its own path; a TCP rule added while it runs | Session level for gcp-vm's broker and the delegation service |
| 5 | **ASM-109** | VS Code and a demo by the gateway's service URL | Our relay as an exception |
| 6 | **ASM-108** | two VPNs with the same addresses | One VPN for a gateway (ASM-82) |
| 7 | **ASM-112** | the gateway's GitHub token for polling | Our minter as an exception |
| — | ASM-106 | Docker in Sysbox without a network | Only if the user keeps Sysbox, or for hosts without KVM |

**The earlier ones:**

| ID | With these decisions |
|---|---|
| ASM-79, ASM-84, ASM-99 | **Stand.** ASM-79 and ASM-84 still come before all of the above |
| **ASM-47** | **Stands, and weighs more**: only it lets the credential proxy go |
| **ASM-75** | **Falls away**, but as the exception if ASM-47 fails |
| ASM-83 | **Stands**: the forward proxy stays |
| ASM-73, `doable` | **Falls away as a way**: the API on the host's port, kept by certificates of ours, is against the rule |
| ASM-82, `doable` | Stands: one VPN needs nothing more |
| ASM-78 | Stands |
| ASM-51, ASM-52 | The gap closes by the service URL if ASM-109 holds; both matter for option B |
| ASM-66 to ASM-69, ASM-76, ASM-77 | Only for option B, as before |

<a id="where"></a>
## Where to develop and test

| Place | OpenShell | KVM in a sandbox (ASM-104, 107, 110) | Note |
|---|---|---|---|
| Our sandbox under Sysbox | no ([lab/050](../../../lab/050-open-internet-proxy/README.md#the-machine)) | no | Unit tests of the adapter against a stand-in for the gateway |
| **A VM in an agent's sandbox with `kvm`, as lab/050 to 055** | yes | **today yes, by nested KVM** (**inference**, high: this run's host has `nested` on, and the CPU flag is seen in the sandbox). **No more once #606 is merged** (its SEC-157) | Everything but KVM stays testable there |
| **A GCP VM of the gcp-vm plugin** | yes, if its image has Linux 6.2 or later with Landlock | **yes**: nested virtualization is on (VM-50) | **The place for KVM from then on.** Costs money, ends after 5 hours |
| GitHub's hosted Linux runners | likely (**inference**, medium: kernel 7.0 ([gh-image])) | likely: `/dev/kvm` works there ([gh-kvm]) | For CI later. Their Docker 28.0.4 must be updated first ([16](16-sandbox-limits.md#kvm)) |
| The user's own machine | yes | yes | For the last check |

**Recommendation:** KVM tests in a GCP VM, all others in a local one. SEC-157 need not change for that.

**And pull request #606:** in this design its broker and `vm.py` are not needed; its image, settings and the `kvm` command partly are. That is no reason to hold it back, as OpenShell is not decided.

<a id="questions"></a>
## Questions only the user can answer

1. **Docker: in the agent's VM, without Sysbox and its broker?** It is the one way that is wholly OpenShell's, but it needs KVM on the host, more memory and half a minute or more to start. It replaces your decisions 3 and 6, and needs a yes to question 2. The other way keeps Sysbox as an exception to the rule ([17](17-docker-broker.md)).
2. **May the local VM run in the agent's own sandbox, without a KVM broker?** That replaces parts of your decisions 1 and 4.
   - **For it:** your rule (decision 7). OpenShell has no way from one sandbox into another, so the agent reaches `ssh` in the VM only if both are in one.
   - **The price:** every program of the agent can use the host's KVM directly, so a fault in the kernel's KVM weighs more. Nobody enforces how QEMU is started: no ban on nested virtualization, no limit on VMs for the host, no end of an idle one.
   - **If no:** the VM gets a sandbox of its own and the broker stays. Then the agent's `ssh` needs a channel of ours that OpenShell does not control, as one more exception, and Docker cannot run in that VM without it either.
3. **Do you accept the forward proxy as an exception?** Without it agents have no open internet. With it: HTTP and HTTPS only; no UDP and no ping, also in the VM.
4. **Does anybody but you, or any program you do not trust, run on the host?** If not, the tokens between our services can go. If so, they stay as an exception, as OpenShell guards only what sandboxes do.
5. **How do you open demo and VS Code from another machine?** OpenShell's service URLs have no sign-in on the host itself. From elsewhere its browser sign-in asks for a token by hand and lasts 10 minutes ([16](16-sandbox-limits.md#into)), or your browser gets a client certificate. Else our relay behind your sign-in is one more exception.
6. **Is it acceptable that each restart or update of the gateway ends the local VMs, and that a demo loses `sudo`?**

**Confidence:** high on what OpenShell does; medium on the levels and on what can be dropped (our requirements were read, not each use in the code).
