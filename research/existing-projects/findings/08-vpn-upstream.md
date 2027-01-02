**Feasibility:** open

# VPN on the proxy's side

Follow-up of 2026-12-30, item 3. OpenShell at v0.1.14. Names in brackets are rows of [sources.md](../sources.md). We ran nothing.

## Verdict

**Since 2027-01-01** the user wants a VPN container for each credential; how several fit one gateway: [18](18-vpn-per-credential.md).

**Since the user's later decisions (2026-12-30)** no VPN for each run is needed; it is enough to configure which container may use it. **That is all that is decided.**
**How** is open. The PoC tries the lead's idea (inference): one upstream proxy for the gateway that holds the VPN, and policies that say who may use it. The stock driver would then suffice, names inside the VPN
aside: [12](12-poc-openshell.md#vpn-by-policy). **Confirmed** by the PoC with a stand-in for the VPN (ASM-82, [lab/054](../../../lab/054-vpn-by-policy/README.md)): HTTPS, raw TCP **and plain HTTP** go through it, against the table below. Names need
a supervisor image of ours with one variable set.

**Since the user's answers (2026-12-30):** a declared list of hosts is enough, and the agent keeps an open way out for everything else, so only the VPN's hosts go by this proxy.

**The idea is right, and worth doing without OpenShell.** The agent loses `NET_ADMIN`, `/dev/net/tun` and the VPN's credentials, and the one exception to short-lived credentials
(SEC-79, SEC-80) goes. **In OpenShell as shipped it works only for a whole gateway, not for one run**; for that it takes a driver of our own.

```mermaid
flowchart LR
  agent["agent: no capability, no VPN credential"] -- "HTTP(S), declared TCP" --> eg
  subgraph t["one network namespace, trusted"]
    eg["egress proxy"]
    vpn["VPN client: NET_ADMIN, tun, cookie or key"]
  end
  eg -- "names and addresses of the VPN" --> tun(("private network"))
  eg -- "everything else" --> net(("internet"))
```

## What OpenShell's supervisor can do

| Question | Answer | Source |
|---|---|---|
| Can it have an upstream proxy | **Yes**: `https_proxy`, `no_proxy`, a login, a certificate authority | [os-config] |
| For one sandbox | **No.** "Operator-owned" in the driver's settings; no sandbox may choose it. One gateway, one setting | [os-config], [os-docker] |
| HTTPS | Through it, by `CONNECT` | [os-upstream] |
| Databases, ssh (`protocol: tcp`) | **Through it too**, by `CONNECT` to the address the supervisor resolved | [os-upstream-tcp] |
| Plain HTTP | **Not through it**: always dialled directly | [os-upstream] |
| SOCKS | Refused | [os-upstream] |
| Names that resolve only inside the VPN | **The supervisor's own resolver must know them.** With `proxy_connect_by_hostname` the proxy resolves, but native TCP ignores that setting | [os-config], [os-upstream-tcp] |
| A resolver that changes later | Not noticed: it takes the first name server at its start and keeps it (#5197, accepted, open) | [os-5197] |
| Private addresses | Allowed for a host named exactly; loopback and link-local never | [os-rules] |
| A network of ours for the supervisor | **No**: the host's or Docker's default bridge | [os-docker-src] |
| UDP, ping | Not carried | [os-docker] |

So there are three ways:

| Way | For one run | Verdict |
|---|---|---|
| The VPN on the host, supervisors on the host's network | no: every sandbox has it | Not acceptable: every project's agent could be allowed in |
| A gateway for each VPN project, its `https_proxy` our VPN container | yes, by many gateways | Works on paper; plain HTTP and inside names do not |
| **A driver of ours starts the supervisor in the VPN container's network namespace** | **yes** | The clean one: DNS, HTTP and TCP all go by the VPN's routes. The upstream proxy is not needed. A change to the Docker driver, to be carried along with each release. **ASM-74** |

## In our own architecture (option B)

A container of the run's own, trusted, holds the VPN client; the run's egress proxy shares its network namespace. The VPN's own routes split the traffic as today (AC-10).

| Traffic | How | Notes |
|---|---|---|
| **HTTP, HTTPS** | the proxy variables | The proxy resolves the name, so inside names work. By `iron-proxy` or ours alike |
| **ssh, git over ssh** | `ProxyCommand` through the proxy's `CONNECT` or SOCKS5 | As `ssh vm` does already (VM-76). `iron-proxy` has such a listener, but **expects** HTTP or TLS in it ([iron]); whether it relays anything else is open |
| **Databases** | **declared forwards**: `db.example.edu:5432` in the project's settings, a relay on the agent's network that has that name | **Inference** (medium, from experience, no source): most database clients know no proxy. Two hosts with the same port need two addresses |
| **A whole network by address** (`10.0.0.0/8`) | no | The agent can no longer scan or reach what nobody declared. **That is the gain, and the loss** |
| **UDP, ping** | no | |
| **Names** | resolved at the proxy's side alone | The agent's own `dig` does not see them |

This is where OpenShell is ahead: it hands out placeholder addresses by DNS, so that every program reaches a declared `host:port` without knowing of a proxy ([os-rules]). We
would write a small relay for declared hosts.

### The two VPN types

| Type | On the proxy's side |
|---|---|
| **AnyConnect** | `openconnect` runs in the trusted container as today in the agent's. The cookie never reaches the agent. Without `NET_ADMIN` there is `ocproxy`, a SOCKS server in user space, but it was last changed in 2021 ([ocproxy]) |
| **NetBird** | The peer is the trusted container. It also runs without `NET_ADMIN` and `tun` and then offers SOCKS5, but **without its DNS**: peers by address only ([netbird-faas]). That proxy asks for no login, and before 0.74.7 it listened on all interfaces ([netbird-6812]). Prefer the ordinary client with `tun` |

**Added on 2027-01-01:** `ocproxy` has had no push since 2021; a maintained container with openconnect, AnyConnect included, and an HTTP and a SOCKS proxy is [wazum/openconnect-proxy](https://github.com/wazum/openconnect-proxy) (GPL-3.0, wants `NET_ADMIN`). See [alternatives](../../alternatives/findings/04-parts.md#private-networks-for-chosen-sandboxes).

**Lost with NetBird:** others in the mesh can no longer connect **to** the agent. No requirement asks for that.

**Who may have `NET_ADMIN`.** SEC-110 gives a plugin's process no capability. The VPN container is one of a new kind: the image of the runs, `NET_ADMIN`, `tun`, no plugin code but the VPN
client. Forwarding is off in the sandbox's own containers (SEC-107), and stays so: the proxy ends each connection, nothing is routed.

## Requirements that would change

| ID | Change |
|---|---|
| VPN-02, VPN-05, VPN-06 | The capability and the device for the VPN container, not the agent's |
| AC-01, AC-08..AC-11, AC-13..AC-15 | "The container" becomes the VPN container; the briefing names the declared hosts |
| NB-02, NB-12..NB-14 | The same |
| **SEC-79, SEC-80, and the exceptions in SEC-10, SEC-23 and rule 23** | **Can go**: the cookie stays outside |
| SEC-110, STK-11, SBX-38 | The new kind of container |
| NET-02, NET-04 | The agent's way out is the proxy alone |
| New | the setting for declared forwards; what happens when the tunnel drops: connections fail, and nothing falls back to the open way |

**Confidence:** high on what OpenShell does, high on HTTP(S) in our own, medium on the forwards (ASM-69).
