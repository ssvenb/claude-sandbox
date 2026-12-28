# VPN services

Connects the container to private networks. It runs where the project's file lists a service, at most one of each type:

```json
{"plugins": {"vpn": {"services": [
  {"type": "netbird", "auth": "mesh", "groups": ["sandboxes"]},
  {"type": "anyconnect", "auth": "campus", "server": "vpn.example.edu", "routes": ["10.1.0.0/16"], "domains": ["example.edu"]}]}}}
```

| Type | How it connects | Its authentication |
|---|---|---|
| `netbird` | the container is a peer of its own in the mesh, in the `groups` named, with a single-use key that is minted for the run (`keyExpiry`, `hostname`); the peer is deleted when the run ends | `netbird-pat`, which never enters the container; or a `netbird-setup-key` |
| `anyconnect` | this machine logs in (`openconnect`) and hands the container the session; only the networks that the server declares and your `routes` go through the VPN, and only those `domains` are resolved there | `anyconnect-password` |

A service that fails to connect leaves the others connected.

**Security.** Give a mesh peer groups whose policies allow no more than the agent should reach. **An AnyConnect session's cookie enters the container**: the agent can reuse it, there or elsewhere, for as long as the server keeps the session valid, which may be
beyond the run, where this machine could not log it out, and beyond 24 hours. List one only for a VPN that you would let the agent use in your name.
