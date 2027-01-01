**Feasibility:** open

# Options and recommendation

Of 2026-12-29; last revised 2026-12-30 after [the PoC of OpenShell](findings/12-poc-openshell.md#results), with the user's design of 2027-01-01 added. The versions before are in this file's history.

## Where A stands: possible, not yet proven, and no clear saving

**Recommendation: do not decide for A yet, but keep going towards it.** Build first what both options need. Settle the four gaps below. Then, if they close, bring OpenShell in as **a second backend behind our runtime port, for the
agents' containers of one project group**, with today's way beside it, and switch over only if that proves less work.
How that would look: [the containers](findings/13-container-layout.md), and [plugins and agents](findings/14-plugin-agent-interfaces.md).

**Why not now:** the PoC refuted nothing, but its first condition is not fully shown, the two proxies were never run together, and no driver is published. **Why not B outright:** the user aims at less to maintain in the long run, and the two take
different work off us ([below](#what-each-takes-off-us)). Which counts for more is the user's to say.

### Settled

| | |
|---|---|
| Docker beside the sandbox, restarts, VPN by policy, the gateway without Docker's socket | **They work** with stock code, from the PoC. The VPN with a stand-in |
| Open internet by a proxy of ours, GitHub's token by OpenShell | **The mechanism works.** Two operations not shown |
| Claude's subscription | **Works up to the real login**, in both ways |
| A changed driver, a patch to OpenShell | **Not needed**. A build of the driver and one line in the supervisor's image are |

### Still to be shown, smallest step first

| | Experiment | Needs | If it fails |
|---|---|---|---|
| 1 | Run [050](../../lab/050-open-internet-proxy/README.md) again: `gh api user` and a private clone (ASM-79) | a GitHub token **of a user** that can read one private repository | GitHub stays with our credential proxy; A loses much of its worth |
| 2 | Run [053b](../../lab/053b-claude-by-placeholder/README.md) again with `REAL=1` (ASM-47); 053a (ASM-75) only if that fails | a token of `claude setup-token` | our credential proxy stays for the sign-ins |
| 3 | 050 and 054 in one gateway (**ASM-83**) | nothing of the user's | no VPN beside open internet: A is out for projects with a VPN |
| 4 | A session's output and input without loss (**ASM-84**) | nothing of the user's | A is out: chats would lose text |

1 and 2 are runs of what is there. 3 puts two finished stands together. 4 is new and small. **3 and 4 can start at once.**

### The user's design of 2027-01-01

It does not change the recommendation or the order above: gaps 1, 2 and 4 come first, whatever the layout. It changes **how A would look** ([15](findings/15-levels.md)) and adds [seven things to show](findings/15-levels.md#poc). Against the table below (inference, medium):

As page 15 proposes it, which the user has not decided:

- **Less:** the credential proxy goes as a whole if ASM-47 holds, and so do the GitHub minter, the secrets for each run, the sidecar with its ports and certificates, and our relays to demo and VS Code.
- **More:** `/dev/kvm` in the agent's sandbox and Docker in a VM there; containers on three levels in the sandbox service; a router, once there is a second VPN.
- **Better in A than in B:** what the agent controls has no network but by a policy.
- **Gap 2 weighs more:** without ASM-47 our credential proxy is an exception to the user's rule.

<a id="what-a-costs"></a>
### What A costs

| To build and keep | Size, by the PoC |
|---|---|
| **An adapter for the gateway** behind the runtime port: create, stop, start, exec, output and input, state | **the largest piece**; ASM-84 says what it looks like |
| **Policies and providers** from our settings, for three agents and each project | medium: each program, host, port and device by name |
| A forward proxy (public addresses only, not the host's own) | small: 50 lines in the PoC |
| An upstream proxy with the VPN client, and its name server | small, but the VPN client in it is untried |
| The restart order and the repair after a crash | small |
| Images that start without root, a start script and the variables for each `exec` | small to medium |
| Ports for each run's Docker, the forwarder for `localhost` | small |
| **With each release of OpenShell, about one a week:** the driver built from source, the supervisor's image, the tests on a virtual machine | **standing work**, until drivers are published (#6705) |

**What goes:** the credential proxy and the GitHub minter, about 1,450 lines, **only if ASM-47 holds**, and for the agents' logins and routes that OpenShell can take over; of the broker's container half (about 2,300 lines) a part, since the sidecar, image builds and
the VPN container still need Docker. **Inference** (medium): **under a tenth** of about 42,700 lines, at the very most 3,750, against the list above.

<a id="what-each-takes-off-us"></a>
**What each takes off us.** **Inference** (medium):

| | A | B |
|---|---|---|
| **Taken off us** | keeping up the wall around the agent and the adding of credentials to its requests: others find and mend its holes | code and kinds of containers of our own, by sharing the trusted containers (step 4). That step can be done under A too |
| **How much code** | under a tenth, as above | **not measured.** [11](findings/11-shared-trusted.md#what-goes-with-them) names what goes, not its size |
| **Added** | the list above, and work with each release | a proxy that ends TLS for GitHub, a relay for the VPN, both ours to keep up |
| **Stays ours** | everything around a run | the same, and the wall itself |

So **both** serve the aim, each in another way. Which one leaves less to maintain in all cannot be said from what was read and tried.

### What to do meanwhile

| Now, serves both | Hold back until the gaps are closed |
|---|---|
| interrupted runs that go on (step 3), shared trusted containers (step 4), the Docker sidecar (step 1), VS Code's address (step 6) | the GitHub token by our own proxy (step 2) and the VPN container for each run (step 5): A replaces both |

**When A is ready to be chosen:** 1 to 4 hold, **and** a driver binary is published (#6705) or we accept building it. **When to give it up:** 3 or 4 fail, or the drivers are still unpublished when the shared steps are done. Then step 2 and step 5 of B.

### A rival to A, found on 2027-01-01

The [survey of the market](../alternatives/index.md) found that **Docker Sandboxes** brings Docker inside, open internet and Claude's login kept outside, for the price of closed source, a sign-in and no rules by path. Recommended, not decided: the same kind of PoC (ASM-113 to ASM-115) before the choice between A and B.

**MicroVMs as the runtime below B**, and OpenShell's MicroVM driver for A, are weighed in [microvm](../microvm/options.md): B stays on Sysbox, and A with that driver is not ready.

## Option B, the fallback

What was recommended before the PoC:

- **Most objections to OpenShell have fallen**: Docker's socket, trusted code, root, KVM. **One new one remains: agents need open internet, and OpenShell cannot allow it** by itself
  ([why](findings/10-users-answers.md#open-internet)).
- **B no longer closes the agent's network.** It was "an egress proxy for each run with a list of hosts". It becomes: **our credential proxy, extended so that it adds the GitHub token**. The agent keeps its open
  way out. This is shared by all runs, needs no container for each, and decrypts only GitHub.
- **Docker and the VPN still leave the agent's container.** Both are worth doing as before.
- **New: the trusted containers of a run can be shared** ([11](findings/11-shared-trusted.md)), which of these steps simplifies most (inference, not measured), and it has nothing to do with OpenShell.

```mermaid
flowchart LR
  agent["agent: no root, no capability, placeholder for GitHub"] -- "its open network, as today" --> net(("internet"))
  agent -- "docker client" --> dk["Docker sidecar, Sysbox"]
  dk --> net
  agent -- "HTTPS_PROXY, over its isolated network" --> cp["credential proxy, shared"]
  cp -- "GitHub: decrypted, rules, token added" --> gh["GitHub"]
  cp -- "other hosts: passed through unread" --> net
  agent -- "declared hosts and ports" --> vpn["VPN container of this run"]
  vpn --> priv(("private network"))
```

**In steps, each useful alone:**

| Step | What | Needs |
|---|---|---|
| 1 | **Docker beside the agent** ([07](findings/07-docker-sidecar.md)), with `no-new-privileges` for the agent, and packages without `sudo` ([10](findings/10-users-answers.md#packages-without-sudo)) | — |
| 2 | **The GitHub token out of the agent's container**, by our credential proxy with `CONNECT` | — |
| 3 | **An interrupted run goes on** ([09](findings/09-restarts.md)) | an answer on how long files are kept |
| 4 | **Trusted containers shared** ([11](findings/11-shared-trusted.md)) | step 3 |
| 5 | **The VPN outside the agent's container** ([08](findings/08-vpn-upstream.md)) | a relay for declared hosts; best after step 2 |
| 6 | **VS Code at an address of its own** ([05](findings/05-simpler-target.md)) | — |

## A against B, again

| | A. OpenShell under our UI | B. Ours, as above |
|---|---|---|
| **Open internet** | Not by itself (#3856 open). **By a proxy of ours beside its rules**: works, ASM-79 not fully shown | Yes, as today |
| Docker | Sidecar of ours, by a port published on the host (rule 45 would change); ports listed one by one. **Works** (ASM-73) | Sidecar of ours, ports at `localhost` (ASM-66) |
| Packages without root | Image, or rebuild and restart | Also on request (ASM-77) |
| VPN | One for the gateway, who may use it by policy. **Works** with a stand-in (ASM-82); databases need no relay | A container and a small relay for declared hosts |
| Restarts | We stop, start and continue; a crash needs our repair (#4910). **Works** (ASM-72) | We continue. The services' restarts interrupt nobody until step 4 |
| Trusted code | Shared containers of ours | The same |
| Subscription sign-in | Through our credential proxy as an allowed host, or by a provider: works up to the real login (ASM-75, ASM-47) | Works |
| Federated Google credentials | Through our services as now, or pushed in; its own way (#5937) is in review | Works |
| GitHub token hidden | Yes, by its provider | Step 2 |
| What limits an agent beyond that | Rules for each program; no network of its own; Landlock and seccomp | The container, as today |

**What B costs that A does not:** `CONNECT`, a certificate authority and passing through in the credential proxy; a relay for the VPN's hosts; an op for packages. What A costs is [above](#what-a-costs). Both need the sidecar, going on after an
interruption and shared trusted containers.

## What still speaks against A

1. **It saves little code** (inference), and adds standing work with each release.
2. **More moving parts between agent and world**: its gateway, a supervisor for each sandbox, two proxies and a name server of ours.
3. **The driver is unpublished**, and lives in a second repository without releases.
4. **We could not develop it in our own sandboxes**, which are Sysbox containers.

Accepted by the user: its youth, and requirements of ours that would change.

**What speaks for it:** a sandbox without any network of its own, hardened by Landlock and seccomp, whose keeper is developed by others. For agents that do **not** need open internet it would be the
stronger wall.

<a id="what-was-called-missing"></a>
### What the earlier pages called missing

| | Now |
|---|---|
| **Trusted code for each run** | **No objection any more**: shared, outside OpenShell |
| **Subscription sign-in as a placeholder** | **Solvable without OpenShell's help.** The agent has only `proxied-on-the-host` today and talks to our credential proxy (AGT-14), which could be an allowed host: ASM-75. Our services may see the keys, so nothing else is needed. ASM-47 is the other way. A login inside OpenShell was declined (#3331) |
| **Federated Google credentials** | **Solvable today** by our services, as now. OpenShell's own way (#5937) signs with SPIFFE identities, not with our key. That a renewal cut every open connection (#5796) is reported fixed since v0.1.11 |

## The other options

- **C, simplify**, is no alternative any more but step 4 and step 6 of B.
- **D, change nothing**: the agent goes on holding its GitHub token, good for up to an hour anywhere, and is root in its container wherever Docker is on.
- **B as first proposed**, a closed network with a list of hosts, stays possible for a project that wants it: step 2's proxy is its first half. Then ASM-48, ASM-49 and ASM-68 matter.

## Trade-offs of B, said plainly

- **Code can leak.** With open internet nothing here stops an agent from sending the repository anywhere. What it can no longer do is take the token along.
- **Within the rules the agent can still misuse GitHub** through the proxy, while the run lasts.
- **Programs that ignore the proxy variables, or bring their own certificates, cannot use GitHub's token.** Everything else of theirs works.
- **The credential proxy becomes more**: it ends TLS for GitHub, so its mistakes weigh more. OpenShell's advisories show how hard that is; few hosts and no parsing beyond method and path keep it small.
- **Shared trusted containers** give up the wall between runs, and an update of them interrupts every run.
- **`sudo` and KVM go**; Docker, packages and a GCP VM take their place. The VM costs money and needs Google.

**Confidence:** high that the parts of A work alone, by the PoC; medium that they do together; medium on what it would save; high on steps 1 to 3 of B as aims; medium on the extended credential proxy (ASM-76) and on the effort of step 4.

<a id="assumptions-for-a-poc"></a>
## Assumptions for a PoC

**For A, still to be shown**, in deciding order: ASM-79 and ASM-47 (or ASM-75), each for want of a token; **ASM-83** and **ASM-84**, new. Before building, not before deciding: ASM-99, GitHub tokens minted by the gateway ([13](findings/13-container-layout.md#github-tokens-g1-to-g5)). **For the design of 2027-01-01:** ASM-104, 110, 107, 111, 109, 108 and 112, in that order, and ASM-106 only if Sysbox is kept ([15](findings/15-levels.md#poc)). [Above](#still-to-be-shown-smallest-step-first). **Done:** ASM-71, ASM-72, ASM-73 and ASM-82, all `doable`.

**For both options:**

| ID | In short | On |
|---|---|---|
| ASM-70 | each of the three agents, cut off in a turn, carries on from the note | [09](findings/09-restarts.md) |
| ASM-78 | one executor for the jobs of two runs | [11](findings/11-shared-trusted.md) |
| ASM-51, ASM-52 | VS Code's address: the gap, and its repair | [05](findings/05-simpler-target.md#assumptions) |

**Only if A fails, for B**, in deciding order:

| ID | In short | If refuted | On |
|---|---|---|---|
| ASM-67 | a set-uid file from a test container gives the agent no root | the sidecar is off in this form | [07](findings/07-docker-sidecar.md#a-trap) |
| ASM-66 | the agent's container in the sidecar's network | way A: `docker:<port>` | [07](findings/07-docker-sidecar.md) |
| ASM-76 | our proxy adds each run's GitHub token and passes the rest through unread | ASM-50: `iron-proxy` for each run | [10](findings/10-users-answers.md#open-internet) |
| ASM-77 | packages on request, without root for the agent | image, or rebuild and restart | [10](findings/10-users-answers.md#packages-without-sudo) |
| ASM-69 | hosts inside a VPN, from an agent without any capability | the VPN stays in the agent's container | [08](findings/08-vpn-upstream.md) |

**Decide nothing any more:** ASM-45 and ASM-46 (restarts may end processes), ASM-53 (merging within one run), ASM-74 (no VPN for each run, so no changed driver; a fallback if ASM-82 fails). **Only for a closed network under B:** ASM-48, ASM-49,
ASM-68.
