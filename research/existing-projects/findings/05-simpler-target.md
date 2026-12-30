**Feasibility:** open

# The simpler target, looked at by itself

The user's idea: one boundary, untrusted against trusted. Plugins are trusted, so a run's trusted processes may share a container; the demo and VS Code stay
outside the agent's. This page asks what that saves and costs, whatever is done about OpenShell. Code read at `e11ef753`.

<a id="one-trusted-container-for-each-run"></a>
## One trusted container for each run

**Superseded 2026-12-30** by [11](11-shared-trusted.md): the user allows one container for the trusted code of all runs. The point on the listener beside the keys still holds there.

**Fact.** Only one plugin starts a process of its own: gcp-vm (`plugins/gcp-vm/plugin.py:88`). So merging saves **one container, in runs with gcp-vm
only**, and the code around `start_process` (SBX-38, SBX-39, SBX-56).

**Fact.** The gcp-vm broker listens to the agent (SBX-39). The executor listens to nobody (JOB-05) and holds every file of the run's plan, such as
the GitHub App's private key; a plugin's process gets only those it names (SEC-117).

**Inference.** So the merge moves a door that the agent may knock on into the room with all the run's keys. That is no matter of trust between
plugins: a mistake in the broker's small server would then give the *agent* those keys. Two ways to keep the gain without that:

- **leave gcp-vm's broker apart**, as today. Costs nothing.
- **reverse the direction**: let the broker take the agent's requests through a service, as the executor takes its jobs, so that nothing in the trusted
  container listens. More to build.

**The run's own container stays apart** in any case: it holds the driver's token (SEC-116), which plugin code is not to have (SEC-81). If plugins are
trusted with everything, that rule could fall too, but then plugin code could act on every run, not on its own alone.

## Demo and VS Code in one untrusted container

The objection raised is **right, by the code**:

- **Fact.** VS Code is served under the web UI's own address (WEB-143). The relay passes its answer to the browser with its headers as they came and adds
  no restriction (`drivers/web/proxy.py`).
- **Fact.** The web UI has no login of its own (WEB-12) and accepts a request by its Host and Origin (SEC-75).
- **Inference** (high confidence, untried): a page that comes from the VS Code server has the web UI's origin and may do all that the user may. Whatever can take over
  that server can do so. In one container, under one user, the demo's code could: it could end the server, take its port, or read its secret (SEC-114).
- **Fact.** Two promises would fall too: VS Code's network leads nowhere outside (WEB-111) and none of its processes reaches the host (SEC-131). A demo has a way out.

**So: keep them apart.** They can be merged once VS Code has an address of its own, as each demo has. That is worth doing **even without merging**: today, a hole in
VS Code, which shows files the agent writes, would already lead into the web UI.

## Verdict

| Step | Saves | Do it? |
|---|---|---|
| Executor and gcp-vm broker in one container | one container in some runs | Not as it stands: agent-facing listener beside all keys |
| Demo and VS Code in one container | one container, one network | No, unless VS Code has its own address first |
| VS Code at an address of its own | nothing; closes a gap | **Yes**, worth a small PoC |
| Write down that plugins are trusted and not isolated from each other | rules and tests that only guard plugin against plugin | Yes, as a decision. SEC-29 and SVC-33 already say most of it |

## Assumptions

| ID | In short |
|---|---|
| ASM-51 | a page from the VS Code server can use the web UI's API today |
| ASM-52 | VS Code works at an address of its own, and its page can no longer do that |
| ASM-53 | in a merged trusted container, the agent reaches the broker's port and nothing else |

Worded in full in [assumptions.md](../../assumptions.md).
