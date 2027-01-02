# Architecture of `plugins/vpn`

What it must do: [REQUIREMENTS.md](REQUIREMENTS.md), [SECURITY.md](SECURITY.md). How the components stand together: [the root's](../../../spec/ARCHITECTURE.md#layers).

## VPN services

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart LR
  subgraph host["host side"]
    nb["netbird.py:<br/>mints a setup key"]
    ac["anyconnect.py:<br/>openconnect --authenticate"]
  end
  cred["/run/credentials"]
  subgraph container["agent's container"]
    nbc["NetBird"]
    acc["openconnect:<br/>the split networks alone"]
  end
  nb -- "key" --> cred
  ac -- "session cookie" --> cred
  cred --> nbc
  cred --> acc
```
