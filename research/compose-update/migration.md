**Feasibility:** no assumptions

# Moving an existing installation

One script at the repository's root, run once by root, safe to run twice, deleted once done (`CLAUDE.md`). About 80 to 120 lines: the lab's has 35, with few checks and no messages for people. **Fact** where a lab is named: [lab/068](../../lab/068-migration-order/README.md) ran the order below from today's installation, [lab/043](../../lab/043-no-other-unit/README.md) an earlier order, also from the version before the stack. The rest is **inference**.

## What today's installation leaves

From [lab/043](../../lab/043-no-other-unit/README.md):

| What | Do |
|---|---|
| `claude-sandbox-stack.service`: the file, its link in `multi-user.target.wants`, active | **stop, disable, delete**, then `daemon-reload` and `reset-failed` |
| 18 mount units `run-claude\x2dsandbox\x2dstack-*.mount`, which systemd makes of the staged mounts | **unmount**; they go with the mounts, a moment later |
| `/run/claude-sandbox-stack` | **delete, after unmounting** |
| `~/.local/share/systemd/timers/stamp-claude-sandbox-sweep-runs.timer`, which `migrate-to-stack.py` leaves behind | **delete** |
| lingering for the user, which `migrate-to-stack.py` only names | **switch off, only where nothing else of the user's needs it** |
| the agents' home copies inside `state/agent` | **move** to `state/homes` ([why](findings/01-stack-py.md#homes)) |

The broker's `.socket` and `.service` stay.

<a id="order"></a>
## The steps, in this order

**The stack's unit goes before `install-host.sh` runs**, since that now brings the stack up itself. Steps 1 to 8 and 10 as run in [lab/068](../../lab/068-migration-order/README.md):

| | Step | Why here |
|---|---|---|
| 1 | **Fetch the new images** | the one step that can fail for others' reasons, while all still runs |
| 2 | **`systemctl disable --now claude-sandbox-stack.service`** | from here on no boot starts the old stack over a half-moved volume. Its stop touches no container |
| 3 | **Stop the `agent` and `sandbox` containers** | they alone of the stack have the home copies mounted |
| 4 | **Rename `state/agent/homes` to `state/homes`**, as root, following no link, where the second is not there yet | before step 6, which starts the stack |
| 5 | **Delete the unit's file**, `daemon-reload`, `reset-failed` | the file is the sign that 2 to 4 are not done |
| 6 | **The new `install-host.sh --user NAME`** | it **refuses while the unit's file is there**. It sets up the broker, writes the file with the options that `options.json` keeps, and brings the stack up |
| 7 | **Unmount all below `/run/claude-sandbox-stack`, then delete it** | after 6: a container of the old stack that starts again meanwhile would find an empty directory of root's. The other way round deletes the user's data through the mounts |
| 8 | **Delete the timer's stamp** | anywhere |
| 9 | **Switch off lingering**, `loginctl disable-linger NAME`, under the condition above | anywhere; nothing in the order depends on it. Run in lab/043; in lab/068 nobody lingered |
| 10 | **Look** that each container of the file runs, and that of our units only the broker's two remain. **Wait first until systemd no longer lists the old mount units**, about a second | `install-host.sh` only warns. Right after step 7 systemd still listed 14 of 18, and none 0.6 s later. **The real script needs this check of the units, the wait included, as its own**: lab/068's `migrate.sh` checked only the containers, the units were checked by the lab's harness |

Steps 2 to 5 run only where the unit's file is there. **No unit, timer or drop-in is made anywhere in this.**

## What lab/068 showed

- **With a run open:** 27 s in one go, all 12 containers healthy on the new images. The run's containers keep ID and start, its terminal has every line once, and it keeps its home copy through the rename. The web UI's pages gave no answer for 15.5 s, its API for 24 s, two other machines being at work beside it.
- **Cut short after each step and begun again from the start**, with a run open and no boot in between, and on another machine with no run and a boot after three of the cuts: both end as in one go. Run once more, it changes nothing.
- **Afterwards** the broker's two units alone, also after a bugfix and a boot.
- **A boot after a cut at 2 to 5 leaves the stack down until the script is run again** (on the lab's machine `web-server` alone ran). Nothing is lost.
- **The control, `install-host.sh` before the home copies have moved:** all healthy, **and the services see none of the home copies**, with no word about it. Running the script afterwards does not repair that. Hence the refusal, 3 lines, which go with the script.

**Not run:** a cut inside a step; a boot with a run open (Docker's end is the run's, as today); a real machine; an installation from a clone, where step 1 falls away and `./install.sh` has to build the images before the stack can start (inference); [the one merged file](findings/09-version-on-host.md#one-file).

## For whoever writes it

- **Home copies on both sides**, as after the wrong order, are not merged: the script should stop and say so.
- **[The `docker-init` fault](decisions.md#docker-init)** at step 6 is not repaired by running the script again. Step 10 should name the container that does not run and the two commands that help. No retry in code is decided for `install-host.sh`; that the same goes for the script is our reading.
- **The old GitHub release `archive`** stays as it is, since installed versions name its address in General. Whoever installs from it later gets the version before the change; delete it once every machine is moved.

## Not units of ours, but seen

While a run starts, systemd shows `run-claude\x2dsandbox\x2dbroker-<id>-1.mount` for moments: the mounts that the broker stages for it. And one `docker-<id>.scope` for each running container, which Docker has made. Neither has a file or is enabled ([lab/043](../../lab/043-no-other-unit/README.md)).

## Level 3 besides

`claude-sandbox-broker.service` and `.socket`, and `/usr/local/lib/claude-sandbox`. The new broker takes the socket's place, so the old one must end first, and sessions lose their attachment for that moment.

## After the migration before this one

`migrate-to-stack.py` is gone from the repository, and MIG-01 to MIG-20 with it ([pull request #594](https://github.com/ssvenb/claude-sandbox/pull/594)), so there is one migration at a time. Since machines that it has moved keep the stamp and the lingering, the next script has to look for both.
