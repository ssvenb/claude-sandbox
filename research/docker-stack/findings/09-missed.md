**Feasibility:** no assumptions

# 9. Problems the first read missed

Each is detailed on the page linked. Confidence high unless said otherwise.

1. **The run's pid crosses as a JSON number.** `open_run` hands the run's pid, and every service
   checks `/proc/<pid>/stat` for liveness (SVC-34, SVC-37; `server/__init__.py:164-173`). PID
   namespaces must be shared: free in A′, `pid: service:…` or `pid: host` everywhere in B.
   ([2](02-same-paths.md#pids), [E1](../experiments/e1-peercred.md))
2. **`/proc`-based kill and sweep** (SVC-42, POLL-36; `jobs.py:76-117`) need the same shared PID
   view as item 1. ([1](01-systemd.md))
3. **The checkout must be at its host path**, because vs-code mounts `plugins/vs-code` into its
   container (`vscode.py:99`). The code therefore cannot simply be baked into the image.
   ([2](02-same-paths.md))
4. **`/tmp` must be shared** (or `TMPDIR` set under a mounted path): the web UI's plugin servers'
   socket dirs are mounted into the VS Code container. ([2](02-same-paths.md))
5. **`auth.json` may name secret files anywhere in `$HOME`**, which makes a closed mount list
   brittle. ([2](02-same-paths.md), decision D3)
6. **The `.venv` cannot be shared** between host and container (interpreter paths).
   ([6](06-host-programs.md))
7. **`runs.command()` embeds `sys.executable`**, so a host run.sh cannot hand its argv to a
   container daemon. ([7.4](07-redesign.md))
8. **The hostname** feeds the gcp-vm broker's VM label (VM-83). Host networking keeps it, a
   bridge does not. ([E5](../experiments/e5-hostname.md))
9. **`oauth2-proxy` and the `claude` CLI** are host programs today (WEB-16, WEB-72), and
   `openconnect` runs on the host (AC-17). All three must go into the image.
   ([6](06-host-programs.md))
10. **`/dev/net/tun` and `/dev/kvm` are only stat-ed** by plugins to decide (VPN-06, VIRT-05).
    Inside a container they show the container's `/dev`. ([2](02-same-paths.md))
11. **An image update ends every session in A′** (a container re-creation), unlike a code update.
    Today no update ends a session (WEB-36). Mitigation: keep the image's inputs few and
    separate (deps only), and warn before an update that ends sessions. ([7.1](07-redesign.md))
12. **The broker cannot create the services container** (no host network, no restart policy).
    Root's unit (S1) or new L1 ops (S2). ([4](04-who-starts.md))
13. **The security gain is nil if all of `$HOME` is mounted.** The containers run as the user
    with the user's files, as the host side does today. The gains are operational: fewer host
    prerequisites, no user systemd and no lingering. This should be said plainly, so that the move
    is not mistaken for a security boundary. (Inference; decision D1.)
14. **userns-remap is incompatible with host networking**, so the services container needs
    `--userns host`. ([3](03-uid-broker.md), [5](05-networking.md))
