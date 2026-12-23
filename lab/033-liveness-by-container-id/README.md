---
tests: [ASM-33]
verdict: confirmed
---

# 033: a service learns a run's end by its container's id, with no pid

## Assumption

> A service in its container, handed a run's container id in place of a pid, notices within 10 s that the run's container has ended (through the broker's `sandbox.inspect`, polled, or a connection the run holds open), and takes back after its own restart only the runs whose container still runs.

Source: [ASM-33](../../research/assumptions.md), page
[research/compose-stack/findings/04-processes.md](../../research/compose-stack/findings/04-processes.md)
(`open_run`'s pid replaced by the run container's id; SVC-34, SVC-37).

## Hypothesis

A service container (uid 1000, `--cap-drop ALL`) that holds its runs by container id learns of a run
container's end within 10 s by either way: (a) polling Docker's `GET /containers/{id}/json` every 2 s
or 5 s, (b) the end of a TCP connection that the run's container opens to it over the run's isolated
network and holds. That holds whether the run container is killed (`docker kill`), stopped
(`docker stop`) or removed (`docker rm -f`). Re-created while one of three runs ends, the new service
takes back the two that still run and forgets the ended one. It fails if any way misses an end, or
takes more than 10 s, or if the take-back keeps an ended run or drops a running one.

## Criteria

- Confirmed: every end is seen by both ways within 10 s, and after the re-creation the state holds
  exactly the running runs, whose held connections come back.
- Refuted: an end is missed or seen after more than 10 s, or the take-back is wrong.
- Inconclusive: the stand-in cannot run it.

## Timebox

25 minutes. Used: about 20.

## Setup and versions

- This sandbox: Docker 29.10.2 in a Sysbox user namespace, kernel 6.8.0-136-generic. The stand-in
  host is a privileged `docker:29-dind` container (pinned in [stand.sh](stand.sh); [Dockerfile](Dockerfile)
  adds nft, python3, setpriv, iproute2) with its own dockerd 29.10.2 (iptables backend). Its inner
  containers use `python:3.12-alpine` (pinned digest).
- [service.py](service.py): the service stand-in, uid 1000 with the stand-in's docker group,
  `--cap-drop ALL`, on the isolated internal network `st033-run`. Runs are handed to it as
  `id name` lines in `/state/new`. It keeps them in `/state/runs.json`, a directory that outlives its container,
  as the sandbox service's state does. **The broker is stood in for by the Docker socket itself**:
  (a) calls `GET /v1.41/containers/<id>/json` directly, which is what the broker's `sandbox.inspect`
  would answer, without its owner checks.
- [runner.py](runner.py): the run's container (uid 1000, `--cap-drop ALL`, same network). It connects to
  `svc:9000`, says its container id (its hostname), and holds the connection, reconnecting if it drops.
- [scenario.py](scenario.py): phase 1 starts three runs and ends them by `docker kill`, `docker stop -t 2`
  and `docker rm -f`. Phase 2 starts three more, removes the service container (`docker rm -f`, as
  compose's re-create does), kills one run while no service runs, and starts a new service.
  It runs with a poll interval of 2 s, then 5 s.

## How to run

`./run.sh` (about 1 minute; needs Docker that runs `--privileged`). Writes [results/run.log](results/run.log).

## Results

Raw: [results/run.log](results/run.log). Detection latency, in seconds after the command that ended the run:

| End | Held connection | Poll every 2 s | Poll every 5 s |
|---|---|---|---|
| `docker kill` | 0.03 / 0.03 | 1.52 | 2.58 |
| `docker stop -t 2` (PID 1 ignores SIGTERM, killed at 2 s) | 2.05 / 2.04 | 3.22 | 2.27 |
| `docker rm -f` | 0.03 / 0.03 | 0.86 | 4.95 |

(Held connection: the 2 s run / the 5 s run.) Each held connection was made once ("HELD lines per run
(1 = no reconnect)"), so no end was a spurious drop. The poll reports `exited` for a killed or
stopped container and `gone` (404) for a removed one.

After the re-creation (2 s run; the 5 s run is the same):

```text
   1797789304.378 FORGOTTEN r-kill d7d1da3a2cc8 exited
   1797789304.379 FORGOTTEN r-stop daf338dec839 exited
   1797789304.379 FORGOTTEN r-rmf 02d7bc4f9f67 gone
   1797789304.379 TAKEN_BACK r-a 142f02e9f87a
   1797789304.380 TAKEN_BACK r-b 4b35758c30b9
   1797789304.380 FORGOTTEN r-gone 8775c70d9618 exited
  state after take-back: {'r-a': '142f02e9f87a', 'r-b': '4b35758c30b9'}
  containers: svc=running r-gone=exited r-b=running r-a=running r-stop=exited r-kill=exited
```

`r-gone` was killed while no service ran. The new service forgets it, takes back `r-a` and `r-b`, and
their held connections come back about 1 s later (`HELD` lines in the raw log).

**A pitfall met on the way** (observation): a first version of runner.py kept the 3 s timeout of
`socket.create_connection` on the held socket, so every idle connection dropped after 3 s and showed
as a false end. A held connection must have no read timeout, or a keepalive.

## Verdict

**Confirmed** in the stand-in. Both ways see every end well within 10 s: the held connection within
0.03 s of a kill or removal, and at the moment of the kill for `docker stop`. The poll sees each end
within one interval plus about 0.1 s. After its re-creation the service takes back exactly the runs
whose container still runs.

## Limits

- The broker's `sandbox.inspect` was not used. The Docker API was called directly, so the broker's
  own latency (a fork per request, about 0.1 s in lab/002) is not counted. It is small against 10 s.
- One host, one kernel. A held connection's end is the kernel closing the dead process's socket
  (FIN). It does not cover a run container that hangs without dying (`docker pause`, a stuck
  process): the poll sees `paused`, and the connection sees nothing.
- Only the iptables backend and Engine 29.10.2. The detection does not depend on the firewall.

## Implications

- `open_run` can take the run container's id in place of its pid. The **held connection** is the
  faster and cheaper way (no broker call per run per interval). The **poll** through
  `sandbox.inspect` is still needed at start (take-back, SVC-37) and as a fallback for a hung
  container. A 5 s poll meets the 10 s bound.
- The held connection needs no read timeout. It reconnects by itself after the service's
  re-creation (about 1 s here), which matches the re-attachment ASM-32 asks for.
