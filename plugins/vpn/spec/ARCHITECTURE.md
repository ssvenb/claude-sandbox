# Architecture of `plugins/vpn`

How `plugins/vpn` is built. How the components stand together, and the rules, are in [the root's](../../../spec/ARCHITECTURE.md).

## Feature mechanics

| Feature | Where |
|---|---|
| VPN services (NetBird, AnyConnect) | `plugins/vpn`: the host mints NetBird's setup key and logs in to AnyConnect (`openconnect --authenticate`), handing the container a key or a cookie in `/run/credentials`; the container's `openconnect` routes only the split networks |
