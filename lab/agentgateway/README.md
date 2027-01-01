# The stand of 077 to 086

Not an experiment: what these ten share. They ask one question of the user's (2027-01-01): can **agentgateway** be the one policy point of the design with containers on three levels ([15-levels](../../research/existing-projects/findings/15-levels.md#the-decisions)), in OpenShell's place?

- **Gateway:** agentgateway v1.9.0, the newest release on 2027-01-01 (published 2026-12-30), image `cr.agentgateway.dev/agentgateway@sha256:0901adf21d6f3826ecefb63724e1501704815eb7e60fd09e9382200624f10673`, commit `c6589dd8`. It runs as it is, with a `config.yaml` from a mounted directory.
- **Sessions:** plain containers ([Dockerfile.session](Dockerfile.session): Node 22, git, gh, psql 17, ssh, Claude Code 2.1.358), uid 1000, no capabilities, each on an isolated network of its own with the gateway as `.2` and itself as `.10`. Debian's packages are not pinned; the base image is by tag.
- **Services:** [svc.py](svc.py) says what it saw; [wsc.js](wsc.js) is a WebSocket client.
- **[stand.sh](stand.sh)** makes and removes all of it. Each experiment has names and subnets of its own (`10.<number>.x.0/24`), so that they run beside each other: seven of them together took 98 s, the time of the longest, 085. `KEEP=1 ./run.sh` leaves one standing.
- **Where it ran:** Docker 29.10.2 in a Sysbox sandbox, kernel 6.8.0. Not a real host: Docker's firewall rules ran in that sandbox's namespace.
- The criteria are the task's, set before the runs. These READMEs were written after the first runs, not before.

**What every gateway of ours would need besides its rules** (found in 079 and 085):

| Setting | Why |
|---|---|
| `--sysctl net.ipv4.ip_forward=0` on its container | Docker turns forwarding on; a session with root and `NET_ADMIN` then sends packets through the gateway's container past every rule |
| `AGENTGATEWAY_DYNAMIC_BACKEND_BLOCKED_CIDRS` with the private ranges | Else "open internet" includes our own services and the other sessions |
| `statsAddr`, `readinessAddr` on loopback | Else every session reads the gateway's metrics |
| `normalize` with four rules | Else `/sessions/a/../b` passes as a's |
| `connectionMinTerminationDeadline` | Else a stop cuts WebSockets and tunnels at once |
