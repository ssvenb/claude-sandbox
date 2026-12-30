**Feasibility:** no assumptions

# Moving an existing installation

**Inference** from the code and `CLAUDE.md`'s rules for migrations. One script at the repository's root, run once by root, safe to run twice, deleted once done. One directory moves inside the volume, the agents' home copies; all else, and `/var/lib/claude-sandbox/<uid>`, stays where it is.

## Levels 1 and 2

1. Check that the new host part is there and its `.env` can be written from `options.json`.
2. Stop the agent and the sandbox service's containers, and rename `state/agent/homes` to `state/homes`, as root and following no link ([why](findings/01-stack-py.md#homes)). It is one step within a file system; a run that has its copy mounted keeps it. The new broker, which looks there, comes with the host part.
3. Bring the stack up by the new file. The containers are made anew once, since their mounts differ; runs go on (SVC-38).
4. Only then remove:

| What | Why it goes |
|---|---|
| `claude-sandbox-stack.service`, disabled first | Docker's restart policy does it |
| what is mounted under `/run/claude-sandbox-stack`, then the directory with `options.yml`, `containers.down` and `published.waits` | no staging. **Unmount first**: a removal through a mount would delete the user's data |
| the rendered `/etc/claude-sandbox/compose.yml` | replaced by the small one (level 2) |

The refusal that points to the script (the rule: "it tells by one thing, which the script removes last"): the stack's unit file.

**Not** stop the unit before step 3: `make-way` does so today only to remove the containers, and the unit has no `ExecStop`, so stopping it stops nothing.

## Level 3 besides

`claude-sandbox-broker.service` and `.socket`, and `/usr/local/lib/claude-sandbox`. The new broker takes the socket's place, so the old one must end first, and sessions lose their attachment for that moment.

## Overlap with the migration that is under way

`migrate-to-stack.py` is still in the repository (MIG-16). Its removal should come first, so that there is one migration at a time (inference).
