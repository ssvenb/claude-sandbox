**Feasibility:** open

# The agent's Docker, without a sidecar

Of 2027-01-01. What "we replace it with the sysbox broker" ([decision 6](15-levels.md#the-decisions)) can mean. Names in brackets are rows of [sources.md](../sources.md). Nothing was run.

## Verdict

**Recommendation: reading A, with the network taken away.** When a run needs Docker, the broker starts one Sysbox container with a `dockerd` for that run. It has **no network**. The agent reaches it by a unix socket in the session's link volume, and its only way out is the agent's own sandbox, so **OpenShell's policy for the agent holds for its
containers too**. That meets decision 4 in effect, though the container itself is not OpenShell's. **ASM-106.**

**The question for the user:** is a daemon of the run's own, started by the broker, what you mean? The readings differ much in what they need.

## The readings

**Fact:** OpenShell's Docker driver starts containers without root and capabilities, with no setting for another runtime ([os-docker], [os-docker-src15]). So no Sysbox container can be an OpenShell sandbox.

| | A. The broker starts a Sysbox container with `dockerd` for the run | B. The broker starts single containers, the agent has no daemon | C. `dockerd` in the run's VM |
|---|---|---|---|
| What differs from the sidecar | started on request, by the broker, without a network | everything | no Sysbox for the agent at all |
| `docker run`, `exec`, `-it` | the real thing (lab/051) | each call must be imitated and checked by us | the real thing |
| `docker build` | the real thing | **needs a builder**: in the host's daemon, `RUN` steps of the agent would run outside Sysbox. So a daemon in Sysbox again | the real thing |
| Bind mounts of the workspace | one volume at the same path on both sides (lab/051) | the broker must turn paths into parts of the volume, and check them | the workspace must be shared into the guest (9p), slower |
| Ports | by the link, at `localhost` | by networks that the broker makes | by `ssh` |
| Compose, Testcontainers | real daemon; not tried in lab/051 | many more calls to imitate (networks, volumes, events) | real daemon |
| A mistake in our check | harmless: the daemon is in Sysbox | **root on the host**, as the broker speaks to the host's `dockerd` | harmless |
| Decision 4 | in effect, by having no network | a network for each container would be ours to close | **to the letter**: the VM is a sandbox |
| Costs | a daemon and its images for each run | a second Docker API, kept up by us | KVM on the host, memory, a boot of half a minute or more (#606), gone with each restart of the gateway |
| Verdict | **recommended** | **no**: most logic, weakest wall | **ASM-110**, if the user wants no Sysbox, or as the way back |

**A fourth reading, each test container an OpenShell sandbox, fails at once:** OpenShell refuses images that start as root ([os-docker]), as most database images do. **Inference**, high.

<a id="no-network"></a>
## How A works without a network

```mermaid
flowchart LR
  subgraph as["agent sandbox"]
    cli["docker client"]
    lh["forwarder: localhost ports"]
    out["forwarder: way out"]
  end
  subgraph lk["link volume"]
    s1["docker.sock"]
    s2["ports.sock"]
    s3["out.sock"]
  end
  subgraph sx["Sysbox container, no network"]
    d["dockerd"]
    t["test containers"]
    r["relay"]
  end
  cli --> s1 --> d --> t
  lh --> s2 --> r --> t
  d & t -- "proxy address" --> r --> s3 --> out
  out == "the agent's policy" ==> fp["forward proxy"] --> net(("internet"))
```

| Part | How |
|---|---|
| **The API** | `dockerd` listens at `/link/docker.sock`, `DOCKER_HOST=unix:///link/docker.sock`. Against lab/051: no port on the host, no certificates, and rule 45 stays |
| **Published ports** | One forwarder in the agent's sandbox passes connections at `localhost:<port>` on, for each port that `dockerd` has published. Against lab/051: no range for each run, and `localhost` holds for tests |
| **Way out** | The daemon and, by the client's `proxies` setting, builds and containers get a proxy address in the Sysbox container ([docker-dproxy], [docker-cproxy]). It leads through the link to a forwarder **in the agent's sandbox**, whose connection to the forward proxy is checked by the agent's policy |
| **Everything else** | There is no other way: no route, no name server |

**Why the agent may hold the forwarder:** it can stop or change it, and harms only itself. What leaves is what its own policy allows. So nothing has to be trusted here (**inference**, high).

**What is lost against today and lab/051:** test containers without proxy settings have no internet, no UDP or ping, and VPN or GitHub's token are not there unless the project's own settings take them along. A `docker pull` and the package managers in a build work with the proxy.

**If ASM-106 fails:** the Sysbox container on an isolated network of ours whose only other member is the forward proxy. The wall is then our network's, not OpenShell's policy.

**Root in these containers** is not root on the host (Sysbox), and a set-uid program in the workspace does not help the agent, as OpenShell sets `no-new-privileges` ([07](07-docker-sidecar.md#a-trap), seen once in lab/051).

## The broker

**Decision 3** keeps what [13](13-container-layout.md) called the small Docker broker. It starts: the Sysbox container of a run, the trusted containers of plugins, and the image builds. It takes **no image, mount or option from the agent**: the agent's side asks the sandbox service for "Docker for this run", and the rest is fixed. That keeps it small, and is
the real difference to reading B.

It holds Docker's socket, which is root on the host; the user allowed that for a trusted container ([10](10-users-answers.md#the-answers)). Sysbox is then needed on a host only where a project has Docker on.

## Requirements that would change

Beyond those of [07](07-docker-sidecar.md#requirements-that-would-change): NET-03 and NET-04 (a container of a run with no network at all), DEV-65 (the demo's Docker). Rule 45 would stay, against pages 07 and 12.

**Confidence:** high that B is the wrong way; medium on ASM-106: each part is ordinary, the whole was never run.
