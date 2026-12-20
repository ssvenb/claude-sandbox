---
tests: [ASM-32]
verdict: confirmed
---

# 032: a run's container outlives compose re-creating the sandbox service, which takes the run back

## Assumption

> A run's container (holder and run process) that the sandbox service's container created through the broker keeps running, and its session keeps its output, when compose re-creates the sandbox service's container, and the new sandbox service takes the run back (SVC-37) and connects itself to the run's networks again before it serves the run.

Source: [ASM-32](../../research/assumptions.md), page
[research/compose-stack/findings/04-processes.md](../../research/compose-stack/findings/04-processes.md).

## Hypothesis

A compose project whose `sandbox` service creates run R1's isolated internal network `cs-R1` and run
container `run-R1` (a holder serving `DIR/sock` and writing `DIR/out`, with `DIR` at the same path in
both containers) keeps `run-R1` running when `docker compose up -d --force-recreate sandbox` runs:
same container id, same start time, same pid, and no lost line in `DIR/out`. The new `sandbox`
container finds R1 by its label, connects itself to `cs-R1` again, reaches the holder through
`DIR/sock`, and only then serves R1 on `cs-R1`. The run then reaches the new service there.

It fails if `run-R1` is stopped or re-created, if `cs-R1` goes away, if `DIR/out` loses lines, or if
the new service serves R1 before it is on `cs-R1`, or never.

## Criteria

- Confirmed: all of the above hold, and the new generation's answers appear in `DIR/out`.
- Refuted: compose stops or removes the run container or its network, or the take-back fails.
- Inconclusive: compose or the stand-in cannot run.

## Timebox

25 minutes. Used: about 15.

## Setup and versions

- The stand-in host: a privileged `docker:29-dind@sha256:2e5afaf0…` (Engine 29.10.2, Docker Compose
  v5.8.1 as shipped in the image, iptables backend) with nft, iproute2 and python3 added
  ([Dockerfile](Dockerfile), [stand.sh](stand.sh)). It runs nested in this sandbox (Sysbox, kernel 6.8.0).
- [compose.yml](compose.yml): one service `sandbox` (`python:3.12-alpine@sha256:3ed2b2d6…`, code
  mounted from this directory) on an isolated `drv-sandbox` network, with `/srv/sessions` mounted at the
  same path. **The Docker socket stands in for the broker**: the service creates the run's network and
  container through Docker's Engine API at `/v1.41`, with the bodies a `network.create` / `stack.run`
  op would build (labels, isolated internal network, same-path bind). The run objects are not in the
  compose file. The service runs as root in its container, because it holds the Docker socket. The real
  design runs it as the uid behind the broker's checks (lab/002).
- [sandbox.py](sandbox.py): at start, it lists containers labelled `lab032.kind=run`. For each that
  runs, it connects itself to `cs-<run>` (alias `sandbox`), asks the holder on `DIR/sock`, then binds
  its listener to its `cs-<run>` address. With no run, it creates R1.
- [holder.py](holder.py): the run container's holder stand-in. It serves `DIR/sock` and once a second
  appends to `DIR/out` what `sandbox:9000` on `cs-R1` answered.

## How to run

`./run.sh` (needs Docker that can run `--privileged`; about 1 minute; writes [results/run.log](results/run.log)).

## Results

Raw: [results/run.log](results/run.log).

```text
=== 1. before: compose up, the service started run R1
  sandbox container: be52f3cb4bbf Up 8 seconds
  run container    : c52a80970743 running=true started=2026-12-20T17:57:17.929801744Z pid=884
  network cs-R1    : cs-R1 internal=true map[com.docker.network.bridge.gateway_mode_ipv4:isolated] members=st032-sandbox-1,run-R1,
=== 2. docker compose up -d --force-recreate sandbox (at 1797789445.976154492)
   Container st032-sandbox-1 Recreate / Recreated / Starting / Started
=== 3. after
  sandbox container: 0258743b7bc9 Up 8 seconds
  run container    : c52a80970743 running=true started=2026-12-20T17:57:17.929801744Z pid=884
  network cs-R1    : cs-R1 internal=true map[...isolated] members=st032-sandbox-1,run-R1,
  new sandbox's log:
    1797789446.978 sandbox[0258743b7bc9] started
    1797789446.980 sandbox[0258743b7bc9] found run R1 (container c52a80970743, Up 9 seconds)
    1797789447.117 sandbox[0258743b7bc9] connect to cs-R1: 200 ok
    1797789447.117 sandbox[0258743b7bc9] holder of R1 via DIR/sock: holder R1 pid 66: 6 lines written
    1797789447.118 sandbox[0258743b7bc9] serving run R1 on cs-R1 at 10.32.1.2:9000
  DIR/out around the re-creation:
    1797789445.986 tick 6 sandbox be52f3cb4bbf serves R1
    1797789449.488 tick 7 sandbox 0258743b7bc9 serves R1
  lines in DIR/out: 12, gaps in tick numbers: 0
```

Observations:

- The run container has the same id, start time and pid before and after. `cs-R1` stays, and its
  members are the new `sandbox` container and `run-R1`. Compose re-created only its own container
  (new id `0258743b7bc9`).
- The new service was taken back in this order: found by label 2 ms after its start, connected to
  `cs-R1` at +0.14 s, then the holder checked through `DIR/sock` (it had written 6 lines meanwhile),
  then serving at +0.14 s. Its listener binds to its `cs-R1` address, so it cannot serve there before
  it is connected.
- `DIR/out` lost no line (ticks 1..12, no gap). Ticks 6 and 7 are 3.5 s apart, not 1 s. The holder's
  loop blocks on resolving the name `sandbox` while no container holds that alias. That is the
  stand-in holder's own probe, not lost output.

## Verdict

**Confirmed** in a nested stand-in host with Engine 29.10.2 and Compose v5.8.1.

## Limits

- The broker is stood in for by the raw Docker socket. The broker's real `network.connect` matrix and
  `stack.run` checks are not exercised.
- The holder and sandbox service are stand-ins, not `holder.py` or the sandbox daemon of the product.
  The take-back protocol here (label scan, reconnect, `DIR/sock` check, then serve) is the order
  ASM-32 asks for, not the product's code.
- One run, one network. A real service reconnects to three networks per run (`hooks`, `box`, `sib`)
  and to several runs. The cost per connect is ASM-31's.
- Nested stand-in, not a real host. Only `--force-recreate` was tried, not an image change of the
  service (which re-creates the same way) or `compose down` (which would leave run containers too,
  since compose does not own them, but was not run).

## Implications

- Run objects made outside the compose file (by the broker) are left alone by compose's re-creation
  of a service. Compose detaches only the old container from `cs-R1`, and the network survives,
  because the run container is still on it.
- The new service must reconnect itself, as the design says. Docker does not carry the old
  container's run-network memberships over to the re-created one. The window in which the run cannot
  reach its service was ~3.5 s here, mostly the holder's DNS wait. Run-side clients should retry.
- The alias (`sandbox`) on the run network moves with the reconnection, so a run can address its
  service by name across re-creations.
