**Feasibility:** open

# Docker for the agent, outside its sandbox

Follow-up of 2026-12-30, item 2. Names in brackets are rows of [sources.md](../sources.md). "Sidecar" here is a Sysbox container of the run's own in which only a
Docker daemon runs; the agent has the client. We ran nothing.

## Verdict

**Since 2027-01-01**, if OpenShell is adopted: the user decided that there is no sidecar, and that a Sysbox broker takes its place. **Recommended against that, and not decided:** [Docker in the agent's VM](17-docker-broker.md).

**The idea holds, and is worth doing without OpenShell.** The agent's container then needs no Sysbox, no root and no `docker` group. In our own architecture it is
simple. Through OpenShell it should work too, but published ports need a list, and the daemon needs a guarded way out that OpenShell does not give it.
**One condition: the agent's container must run with `no-new-privileges`**, or the change makes things worse ([why](#a-trap)).

```mermaid
flowchart LR
  subgraph run["one run, untrusted"]
    agent["agent: docker client, no root, no capability"]
    dk["Sysbox container: dockerd and the test containers"]
  end
  ws[("/workspace and a shared /tmp")]
  agent -- "DOCKER_HOST, published ports" --> dk
  agent --- ws
  dk --- ws
  agent --> eg["egress proxy of this run"]
  dk -- "its only way out" --> eg
  eg --> net(("internet"))
```

## In our own architecture

| Need | How | Confidence |
|---|---|---|
| **Client to daemon** | `DOCKER_HOST=tcp://…`. Attach, exec and BuildKit's session upgrade the HTTP connection and then use it raw ([moby-hijack]); on a plain network nothing is in the way. With our egress proxy the agent has proxy variables, which the client obeys for its ordinary calls ([moby-conn]): the daemon's name belongs in `NO_PROXY` | high |
| **Published ports** | Two ways, below | medium |
| **Bind mounts** | The daemon looks a path up on **its** side, so the same volume at the same path in both. A demo gets the mirror at `/workspace` that way already (DEV-54). Tests that bind files from `/tmp` need that shared too. Every other path of the agent's fails or is empty | high |
| **File owners** | Sysbox maps IDs on mounts, so user 1000 is the same on both sides ([sysbox-storage]). What a test container writes as root belongs to root, and the agent removes it by `docker run`, not `rm` | high |
| **Build, compose** | The build context comes from the client's side ([buildkit-sync]); compose is a plugin of the client ([compose-readme]) | high |
| **Testcontainers** | `DOCKER_HOST` and, where needed, `TESTCONTAINERS_HOST_OVERRIDE` ([tc-config]). Its docs demand the source directory at the same path ([tc-dind]) | medium |
| **Who starts it** | The virtualization plugin by `register_container`, as a demo: tied to the session and removed with it (SBX-13, SBX-14). A demo already gets Sysbox (DEV-65) | high |
| **Images between runs** | A plugin volume at `/var/lib/docker` keeps them for a resume; two daemons may never share one ([sysbox-dind]) | high |

### Published ports: two ways

| | A. A network of the two | B. The agent joins the sidecar's network namespace |
|---|---|---|
| A port of a test container is at | `docker:5432` | **`localhost:5432`**, as on a laptop |
| Breaks | tests and `.env` files that say `localhost` | nothing known |
| Needs | NET-02 and NET-03 to allow this one container on the agent's network | the same, and a new typed option of the broker: "the network of that container of the same run" |
| Tried by others | GitLab's `docker:dind` service: `tcp://docker:2376`, or 2375 without TLS ([gitlab-dind]) | the containers of a Kubernetes pod share a network namespace and reach each other at `localhost` ([k8s-pods]); not with Sysbox for one of them alone |

**Recommendation: B, if ASM-66 holds** (an ordinary container in a Sysbox container's network namespace), else A.

### The daemon's way out

**Since the user wants open internet (2026-12-30) the sidecar simply has an open way out, as the sandbox has today.** What follows holds only where a project's egress is closed after all.

The daemon runs as root and the agent controls it, so no rule **inside** the sidecar counts. What counts is that the sidecar is **only** on an isolated network on which the
run's egress proxy is the one exit ([option B](../options.md)).

- **Pulls:** `proxies` in the daemon's settings ([docker-dproxy]). Registries must be on the project's list.
- **Test containers and builds:** proxy variables, set in the client's `config.json` ([docker-cproxy]). A program that ignores them gets nothing: it fails closed.
- **HTTPS inspection** fails in a test container that does not know the proxy's certificate authority. Give the sidecar rules by host name alone.
- **Until the egress proxy exists** the sidecar gets an open way out, as the sandbox has today (NET-04): no worse, no better.

<a id="a-trap"></a>
### A trap: set-uid files

**Inference** (high confidence, from [sysbox-storage]: root in a Sysbox container writes to a mount "as if it were the root user on the host"). Today the agent's whole
container is under Sysbox, so root in it is nobody on the host. With the sidecar the agent's container is an ordinary one, whose root is the **host's** root ID. A test
container could put a set-uid root program into `/workspace`, and the agent could start it there.

`no-new-privileges` stops this. The runtime port has it already as `unprivileged` (`drop_capabilities`). It also rules out `sudo`, so **the sidecar and `sudo` exclude each
other**. **ASM-67** tests it. The same holds for each other container that mounts `/workspace` (the demo, the editor).

## Without `sudo`

**Fact.** `sudo` is off by default already (PERM-01). What gives every Docker project root today is the `docker` group (VIRT-04). So only projects that set `sudo` or
`tools` lose something.

More ways since the user's answers, `apt` on request among them: [10](10-users-answers.md#packages-without-sudo).

| Lost | Instead |
|---|---|
| `apt install` at run time | `apt` in project-setup, built into the image, there with the next run |
| Global npm and pip packages | `homeInstalls` puts them into the home |
| A system package just for a test | `docker run` an image that has it |
| `mount`, `ip`, `tcpdump`, `strace` | inside a container of the sidecar |

Others: OpenShell expects an image of one's own ([os-matrix]). Docker Sandboxes keeps `sudo`, as its boundary is a virtual machine ([dsbx-iso]).

## Through OpenShell

The workload has no network; each TCP connection goes through the supervisor.

| Need | Verdict | Why |
|---|---|---|
| **Docker's API** | **Should work, as `protocol: tcp`**, which relays bytes | With `rest` it cannot: requests with `Upgrade` get 403 ([os-rules]) |
| **Reaching the daemon** | **Awkward** with the stock driver | The supervisor is on the host's network or Docker's default bridge ([os-docker-src]), where our networks' names do not resolve. Left is a port on the host as `host.openshell.internal`, which every local user reaches, so mutual TLS (`tls: skip`) is a must. **It also breaks architecture rule 45**, by which no published port crosses a container's boundary: an exception for each run, or a changed driver ([10](10-users-answers.md#rule-45-and-the-sidecar-under-openshell)) |
| **Proxy variables** | Not in the way | OpenShell removes them from the agent and its commands ([os-process]), so Docker's client dials the daemon directly for every call |
| **Published ports** | **Only listed ones** | A `tcp` endpoint needs a host and each port ([os-schema]); we found no ranges. Docker picks random ports from the kernel's range ([moby-ports]), which can be narrowed in the sidecar and listed whole |
| **`localhost`, UDP** | **No** | The sandbox's sockets are its own loopback ([os-matrix]); only TCP and DNS are carried. A small forwarder in the sandbox could restore `localhost` for TCP |
| **Bind mounts** | Yes | A labelled volume in both ([os-runtimes]) |
| **The daemon's way out** | **Not OpenShell's** | A supervisor serves its own workload alone. So our egress proxy is needed as well, and one run has **two** sets of rules |
| **Who starts it** | Our broker | [06](06-broker.md#what-cannot-go) |

**Confirmed** by the PoC (ASM-73, [lab/051](../../../lab/051-docker-beside-sandbox/README.md)), all five uses. It took more than expected: the policy must allow `/dev/ptmx` and `/dev/pts`, or no program can open a terminal; each run needs a port range of its own on the host;
and `localhost` needs a forwarder of ten lines in the sandbox. A set-uid file of a test container gave the agent no root there, in one try. A driver of our own that puts the supervisor on the run's network would remove the detour over the host.

## Other solutions

| Solution | For us |
|---|---|
| **Docker Sandboxes**: a microVM with a daemon of its own inside, all its TCP through a proxy on the host ([dsbx-arch]) | The strongest wall, and simplest for the agent. But a product, not a part ([03](03-others.md)). It confirms the rule: a daemon for each sandbox, never the host's |
| **GitLab's `dind` service** ([gitlab-dind]) | The same shape as the sidecar, but privileged. Sysbox avoids that |
| **Testcontainers Cloud** ([tc-cloud]) | An SSH tunnel to a daemon at Docker's. Code and images leave the machine; no `docker run` by hand; paid |
| **OpenShell's VM driver** | **Does not help.** The agent in the VM has no root and no capability either ([os-vm]); one gateway has one driver ([os-runtimes]) |
| **Rootless Docker or Podman in the sandbox** | Not under OpenShell, which blocks mounts and new namespaces ([os-security]) |
| **BuildKit alone** | **Inference:** it builds images ([buildkit]) and has no API of Docker's to run test containers |
| **The daemon in a small VM** in place of Sysbox | The same sidecar with a kernel of its own. Later, if Sysbox is no longer enough; needs `/dev/kvm`. **Corrected 2027-01-01:** with Kata only by way A, as it [cannot share a network namespace](../../microvm/findings/02-what-it-changes.md#item-by-item) |

## Requirements that would change

| ID | Change |
|---|---|
| VIRT-02, VIRT-03, VIRT-08, VIRT-10, VIRT-11 | The daemon in a container beside the sandbox; the name server for it moves along |
| VIRT-04, SEC-02 | Better: with the sidecar the agent is **not** root in its own container. It still is in the sidecar |
| NET-02, NET-03, SBX-13 | A registration may ask to be on the agent's network |
| NET-04 | The sidecar's way out is the agent's |
| SEC-113 | Goes for the sidecar once it is on isolated networks alone |
| PERM-02, PERM-03 | Refused beside `docker`, or the user picks |
| SEC-105, `sandbox.create` | For way B: join the network of a container of the same run |
| VIRT-05, VIRT-06, VIRT-07, VIRT-09 (`kvm`) | Can go: the user takes a GCP VM instead (gcp-vm, VM-50) |

## Is it worth it without OpenShell?

**Yes.** The agent loses root in the container that holds its tokens; the agent's image loses the engine; the daemon can stop without the
agent. It costs one more container for a Docker project, a shared `/tmp`, and for way B a new option in the broker. Sysbox stays a requirement of the host.

**Confidence:** high on the shape, medium on way B and on OpenShell's side.
