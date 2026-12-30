---
tests: []
verdict: confirmed
---

# 043: no systemd unit of ours remains but the Docker broker's

## Assumption

> No systemd unit of ours remains except the Docker broker's.

Source: the user's hard requirement, given with the task of 2026-12-30 (level 2 of [research/compose-update](../../research/compose-update/index.md)).

## Hypothesis

On a machine set up the level-2 way the only units and unit files of ours are the broker's two: after the setup, an update, a restart of Docker and a boot, also while a run is open. A machine with today's installation, itself moved over from the version before the stack, gets there by a finite list of steps.

## Criteria

- Confirmed: at each of these moments the listing (by name `claude-sandbox*` and by content, system and user managers, files, loaded, failed and transient units) shows `claude-sandbox-broker.socket` and `claude-sandbox-broker.service` and no other, and the stack works.
- Refuted: another one is there at any of these moments, or the stack needs one to come up, to be updated, to clean up or to publish a late address.

## Timebox

45 minutes.

<!-- results -->
## How to run

`./run.sh` (about 5 minutes, two machines side by side). Raw output: [results/fresh.log](results/fresh.log), [results/existing.log](results/existing.log). The listing: [../level2/units.py](../level2/units.py).

## Results

**A machine set up the level-2 way.** The listing shows `claude-sandbox-broker.socket` and `claude-sandbox-broker.service` and no other unit or unit file of ours: before the first `up`, after the setup, while a run is open, after an update, after Docker's restart and after a boot.
No user unit, nobody lingering, no cron, tmpfiles.d or rc.local entry. The same in the virtual machine with its own kernel ([042](../042-boot-without-unit/README.md)).

**An existing installation**, made by the real installers: the version before the stack (4aba9d06) with its user units and lingering, then `migrate-to-stack.py`, `install-host.sh` and `install.sh` of the base branch, then a boot.

| It leaves | |
|---|---|
| `claude-sandbox-stack.service` | the file, the link in `multi-user.target.wants`, active |
| 18 mount units `run-claude\x2dsandbox\x2dstack-*.mount` | systemd makes them of the staged mounts; seen by the user's manager too |
| `~/.local/share/systemd/timers/stamp-claude-sandbox-sweep-runs.timer` | **`migrate-to-stack.py` leaves it behind** |
| lingering for the user | `migrate-to-stack.py` only names it |

**What the migration has to do, in this order** (each step is in the log with the listing after it):

1. The new host part, which writes no stack unit any more; the broker restarts on its new code.
2. Stop the `agent` and `sandbox` containers; rename `state/agent/homes` to `state/homes`; write `/etc/claude-sandbox/{compose.yml,host.yml,.env}`.
3. The one command.
4. `systemctl disable --now claude-sandbox-stack.service`, delete `/etc/systemd/system/claude-sandbox-stack.service`, `systemctl daemon-reload`, `systemctl reset-failed` for it. Its stop touches no container.
   Deleting the file alone is not enough: the link stays, and systemd shows the unit as `not-found active/exited`.
5. Unmount all below `/run/claude-sandbox-stack`, then delete that directory. **In this order**, or the deletion goes through the mounts into the user's data.
6. `loginctl disable-linger NAME`, only where nothing else of the user's needs it.
7. Delete the timer's stamp in the user's home.

After these the listing has the broker's two alone, what the volume held is there, and it stays so after an update, Docker's restart and a boot.

**Two things systemd shows that are not such units, said plainly:**

- **While a run starts**, for moments, `run-claude\x2dsandbox\x2dbroker-<id>-1.mount`. systemd makes one of every mount there is; these are the mounts that **the broker** stages for a run, gone once its container runs. No file, nothing enabled. They are there as long as the broker stays as it is.
- One `docker-<id>.scope` for each running container, of any image. Docker has systemd make them.

## Verdict

Confirmed: no part of the design needs a unit besides the broker's. The late address does not either ([046](../046-late-address/README.md)).

## Limits

A stand-in host ([../level2](../level2/README.md)), not a real machine. The networks, the images and the installers are the real ones. In the version before the stack the web UI's unit was put there by hand, under its real names, since its pages would have needed a build. No run was open during the migration itself.

## What it needs in the product

Lines counted at `3fe72bbc`; what comes is an estimate from this lab's code.

| | What | Lines |
|---|---|---|
| Goes | the unit; `systemctl()`, `stopped()` and `UNIT` in `stack.py`; the messages that name the unit in `src/orchestration/host/stack.py` | in 042's and 047's counts |
| Comes | nothing that stays | 0 |
| Once | the migration script, deleted after use | about 80 to 120 |
| Comes | a test with such a listing, so that no unit comes back unnoticed | about 40 |
