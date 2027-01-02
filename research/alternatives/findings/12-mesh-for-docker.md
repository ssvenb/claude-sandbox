**Feasibility:** no assumptions

# A light service mesh for Docker stacks?

Written 2027-01-02, all sources read that day; [list](../sources.md#mesh-for-docker). Beside [page 11](11-central-gateway-design.md), which weighs the user's design; what else is used for agents is on [page 13](13-zero-trust-for-agents.md). Nothing was run.

**The user's question:** "Is something like a lightweight service mesh out there which is commonly used for docker stacks?"

Marks: **[F]** read in the source; **[I]** our inference; **[E]** estimate.

## Answer

**No. None was found that is both light and common on plain Docker.** Meshes that run there exist, Consul and Kuma first, but as a control plane and a proxy beside every container. What is light for Docker are overlay networks, and those join machines rather than guard the calls inside one.

**The common practice is something else: several Docker networks and one reverse proxy.** Docker's own Compose guide shows it, a `proxy` that cannot reach the `db` as they share no network ([Compose](https://docs.docker.com/compose/how-tos/networking/)); OWASP advises custom networks for each connection ([Docker, rule 5](https://cheatsheetseries.owasp.org/cheatsheets/Docker_Security_Cheat_Sheet.html)); Traefik documents its setup with a network of its own between proxy and services ([Traefik](https://doc.traefik.io/traefik/setup/docker/)) [F].

**The user's design is that practice taken to its end** [I]: a network for every container instead of a few, and the proxy inside as well as at the front. So its parts are more familiar on Docker than a mesh would be.

How sure: that the practice is common rests on those guides and on many write-ups found by search, not on a survey; none was found that counts meshes on plain Docker. A weak sign: Traefik has 66,000 stars and nginx-proxy 20,000; the best known demo of Consul's mesh on Compose, found by a search of GitHub, has 149 and dates from 2019. Even among the most advanced cloud users only 39% run a mesh in production ([CNCF survey 2025](https://www.cncf.io/wp-content/uploads/2026/01/CNCF_Annual_Survey_Report_final.pdf), p. 16) [F].

## The candidates

**Real meshes**

| | On plain Docker | Brings | Needs | State [F] |
|---|---|---|---|---|
| **[Consul](https://developer.hashicorp.com/consul/docs/connect/proxy)** | **Possible, shown in demos.** Its documentation has the server on [Docker and Compose](https://developer.hashicorp.com/consul/docs/deploy/server/docker); the demo there is of servers, not of the mesh | Identity by certificate, mTLS, [rules by service and by HTTP request](https://developer.hashicorp.com/consul/docs/secure-mesh/intention) | A server, an Envoy beside each container; the built-in proxy is "not recommended for production" | v2.1.1, December. **Business Source License**, IBM's: use allowed, not open source |
| **[Kuma](https://kuma.io/docs/3.0.x/quickstart/universal-docker-demo/)**, universal mode | **The best documented**: a guide for Docker containers, as a demo | Identity by certificate, mTLS, rules by caller (SPIFFE ID) | A control plane, [PostgreSQL](https://kuma.io/docs/3.0.x/introduction/architecture/) to keep its state, a token and an Envoy for each container. The guide installs the proxy **inside** each container, as root in a privileged shell | v3.0.1, October. Apache-2.0 |
| **[Istio](https://istio.io/latest/docs/ops/deployment/vm-architecture/)**, **[Linkerd](https://linkerd.io/docs/features/non-kubernetes-workloads/)** | **No.** Both take in machines outside, but the control plane stays in Kubernetes | | A Kubernetes cluster | Active |
| **[Cilium](https://docs.cilium.io/en/stable/operations/system_requirements/)** | **Not found.** It names running without Kubernetes, with etcd; no guide for Docker found, and of its plugins only the Kubernetes network one is left in its repository | | | Active |
| **[Traefik Mesh](https://github.com/traefik/mesh)** | **No**, for Kubernetes | | | Last release August 2022 |

**Put together by hand**

| | On plain Docker | Brings | Needs |
|---|---|---|---|
| **Envoy beside each container** | An official [Compose example](https://www.envoyproxy.io/docs/envoy/latest/start/sandboxes/double-proxy) with mTLS, as a sandbox to learn from | mTLS, rules by path | Our own certificates and configuration for each |
| **[ghostunnel](https://github.com/ghostunnel/ghostunnel)** beside each | Images on Docker Hub, maintained (v1.12.1, December) | mTLS and a list of allowed callers. **The lightest proof of identity found.** No rules by path | Certificates, or SPIRE |
| **[SPIRE](https://github.com/spiffe/spire/blob/main/doc/plugin_agent_workloadattestor_docker.md)** (v1.17.0, December) | Yes: it recognises a container by its **labels**, asking Docker | Short-lived certificates without a secret to hand out; **agentgateway [can use them](https://github.com/agentgateway/agentgateway/tree/v1.9.0/examples/traffic-spiffe)** | A server, an agent with **Docker's socket**, its own socket in every container. Gives identity alone: no proxy, no rules |

**Overlay networks**

| | On plain Docker | Brings | Needs |
|---|---|---|---|
| **[Tailscale](https://tailscale.com/docs/features/containers/docker)**, **[NetBird](https://docs.netbird.io/get-started/install/docker)** | **Yes, documented with Compose**: a container of theirs beside yours | A key for each member, encryption, rules by member and port | A control server, theirs or your own; a key for each. NetBird's image asks for `NET_ADMIN`, `SYS_ADMIN` and `SYS_RESOURCE` |
| **[Nebula](https://github.com/slackhq/nebula)** | An image; made for hosts | Certificates with groups, rules by group and port | Our own certificate authority |
| **[OpenZiti](https://github.com/openziti/ziti)** | Images for its parts | Nearest to a mesh: identity "not IP-based", rules by service | A controller, routers, a tunneler or its library for each |
| **Docker [Swarm](https://docs.docker.com/engine/swarm/networking/)** | Part of Docker | Encryption between **machines**, which is off by default | Nothing. But no identity or rules for each service: whoever is on a network reaches all on it [I] |

## Against the user's design

| | One agentgateway, a network for each container | Mesh with a proxy for each container (Consul, Kuma) | agentgateway **with** certificates (SPIRE, or our own) | Overlay (Tailscale, NetBird, OpenZiti) | Ours today |
|---|---|---|---|---|---|
| **One shared proxy** | Yes | **No**: a fault or a takeover stays with one container; the control plane is still shared | Yes | **No** | **No proxy at all** |
| **The address as identity** | Yes | **No**, a certificate | **No**, a certificate | **No**, a key | **No**, a key |
| **Services that check nothing** | Yes | Yes, but the check stands beside each service and not in the middle | Yes | Yes, and only by port for most | **They check**, by op |
| **Rules by op** | Yes, over HTTP | Consul yes; Kuma by caller, by path not found | Yes | Mostly no | Yes |
| **Way out, keys added** | **Yes** | Way out yes, keys for GitHub or Claude: not looked into | **Yes** | No | Yes, by the credential proxy |
| **Weight for tens of containers** [E] | One or two containers | **Twice the containers**, and a control plane | One to three more | A client for each, and a control server | None |

**What stands out** [I, medium]:

- **A mesh would mend two of the three unusual points and double what runs here.** It is made for many teams and machines. And an agent that is root in its container must not share it with the proxy that guards it: Kuma's guide does just that.
- **What a mesh would bring the trusted side, we largely have**: our handshake gives each caller a provable identity and encryption, and each service checks by op, without a proxy. Going from there to a mesh would mean more parts for about the same.
- **If the address turns out too weak** (ASM-131 refuted), the smallest step is **a client certificate for each container, checked by the same agentgateway**. That way was shown in [lab/078](../../../lab/078-gateway-who-calls/README.md). SPIRE would spare handing certificates out, but its agent wants Docker's socket, which we keep from every container but the sandbox service's, and that one has only our broker's (SEC-111).

## Recommendation

**No mesh, and no PoC of one.** Go on with the user's design under [page 11's conditions](11-central-gateway-design.md#recommendation) ([tried since](14-central-gateway-poc.md)), certificates for each container as the way back should the address fail.

*Trade-off:* the three unusual points stay, lessened by the conditions and not removed. Look again if the sandbox ever spans several machines: then an overlay, or Kuma, has a job to do.

**Confidence:** high that Istio, Linkerd and Traefik Mesh need Kubernetes; medium-high that no light and common mesh for Docker exists, since a search can miss a small one; medium on the weights.
