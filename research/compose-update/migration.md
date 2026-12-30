**Feasibility:** no assumptions

# Moving an existing installation

One script at the repository's root, run once by root, safe to run twice, deleted once done (`CLAUDE.md`). About 80 to 120 lines (the PoC's estimate). **Fact** where [lab/043](../../lab/043-no-other-unit/README.md) is named: it moved a machine that the real installers had set up, first with the version before the stack,
then with today's. The rest is **inference**.

## What today's installation leaves

From [lab/043](../../lab/043-no-other-unit/README.md):

| What | Do |
|---|---|
| `claude-sandbox-stack.service`: the file, its link in `multi-user.target.wants`, active | **stop, disable, delete**, then `daemon-reload` and `reset-failed` |
| 18 mount units `run-claude\x2dsandbox\x2dstack-*.mount`, which systemd makes of the staged mounts | **unmount**; they go with the mounts |
| `/run/claude-sandbox-stack` | **delete, after unmounting** |
| `~/.local/share/systemd/timers/stamp-claude-sandbox-sweep-runs.timer`, which `migrate-to-stack.py` leaves behind | **delete** |
| lingering for the user, which `migrate-to-stack.py` only names | **disable, only where nothing else of the user's needs it** |
| the agents' home copies inside `state/agent` | **move** to `state/homes` ([why](findings/01-stack-py.md#homes)) |

The broker's `.socket` and `.service` stay.

## The steps, in this order

As run in lab/043, with the level-2 files. **One thing has changed since: `install-host.sh` now ends with `docker compose up -d`** (decided). So step 1 would bring the stack up before the home copies have moved. Either the script does step 2 first, but for writing root's files, and then runs `install-host.sh`, which does steps 1 and 3 in one; or `install-host.sh` leaves its last command out while there is no `.env`. We recommend the first (inference; nobody has run that order):

1. **The new host part.** It writes no stack unit any more; the broker restarts on its new code.
2. **Stop the `agent` and `sandbox` containers**; rename `state/agent/homes` to `state/homes`, as root and following no link; write root's files in `/etc/claude-sandbox`.
   By [the decision](decisions.md) these are the rendered `compose.yml` in its new form, with the minor's tag at each image, `1.0` ([09](findings/09-version-on-host.md)), and `.env` (inference). `install-host.sh` of that release writes them. lab/043 had the published file's: a small `compose.yml`, `host.yml` and `.env`.
3. **Bring the stack up** by the new file. Its images are fetched here, so a registry that does not answer stops the migration with nothing brought up; fetching them before step 2 (`docker compose pull`) avoids that (inference). The containers are made anew once, since their mounts differ.
4. `systemctl disable --now claude-sandbox-stack.service`, delete `/etc/systemd/system/claude-sandbox-stack.service`, `systemctl daemon-reload`, `systemctl reset-failed` for it. Its stop touches no container.
   **Deleting the file alone is not enough**: the link stays, and systemd shows the unit as `not-found active/exited`.
5. **Unmount all below `/run/claude-sandbox-stack`, then delete it.** The other way round deletes the user's data through the mounts.
6. `loginctl disable-linger NAME`, under the condition above.
7. Delete the timer's stamp.

**No unit, timer or drop-in is made anywhere in this.** Afterwards only the broker's two units were there, and what the volume held; so too after an update, Docker's restart and a boot.

**Open for whoever writes it:**

- The refusal that points to the script should tell by one thing, "which the script removes last". The unit's file is the natural one, but goes at step 4. Either steps 5 to 7 come before it, an order nobody ran, or the script says itself what is left.
- **A migration while a run is open is untested.** That runs go on (SVC-38), and that a run with its home copy mounted keeps it through the rename, is inference.
- An installation from a clone is untested.
- **What it cannot repair by itself:** [the unexplained fault](decisions.md#docker-init) at the start of a container. The script should end with a look that all 12 run, and say which does not.
- **The old GitHub release `archive`** stays as it is, since installed versions name its address in General. Whoever installs from it later gets the version before the change; delete it once every machine is moved.

## Not units of ours, but seen

While a run starts, systemd shows `run-claude\x2dsandbox\x2dbroker-<id>-1.mount` for moments: the mounts that the broker stages for it. And one `docker-<id>.scope` for each running container, which Docker has made. Neither has a file or is enabled ([lab/043](../../lab/043-no-other-unit/README.md)).

## Level 3 besides

`claude-sandbox-broker.service` and `.socket`, and `/usr/local/lib/claude-sandbox`. The new broker takes the socket's place, so the old one must end first, and sessions lose their attachment for that moment.

## Overlap with the migration that is under way

`migrate-to-stack.py` is still in the repository (MIG-16). Its removal should come first, so that there is one migration at a time (inference). Since machines that it has moved keep the stamp and the lingering, the next script has to look for both.
