**Feasibility:** open

# Options and recommendation

Of 2026-12-29; revised twice on 2026-12-30, last after [the user's answers](findings/10-users-answers.md). The versions before are in this file's history.

## Recommendation: still B, in a smaller form, and then simplify

**Keep our architecture; do not adopt OpenShell.** That stays the same. The reason changes, and so does what B is.

- **Most objections to OpenShell have fallen**: Docker's socket, trusted code, root, KVM. **One new one decides alone: agents need open internet, and OpenShell cannot allow it**
  ([why](findings/10-users-answers.md#open-internet)). What is left of its worth without that, a list of hosts by program, is what the user does not want.
- **B no longer closes the agent's network.** It was "an egress proxy for each run with a list of hosts". It becomes: **our credential proxy, extended so that it adds the GitHub token**. The agent keeps its open
  way out. This is shared by all runs, needs no container for each, and decrypts only GitHub.
- **Docker and the VPN still leave the agent's container.** Both are worth doing as before.
- **New: the trusted containers of a run can be shared** ([11](findings/11-shared-trusted.md)), the largest simplification, and it has nothing to do with OpenShell.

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
| **Open internet** | **No** (#3856 open). A detour through a proxy of ours would empty A of its point | Yes, as today |
| Docker | Sidecar of ours, reached by a changed driver or an exception to rule 45; ports listed one by one | Sidecar of ours, ports at `localhost` (ASM-66) |
| Packages without root | Image, or rebuild and restart | Also on request (ASM-77) |
| VPN for one run | With the changed driver; databases need no relay then | A container and a small relay for declared hosts |
| Restarts | We stop, start and continue; a crash needs our repair (#4910) | We continue. The services' restarts interrupt nobody until step 4 |
| Trusted code | Shared containers of ours | The same |
| Subscription sign-in | Through our credential proxy as an allowed host (ASM-75), untested | Works |
| Federated Google credentials | Through our services as now, or pushed in; its own way (#5937) is in review | Works |
| GitHub token hidden | Yes, by its provider | Step 2 |
| What limits an agent beyond that | Rules for each program; no network of its own; Landlock and seccomp | The container, as today |

**What each still costs to build.** No estimate of time: nothing was built or tried.

| | A | B |
|---|---|---|
| **Shared by both** | Docker sidecar, VPN container, going on after an interruption, shared trusted containers | the same |
| **Only here** | a client of the gateway in place of the runtime port, for output, input, attaching and state · policies for three agents and each project · certificates, database and driver in the stack · **a changed driver, kept up with a release about every week** · images without root at start · the repair after a crash · open internet, by a change to its supervisor that upstream has not accepted | `CONNECT`, a certificate authority and passing through in the credential proxy · a relay for the VPN's hosts · an op for packages |
| **Goes** | the credential proxy's data plane and the GitHub minter at most (about 1,450 lines), less if the proxy stays for the sign-ins; the broker's container half ([11](findings/11-shared-trusted.md#does-the-docker-broker-go-too)) | a run's trusted containers and networks |

A is B's shared part **plus** the longer list. So the shared part is right to build first in either case.

## What still speaks against A, in order

1. **Open internet.** Hard. Until it is solved upstream, A is out.
2. **A changed driver**, for the sidecar and the VPN, in a second repository that moves weekly.
3. **Youth.** Ten months old; a crashed gateway leaves every sandbox in `Error`; two critical advisories in December.
4. **Little of our code goes.** Unchanged ([04](findings/04-adopting.md#what-goes-what-stays)).

No longer against it: who holds the socket, two places with keys, trusted code, `sudo`, KVM, declared hosts in a VPN, agents that stop at a restart.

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

## When to look again at OpenShell

When **#3856 is solved in a release**, names enough included, **and** a driver setting puts a sandbox's supervisor on a network of our choice, **and** #4910 is fixed. All three, since each alone leaves
us a patch to carry. Or when agents without open internet become the rule.

**Confidence:** high that A is out while #3856 is open; high on steps 1 to 3 as aims; medium on the extended credential proxy (ASM-76) and on the effort of step 4.

<a id="assumptions-for-a-poc"></a>
## Assumptions for a PoC

In deciding order. The first group decides B; the second is only for A, and its first row can end it.

| Order | ID | In short | If refuted | On |
|---|---|---|---|---|
| 1 | ASM-67 | a set-uid file from a test container gives the agent no root | the sidecar is off in this form | [07](findings/07-docker-sidecar.md#a-trap) |
| 2 | ASM-66 | the agent's container in the sidecar's network: Docker's client, `localhost` ports, mounts, Testcontainers | way A: `docker:<port>` | [07](findings/07-docker-sidecar.md) |
| 3 | ASM-76 | our proxy adds each run's GitHub token for `git` and `gh`, shared, and passes the rest through unread | ASM-50: `iron-proxy` for each run | [10](findings/10-users-answers.md#open-internet) |
| 4 | ASM-77 | packages on request, without root for the agent | image, or rebuild and restart | [10](findings/10-users-answers.md#packages-without-sudo) |
| 5 | ASM-70 | each of the three agents, cut off in a turn, carries on from the note | that agent waits for the user; step 4 costs more | [09](findings/09-restarts.md) |
| 6 | ASM-78 | one executor for the jobs of two runs | executors stay as they are | [11](findings/11-shared-trusted.md) |
| 7 | ASM-69 | HTTP, a database and ssh inside a VPN, from an agent without any capability | the VPN stays in the agent's container | [08](findings/08-vpn-upstream.md) |
| 8 | ASM-51, ASM-52 | VS Code's address: the gap, and its repair | — | [05](findings/05-simpler-target.md#assumptions) |
| A1 | ASM-79 | open internet under OpenShell. **Expected to be refuted** | A is out; the rest need not be tried | [10](findings/10-users-answers.md#open-internet) |
| A2 | ASM-74 | a changed driver puts the supervisor on a run's network | exceptions to rule 45 | [08](findings/08-vpn-upstream.md) |
| A3 | ASM-73 | Docker's client through the supervisor | no Docker, so A is out | [07](findings/07-docker-sidecar.md#through-openshell) |
| A4 | ASM-72 | stop, new gateway, start: every sandbox back with its files; the same after a crash | A is out | [09](findings/09-restarts.md) |
| A5 | ASM-75, ASM-47 | the subscription, by our credential proxy or by a provider | A is out if both are | this page, [04](findings/04-adopting.md#assumptions) |
| A6 | ASM-71 | the gateway without Docker's socket | the gateway has it, which is allowed now | [06](findings/06-broker.md) |

**Only as a fallback or for closed projects:** ASM-50 (if ASM-76 fails), ASM-48, ASM-49 and ASM-68 (a closed network). **Decide nothing any more:** ASM-45, ASM-46 (restarts may end processes) and ASM-53 (merging within
one run).
