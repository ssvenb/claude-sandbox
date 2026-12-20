**Feasibility:** no assumptions

# 8. Blast radius

The full list of rule and requirement IDs, tests and CI steps is on its own page:
[affected-ids.md](../affected-ids.md).

Summary (A′, the recommended shape):

- **ARCHITECTURE.md**: rules 15, 17, 31 and 33 are reworded. Rule 34 gains "at the same path".
  Rule 28 changes only if the broker gets `host.*` ops (S2). The "Host processes" and "service
  interface" diagrams are redrawn.
- **Requirements**: about 55 IDs change in substance (systemd units and scopes, lingering,
  installers, the environment file's `PATH`, the web UI's update, run.sh's argv and environment).
  About 95 more need a wording check ("on the host", "its unit") or a new clause ("mounted at the
  same path", "host networking"). New IDs are needed for root's unit or the broker's ops, the host
  image, and the warning before an update that ends sessions.
- **Tests**: the installer and unit acceptance tests are rewritten. The SVC-38 tests change from
  "a systemd scope" to "a process group". The update and restart tests move from systemctl to the
  supervisor. The spec models whose requirements change go stale.
- **CI**: the install job gains the host image and root's unit. The broker check stays.
