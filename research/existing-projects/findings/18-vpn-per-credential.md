**Feasibility:** open

# A VPN container for each credential

Of 2027-01-01, for [decision 2](15-levels.md#the-decisions). Names in brackets are rows of [sources.md](../sources.md). Nothing was run.

## Verdict

**One VPN for the gateway works as lab/054 showed** (ASM-82): OpenShell's own upstream proxy setting, and policies that name the hosts. Ours are the container with the VPN client, a name server for its names, and one line in the supervisor's image that says where that is.

**For more than one: a trusted container for each credential, and a small router before them** in the same place. OpenShell's policy names each host and port inside each VPN, so it alone decides who reaches what, and **config level holds without any login for sandboxes**. The router is an exception in the sense of [decision 7](15-levels.md#the-decisions): it decides no access, but it is ours,
because OpenShell has only one upstream proxy. **ASM-108.**

**The VPN container as an explicit proxy of the agent is not the way:** OpenShell would see only that a sandbox uses the VPN, not for which host, so limits within it would need a list and logins of ours. And a program has **one** proxy setting, which the forward proxy has already.

## The problem

**Facts** (lab/054, [08](08-vpn-upstream.md)): a gateway has one upstream proxy, and a supervisor one name server. The proxy gets **addresses, never names**. So with two VPNs that both use `10.0.0.5`, it cannot tell which one is meant.

## The ways

| | 1. Explicit proxy | **2. Router behind OpenShell** | 3. One port for each declared host |
|---|---|---|---|
| How | The policy allows the VPN container as one `tcp` host; the agent's programs send `CONNECT name:port` to it | The name server gives each VPN host an address that **we** made up. The router, in the place of the upstream proxy, knows which VPN and name stand behind it and asks that VPN's container for the **name** | The container listens on a port for each `host:port`; the policy names the port |
| Same addresses in two VPNs | no matter: names are resolved there | no matter: the made-up addresses differ | no matter |
| Same **names** in two VPNs | no matter | refused, see below | no matter |
| HTTP, HTTPS | needs a second proxy setting: a **dispatcher** in the sandbox, as `HTTPS_PROXY` holds one address | nothing to set; the hosts in `NO_PROXY` | wrong port, and the certificate does not fit the name |
| `ssh` | `ProxyCommand` for the declared hosts | nothing to set | port in the settings |
| Databases | a forwarder on loopback for each; clients that check the name in the certificate need care | nothing to set | port in the settings |
| **Who checks the host and port** | **our proxy**: OpenShell sees only the VPN container | **OpenShell's policy** | OpenShell's policy |
| Who the caller is | OpenShell lets a sandbox in or not. Projects with different limits would need a login each, or a container each | not needed: what gets through is allowed | not needed |
| To build | a proxy with a list, a dispatcher, forwarders | the router and the name server, both small; lab/054 has a first form of each | a relay |
| Weak point | programs that ignore proxies | **one for all sandboxes** | every program must be told |

```mermaid
flowchart LR
  a["agent sandbox<br/>psql db.a.example"] --> sup["supervisor<br/>policy: db.a.example:5432"]
  sup -- "name?" --> ns["name server<br/>db.a.example = 10.200.0.7"]
  sup -- "CONNECT 10.200.0.7:5432,<br/>with the gateway's login" --> rt["router<br/>10.200.0.7 = VPN A, db.a.example"]
  rt -- "CONNECT db.a.example:5432" --> va["VPN container A"]
  rt --> vb["VPN container B"]
  rt -- "other addresses" --> net(("internet"))
  va --> pa(("network A"))
  vb --> pb(("network B"))
```

**Why way 2 fits** (inference, medium):

- OpenShell does the same trick itself: it hands the sandbox placeholder addresses for names ([os-rules]).
- A policy's exact host may have a private address ([os-schema]), so the made-up ones are accepted. For a whole domain (`*.a.example`) the rule also needs `allowed_ips: [10.200.0.0/16]`.
- The router is on no VPN. Sandboxes reach neither it nor the VPN containers directly, as no policy names them. Its login is OpenShell's own setting (`proxy_auth_file`) and only keeps out others on the host.

**What it costs:**

- **It is in the way of all traffic that OpenShell sends out itself**, GitHub's and the models' too, and when it is down all that stops. Naming those hosts in the driver's `no_proxy` should take them out of its way (untested, as [13](13-container-layout.md#where-the-diagram-differs-from-what-was-found) says). Where no project has a VPN, leave it out.
- The gateway's settings are read at its start, so the router and name server must be there from the start, not with the first VPN. VPNs then come and go without a restart of the gateway.
- Our supervisor image with the name server's address, one line, as in lab/054.

**Same names.** Two VPNs that both declare `git.internal`: refuse the second with a message, until somebody needs it.

**Without the router**, if it is one exception too many: one VPN for the gateway; or one container with all VPN clients, which works as long as their addresses do not overlap, but is then machine level, against decision 2.

## The container

| Point | Proposal |
|---|---|
| Content | the VPN client with `NET_ADMIN` and `/dev/net/tun`, started as all trusted containers ([15](15-levels.md#levels)), and a `CONNECT` proxy that resolves names in that VPN |
| Which one a session gets | by the credential. **The project's settings become a list of hosts for its policy.** NetBird's `groups` (NB-03) and AnyConnect's `routes` and `domains` (AC-10, AC-11), today the project's, move to the credential: they say what the container reaches, OpenShell says which project gets how much of it |
| AnyConnect | logs in itself, as a trusted container may hold the password. One login serves all sessions; it logs out when the container ends (AC-16) |
| NetBird | one peer for the container, not one for each run: NB-02 and NB-05 change. Access rules at NetBird then cannot tell runs apart |
| The tunnel drops | connections fail. No other way is tried: the router knows only this container for the name |
| Reach | declared hosts, or domains by pattern. UDP and ping not |

**Until ASM-108 is shown,** lab/054's way stands for **one** VPN for the gateway (ASM-82).

**Confidence:** high on the limits of way 1, medium on way 2: its base was tested with one network, the made-up addresses never.
