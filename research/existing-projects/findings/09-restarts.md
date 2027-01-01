**Feasibility:** open

# Restarts: stopped, and carrying on

Follow-up of 2026-12-30, item 4. OpenShell at v0.1.14. Names in brackets are rows of [sources.md](../sources.md). Builds on [restarts](01-openshell.md#restarts). We ran nothing.

## Verdict

**Feasible for planned restarts**, if we stop each sandbox ourselves before the gateway goes and start it after. **A crashed gateway needs the same two calls as a repair.** What we must
add is on our side: **today a resumed run starts from a fresh clone, and nobody continues a turn that was cut off.**

## What state there is

| State | OpenShell, stop and start | Ours, stop and resume today | To add |
|---|---|---|---|
| **Conversation** | kept, as files | kept: the home copy (AGT-84, AGT-96), the chat in the sandbox service (rule 16) | nothing |
| **Prompt not yet taken** | not known to it | kept and handed over again (SBX-44, SBX-45) | nothing |
| **Turn in progress** | lost: the process ends | **lost, and nothing continues it**: a prompt that the agent confirmed counts as delivered | a mark "a turn was running", and a prompt after the start |
| **Files in `/workspace`** | kept in the container's own layer or a volume ([os-docker]) | **lost unless pushed**: the mirror is removed when the run ends (MIR-04), and emptied for a resume (MIR-03) | keep the mirror over an interruption, and no new clone on it |
| **Installed packages, `/tmp` files** | kept, except in-memory mounts | lost with the container | nothing: the image has what the project declares |
| **Background commands, shells** | lost | lost | name them in the note to the agent |
| **Demo, editor** | a sandbox each: stopped and started, its main command again | started again by their plugins | nothing |
| **Services the agent started** | lost | lost | a declared list that is started again, or the note alone |
| **Docker of item 2** | **not touched**, as [the sidecar](07-docker-sidecar.md) is ours | tied to the session, so removed (SBX-14) | leave it running while the run is only interrupted; a volume for its images |
| **VPN** | the same | a new login or key at a resume (AC-03, NB-03) | leave it running too |
| **Tokens** | new ones for each start | new ones | nothing |

## The order for a planned restart

```mermaid
sequenceDiagram
  participant S as sandbox service
  participant A as agent
  participant G as gateway
  S->>S: mark each run "interrupted", with whether a turn was running
  S->>G: StopSandbox, each
  G->>A: SIGTERM, 10 s
  Note over G: replaced by the new version
  S->>G: StartSandbox, each
  S->>A: resume the conversation
  S->>A: only where a turn was running: "You were interrupted. Background commands are gone. Check, then go on."
```

- **Why stop them ourselves.** An explicit stop is kept as `Stopped`, and the restarted gateway leaves such a sandbox alone ([os-shutdown], [os-docker]). So its own
  recovery, where both issues lie, is never used. **Confirmed** by the PoC (ASM-72, [lab/052](../../../lab/052-gateway-restarts/README.md)): 9 of 9 sandboxes back with their files.
- **The prompt to go on** exists in kind: after a failed API call the claude agent's bridge prompts it to carry on (AGT-67). This would be one more cause, for all three agents.
- **Danger of repeating.** A command may have run though its answer was lost (a push, a deployment). The note must say "check first".

## What the two issues mean

| | #4910 | #6945 |
|---|---|---|
| When | the gateway **crashes** or is killed | **any** restart with one supervisor shared by all sandboxes: orderly in most reports, and its reporter saw the same error after a `SIGKILL` |
| How often | 9 of 9 on v0.1.9; 10 of 10 sandboxes on v0.1.11. Orderly restarts came back 12 of 12 | 10 of 10 on v0.1.15-pre.5; on Podman and the VM driver too |
| Cause | the new supervisor may not take over the old one's sandbox | a record left in the gateway's database |
| Lost | running commands; files survive | the same |
| Repair | `stop`, then `start`, for each sandbox; about 6.5 s each | the same; or one supervisor for each sandbox |
| State | open; someone who works on OpenShell called it still relevant on 2026-12-19 | open, a fix is offered |

Sources: [os-4910], [os-6945]. So what tells them apart is the supervisor, one for each sandbox or one for all, more than the kind of restart. **This sharpens
[01](01-openshell.md#restarts)**: with a supervisor for each sandbox, orderly restarts work.

- **With `supervisor_network_mode = "bridge"`** each sandbox has a supervisor of its own ([os-docker-src]), and we want that mode anyway (CPX-10). So #6945 should not meet us. **Inference**, medium.
- **For a crash** our service watches for sandboxes in `Error` with the reason `StartFailed`, and stops and starts them. That is a small loop, and it needs no fix from them. **Confirmed** (lab/052): all 9 in `Error`, all repaired in 5 to 7 s. The loop must not trust the first
  phase it reads: the old `Ready` stayed for up to about 15 s.
- **Not the VM driver:** there a restart can damage the disk for good (#6524, [os-6524]).
- **Suspending** in place of stopping, which would keep the processes, the Docker driver does not support ([os-docker-src]).

## Requirements that would change

| ID | Change |
|---|---|
| SVC-37, SVC-38 | "Ends no agent" holds for our services, no longer for the gateway: there the run is interrupted and carries on |
| SBX-14, SBX-15, PLG-41 | A new state **interrupted**, beside "ended": tied containers, the executor and `on_exit` hooks wait |
| SBX-31, SBX-34 | An agent's container that ended by a gateway restart does not end the session |
| MIR-03, MIR-04, MIR-11, GW-05, GW-07, GW-20 | The mirror stays while a run is interrupted, and git-workspace uses what is in it |
| SBX-45 | Beside it: a turn that was cut off is continued once |
| AGT-*, for each agent | The note. DeepSeek's chat starts without the earlier messages, though the agent carries on (AGT-63, AGT-64) |

## Worth doing without OpenShell?

**Since the user's answers (2026-12-30): yes.** An agent may go on by itself, and it is the condition for [shared trusted containers](11-shared-trusted.md). How long files are kept is still open.

**In part**, as first judged. Our services' restarts end no agent, so there is less need. But a reboot of the machine and a crashed container do end them, and then unpushed work is lost and the turn stands still.
Keeping the mirror and continuing the turn would help there too.

**Confidence:** high on the table, medium on the order (ASM-72) and on how well each of the three agents carries on (ASM-70).
