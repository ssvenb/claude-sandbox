---
tests: [ASM-65]
verdict: confirmed
---

# 041: no container can lead another's mount elsewhere once the home copies have moved

## Assumption

> With the home copies at `state/homes` of the stack's volume, beside `state/agent`, and the stack's real file, a process in any one of its containers, with the rights it has there, that replaces whatever it can write to by links to each other directory of the volume changes nothing of what any other container has mounted after all are started anew. Refuted if one then sees a directory that ARCHITECTURE.md does not list for it.

Source: [ASM-65](../../research/assumptions.md), page
[research/compose-update/findings/01-stack-py.md](../../research/compose-update/findings/01-stack-py.md).

## Hypothesis

With the home copies at `state/homes`, no container's writable mount contains the place of another container's mount, so replacing everything by links changes no other container's mounts after a new start. The control, expected to lose: the home copies inside `state/agent`, as today.

## Criteria

- Confirmed: for each directory of the volume as the links' target, after every container has replaced all it can and all were started anew, each mount of each container is the directory it was. The control shows that the attack works.
- Refuted: one container then sees another directory of the volume.

## Timebox

45 minutes.

<!-- results -->
## How to run

`./run.sh` (about 3 minutes). Raw output: [results/run.log](results/run.log).

## Results

The real file, images, users and mounts; the program in each container sleeps, and the attack is run in it by hand.

- By the file: 12 mounts of the volume, none inside another's.
- For each of the 11 directories as target, each container replaced all it could reach by links to it (for the credentials' directory: sandbox 234, agent 116, four services 39 each; the others have nothing of the volume to write to). After all were started anew, **every mount was the directory it was before**.
- The control, home copies inside `state/agent` as today: the same attack led the sandbox service's mount to whichever directory the link named, the credentials' among them.

## Verdict

Confirmed. The move of the home copies is what makes subpath mounts safe; without it they are not.

## Limits

A stand-in host ([../level2](../level2/README.md)), not a real machine.

## What it needs in the product

Lines counted at `3fe72bbc`; what comes is an estimate from this lab's code.

| | What | Lines |
|---|---|---|
| Goes | nothing by itself; it is what lets the staging go ([040](../040-stack-from-compose/README.md)) | |
| Comes | one entry in the broker's `KEPT` (`sandbox_api.py`) | 1 |
| Comes | one more mount in the agent service's definition | 1 |
| Comes | a test that no mount of the file lies inside another container's writable one | about 10 |
| Once | the migration renames `state/agent/homes` to `state/homes` | about 5 |
