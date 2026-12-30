---
tests: [ASM-72]
verdict: inconclusive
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

60 minutes.

## State

**Not finished.** Written on 2026-12-30, before a restart of the sandbox; no result yet. How to run: [run.sh](run.sh), in [the machine](../openshell-vm/README.md).
