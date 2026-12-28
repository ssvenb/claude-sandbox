# Requirements of `plugins/vpn`

What `plugins/vpn` shall do. What holds of more than one component is in [the root's requirements](../../../spec/REQUIREMENTS.md).

## Plugins

### vpn

The vpn plugin connects the run's container to private networks through VPN services. Each service is one
entry of the project's `.plugins["vpn"].services`, whose `type` says which service it is: `netbird`
([NetBird](#netbird)) or `anyconnect` ([AnyConnect](#anyconnect)). An entry's other settings depend on its
type: a NetBird service's `auth`, `groups`, `keyExpiry` and `hostname`; an AnyConnect service's `auth`,
`server`, `routes` and `domains`. A project may list both services at once, one of each type:

```json
{"plugins": {"vpn": {"services": [
  {"type": "netbird", "auth": "mesh", "groups": ["sandboxes"]},
  {"type": "anyconnect", "auth": "thm", "server": "vpn.thm.de",
   "routes": ["10.0.0.0/8"], "domains": ["thm.de"]}]}}}
```

The vpn plugin replaces the netbird plugin. A project file's `.plugins["netbird"]` is neither read nor
migrated: its settings move by hand into a NetBird service of `.plugins["vpn"].services`.

- **VPN-01** The vpn plugin shall be available for any agent, and run where the project file's `.plugins["vpn"].services` lists one or more services (PLG-04).
- **VPN-02** Where the vpn plugin runs, it shall connect the container to each service of `.plugins["vpn"].services`, each on its own, so that a service that fails to connect (NB-12, AC-14) leaves the others connected.
- **VPN-03** If an entry of `.plugins["vpn"].services` has a `type` other than `netbird` or `anyconnect`, or the same `type` as an earlier entry, then the vpn plugin shall stop the run with an error message naming the entry and its `type`.
- **VPN-04** If a service's `auth` names no authentication of the authentication file, or one of a type its service does not take (a NetBird service: `netbird-pat` or `netbird-setup-key`; an AnyConnect service: `anyconnect-password`), then the vpn plugin shall stop the run with an error message naming the service's `type` and the authentication.
- **VPN-08** The vpn plugin shall declare these authentication types (AUTH-12), which a service's `auth` (`.plugins["vpn"].services`) names:

| Type | Named by | Fields |
|------|----------|--------|
| `netbird-pat` | a NetBird service (NB-03) | `key` (a secret): a personal access token (of a service user that may manage setup keys and peers), which stays on the host; optional `managementUrl` (a self-hosted server, serving the REST API under `/api` too) |
| `netbird-setup-key` | a NetBird service | `key` (a secret); optional `managementUrl` (a self-hosted server). The plugin refuses it (NB-06): it would enter the container whole (SEC-09) |
| `anyconnect-password` | an AnyConnect service (AC-03) | `username`, `password` (a secret): the login to the VPN server (THM's: the THM username and network password), which stays on the host (AC-04) |

- **VPN-05** Where the vpn plugin runs, it shall add `NET_ADMIN` and `/dev/net/tun` to the container.
- **VPN-06** If the vpn plugin runs and the runtime port answers that the host has no `/dev/net/tun` (the feature `tun`, RTM-05), then the vpn plugin shall stop the run with an error message naming `/dev/net/tun`.
- **VPN-07** The vpn plugin shall take its services from `.plugins["vpn"].services` alone, enabling none from a project file's `.plugins["netbird"]` and writing nothing of it to `.plugins["vpn"]`.

#### NetBird

A NetBird service (`"type": "netbird"`) enrols the container in a NetBird mesh as a peer of its own.

- **NB-02** Where a NetBird service is listed, the vpn plugin shall install the NetBird client and enrol the container as its own peer, named by the service's `hostname` (default `sandbox-<RUN_ID>`).
- **NB-03** Where a NetBird service uses a `netbird-pat` authentication, the host shall mint a single-use, ephemeral setup key for each run, expiring after the service's `keyExpiry` seconds (default 600) and joining only the service's `groups`.
- **NB-08** If a NetBird service uses a `netbird-pat` authentication and its `groups` is not a list of one or more group names or IDs, then the vpn plugin shall stop the run with an error message naming the NetBird service's `groups`.
- **NB-09** If a NetBird service uses a `netbird-pat` authentication and its `keyExpiry` is not a whole number from 60 to 86400, then the vpn plugin shall stop the run with an error message naming the NetBird service's `keyExpiry`.
- **NB-10** If the management server, asked with a NetBird service's `netbird-pat`, does not list its groups, has none of a name or ID in `groups`, or creates no setup key, then the vpn plugin shall stop the run with an error message naming the server and what failed.
- **NB-04** Where a NetBird service uses a `netbird-pat` authentication, the PAT shall never enter the container.
- **NB-11** Where a NetBird service uses a `netbird-pat` authentication, the host shall send the PAT to the management server's REST API (`<managementUrl>/api`, NetBird Cloud's by default) alone, following no redirect.
- **NB-05** When a run with a NetBird service using a `netbird-pat` authentication ends, fails or is interrupted (SIGINT, SIGTERM, SIGHUP), the host shall delete the run's setup key and every peer of the run's peer name (NB-02), and, where one of those deletions fails, warn naming it and go on with the next, failing nothing.

  Note: the teardown is a Python exit hook in the run's own process, the only one that holds the PAT (NB-04), so like
  every such hook it does not run where that process is killed with SIGKILL (PLG-20's note). What is left then is bounded: the setup key is single-use and expires after
  `keyExpiry` seconds (NB-03), and the peer is ephemeral, which NetBird removes once it is offline.
- **NB-06** If a NetBird service's `auth` names a `netbird-setup-key` authentication, then the vpn plugin shall stop the run with an error message saying that a setup key the user made would enter the container (SEC-09) and to use a `netbird-pat`.
- **NB-14** The vpn plugin shall hand the container the run's NetBird setup key (NB-03) only in a file of its own in `/run/credentials`, mounted read-only (SEC-10), never in a variable.
- **NB-12** If the container fails to enrol as a NetBird peer, then the vpn plugin shall go on with the run without the mesh and brief the agent that the mesh's hosts are not reachable.
- **NB-13** When the container has enrolled as a NetBird peer, the vpn plugin shall brief the agent on its peer name and that the mesh's hosts are reachable by their NetBird names as far as NetBird's access policies allow.

#### AnyConnect

An AnyConnect service (`"type": "anyconnect"`) connects the container to a Cisco AnyConnect server that
takes a username and password, such as THM's (`vpn.thm.de`, with the THM username and network password).
The host logs in; the container gets only the session's cookie, and routes only the server's internal
networks and the service's own through the VPN, even where the server pushes a full tunnel. The cookie
may stay valid beyond 24 hours, a deliberate exception to SEC-10 that the user accepts (SEC-79, SEC-80).

- **AC-01** Where an AnyConnect service is listed, the vpn plugin shall connect the container to the service's `server` with the AnyConnect protocol, on the session of the host's login (AC-03).
- **AC-02** If an AnyConnect service's `server` is not a host name, optionally with a `:port`, or an `https://` URL, then the vpn plugin shall stop the run with an error message naming the AnyConnect service's `server`.
- **AC-17** If an AnyConnect service is listed and the host has no `openconnect`, then the vpn plugin shall stop the run with an error message naming `openconnect`.
- **AC-03** Where an AnyConnect service is listed, the host shall log in to the service's `server`, before the run's container starts, with the `username` and `password` of the service's `anyconnect-password` authentication, verifying the server's certificate against the host's trust store.
- **AC-04** Where an AnyConnect service is listed, its authentication's `username` and `password` shall never enter the container.
- **AC-05** Where an AnyConnect service is listed, the host shall send its authentication's `password` to the service's `server` alone, and put it on no command line.
- **AC-06** If the server asks, during the host's login, for anything but the username and password (a second factor, a choice of group, a client certificate), then the vpn plugin shall stop the run with an error message naming the server and saying that an AnyConnect service logs in with a username and password alone.
- **AC-07** If the host's login fails (the server not reached, its certificate not trusted, the username or password refused), then the vpn plugin shall stop the run with an error message naming the server and what failed.
- **AC-08** The vpn plugin shall hand the container of the host's login only the session's cookie, the server's host and the server certificate's fingerprint, in a file of its own in `/run/credentials`, mounted read-only (SEC-79), never in a variable.
- **AC-09** Where an AnyConnect service is listed, the vpn plugin shall connect the container only to a server whose certificate has the fingerprint the host handed over (AC-08).
- **AC-10** While an AnyConnect service is connected, the vpn plugin shall route through its tunnel only the networks the server declares split-include, other than a default route, and the networks of the service's `routes`, and send all other traffic (the agent's API, GitHub, package downloads) by the container's own default route, even where the server pushes a full tunnel.
- **AC-11** While an AnyConnect service is connected, the vpn plugin shall resolve through the server's DNS servers only the names in the domains the server declares split-DNS and in the service's `domains` (each with its subdomains), and every other name as the container does without the service.
- **AC-12** If an AnyConnect service's `routes` holds an entry that is not an IPv4 or IPv6 network in CIDR notation or that is a default route (prefix length 0), or its `domains` holds an entry that is not a domain name, then the vpn plugin shall stop the run with an error message naming the entry and the setting.
- **AC-13** If the server declares no split-include network other than a default route and the service's `routes` is empty, then the vpn plugin shall disconnect the service, having routed nothing through it, and stop the run before the agent starts with an error message saying that the server pushes a full tunnel and naming the AnyConnect service's `routes`.
- **AC-14** If the container fails to connect to the server on the session of the host's login, then the vpn plugin shall go on with the run without the service and brief the agent that the networks and domains it would route (AC-10, AC-11) are not reachable.
- **AC-15** When the container has connected to the server with routes to take (AC-10), the vpn plugin shall brief the agent on the server, the networks and domains routed through the VPN, and that all other traffic leaves outside the VPN.
- **AC-16** When a run with an AnyConnect service ends, fails or is interrupted (SIGINT, SIGTERM, SIGHUP), the host shall log the run's session out on the server, so that its cookie stops working, and, where the logout fails, warn naming the server and go on, failing nothing.

  Note: like NB-05's teardown, the logout is a Python exit hook in the run's own process, so it does not run where
  that process is killed with SIGKILL (PLG-20's note). Unlike NetBird's setup key, what is left then is not bounded by
  the sandbox: the cookie works until the server ends the session itself, which may be after 24 hours (SEC-79, SEC-80).
