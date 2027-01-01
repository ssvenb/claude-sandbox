---
tests: [ASM-72]
verdict: confirmed
---

# 052: sandboxes back with their files after a planned restart and after a kill

## Assumption

> With the stock Docker driver and `supervisor_network_mode = "bridge"`, in 3 of 3 tries each: (1) three sandboxes are stopped with `StopSandbox`, the gateway's container is replaced by a new one on the same state, `StartSandbox` is called for each, and all are `Ready` with a file written before in their workspace; (2) the gateway is killed with SIGKILL while three sandboxes run and started again, and each, stopped and started where it is in `Error`, is `Ready` with its file. Refuted if a sandbox does not come back or loses the file.

Source: [ASM-72](../../research/assumptions.md), page [research/existing-projects/findings/09-restarts.md](../../research/existing-projects/findings/09-restarts.md).

## Hypothesis

(1) A sandbox stopped by us stays `Stopped` over a new gateway and starts again with its file. (2) After SIGKILL of the gateway the sandboxes end in `Error` (#4910), and stop and start repairs each. It fails if one does not become `Ready` or its file is gone.

## Criteria

- **Confirmed:** 9 of 9 sandboxes (3 in each of 3 tries) are `Ready` with their file, in both parts.
- **Refuted:** one sandbox does not come back or has lost its file.
- **Inconclusive:** neither could be shown here.

## Timebox

60 minutes. Used: about 20.

## Setup and versions

OpenShell v0.1.15 as in [050](../050-open-internet-proxy/README.md#setup-and-versions), in [the machine](../openshell-vm/README.md) (KVM). The gateway is a container, with the driver as its child
process; its state is a directory of the host. Files are written to `/sandbox/keep` and `/tmp/keep` before each try. `persist_workspace` is off, its default: the files lie in the container's own layer.

## How to run

`TRIES=3 ./run.sh`.

## Results

Raw: [results/run.log](results/run.log).

| | Try 1 | Try 2 | Try 3 |
|---|---|---|---|
| **Planned**: stop each, a new gateway container, start each | 3 of 3 `Ready` with both files | 3 of 3 | 3 of 3 |
| **SIGKILL of the gateway**, nothing done | 3 of 3 in `Error` (`StartFailed`) | 3 of 3 | 3 of 3 |
| then stop and start of each | 3 of 3 `Ready` with both files, 7 s | 3 of 3, 5 s | 3 of 3, 5 s |

- The main process starts anew each time (its age is 0 to 3 s): what ran is lost.
- **After a kill the gateway first reports the old `Ready`.** `Error` was seen at the next look, 14 to 15 s after it answered again. A command sent in between fails. A first version of this script trusted the phase and repaired nothing.

## Verdict

**Confirmed**, both parts, 9 of 9 sandboxes each.

## Limits

- Idle sandboxes, small files, one host that stays up. Not tried: a reboot of the host, a crash of Docker, a kill while a file is written, a restart without our stopping the sandboxes first.
- The kill hits the gateway's container, so the driver goes with it.

## Implications

- Condition 3 of option A holds, with the repair that the research foresaw (#4910 is still there in v0.1.15).
- **The repair must not go by the first phase it reads** after a gateway's start: wait for `Error`, or for a command that works.
