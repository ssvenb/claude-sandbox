# Requirements of `plugins/vpn`

What the vpn plugin shall do. What holds of more than one component is in [the root's requirements](../../../spec/REQUIREMENTS.md).

It lets the agent reach chosen hosts of private networks. The VPN's client runs in a [sidecar](../../../src/services/sessions/spec/REQUIREMENTS.md#sidecars) for the gateway, and the agent gets
[program routes](../../../src/services/gateway/spec/REQUIREMENTS.md#program-routes) through it.

## Services

- **VPN-02** When a run starts, the vpn plugin shall start for each entry of the project's setting `services` one sidecar for the gateway with the entry's client, so that each run is a client of its own.
- **VPN-08** The vpn plugin shall declare the types of authentications `netbird-setup-key` and `anyconnect-password`, and take in an entry of `services`:

| Field | Is |
|---|---|
| `type` | `netbird` or `anyconnect` |
| `hosts` | what the agent may reach: a list of `HOST:PORT`, each one name or address and one TCP port |
| `auth` | for `netbird` a `netbird-setup-key`: `key`, a reusable setup key for ephemeral peers, and, optional, `managementUrl`; for `anyconnect` an `anyconnect-password`: `username` and `password` |
| `hostname` | `netbird`: the peer's name; `sandbox-<RUN_ID>` |
| `server` | `anyconnect`: the VPN server, a host name with or without a port |

- **VPN-09** The vpn plugin shall declare a program route (GATE-10) for each of an entry's `hosts` and for nothing else: no network as a whole, no UDP and no ping.
- **VPN-10** The sidecar shall resolve a host's name by the VPN's own name servers and connect to it through the VPN alone, never by its outbound network.
- **VPN-11** While its VPN is not connected, the sidecar shall take no connection at its port, and try every 10 s to connect.
- **VPN-12** The vpn plugin shall brief the agent on the hosts and ports that it reaches through a VPN, and that only TCP goes there.

## NetBird

- **NB-02** The NetBird client shall enrol in the mesh with the entry's setup key, as a peer named by `hostname`.
- **NB-05** When its sidecar gets SIGTERM, the NetBird client shall remove its peer from the mesh.

## AnyConnect

- **AC-03** The AnyConnect client shall log in to `server` with the entry's username and password alone, and only where the sandbox trusts the server's certificate (STK-16); if the server asks for anything more, such as a second factor, then the client shall fail, naming it.
- **AC-16** When its sidecar gets SIGTERM, the AnyConnect client shall log its session out at the server.
