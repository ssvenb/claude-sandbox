**Feasibility:** no assumptions

# Plan: could an existing project replace what we wrote ourselves?

Written 2026-12-29, before the research, on `claude-code/20261229-dbd4ee` at `e11ef753`.

**Question.** How well do well-known projects, NVIDIA OpenShell first, fit claude-sandbox's architecture, and could one of them
replace the parts we wrote ourselves for isolation, credential handling and access control?

**Hypothesis to test** (the user's): the threat model is not new, so some project already combines much of our own logic.
"Nothing fits, keep ours" is as good a result as "adopt X".

**Decision it serves.** Whether to change our architecture, and which way: adopt a project, borrow ideas, or keep and simplify ours.

**Two targets to compare against.**

- **Today's**: `spec/ARCHITECTURE.md`, `spec/SECURITY.md` and the components' `spec/` at the commit above.
- **The simpler one** (the user's idea, not decided): the boundary lies only between the untrusted agent side and the trusted side; plugins
  are not isolated from each other, so the run's executor, the gcp-vm broker and other plugin processes may share one trusted container per
  run; the demo and VS Code stay outside the agent's container, perhaps together in one untrusted container.

**Constraints.** One machine, one user, Docker; the user not in the `docker` group (SEC-17); three agents; no long-lived key in the
agent's container (SEC-09); a run outlives a restart of every service (SVC-38). No PoC here: what needs proof becomes an assumption.
`spec/` stays as it is.

**Criteria**, in this order: (1) the security boundary is at least as strong; (2) covers what we have, above all credentials with method and
path rules, short-lived GitHub and Google tokens; (3) room for our own trusted code per run; (4) how much of our code really goes, against
the glue; (5) maturity, maintenance, licence, dependence on one vendor; (6) what it needs of the host.

**Method.** OpenShell from its source at a named tag, its documentation and its issue tracker, each lead checked against the code. Then the
others from their repositories and documentation, on the same points. Facts apart from inference; what could not be found is said.

## Follow-up of 2026-12-30: the four conflicts, with our side relaxed

Set down together with the results, not before them.

**Question.** Can each conflict with OpenShell be resolved the way the user proposes, what does it cost, and which requirements change?

**What the user relaxed.** (1) The broker may go, if we still decide which container may start others. (2) No root in the sandbox; Docker over TCP in a Sysbox
container of its own. (3) The VPN on the proxy's side. (4) A gateway restart may stop agents, if their state is captured.

**Decision it serves.** Whether option A comes back, and which of (2) and (3) to build regardless.

**Criteria.** Those above, without "a run outlives a restart of every service" for the gateway. **Method.** OpenShell's source and documentation at v0.1.14, its driver at `94d6a576`,
the issues as of 2026-12-30, the sources of Docker's client, Sysbox and NetBird, and our `spec/` at `240b21d4`. Nothing was run.

## Second follow-up of 2026-12-30: the user's answers

**Question.** What do [the answers](findings/10-users-answers.md) remove, and does the recommendation change? What do they simplify whatever becomes of OpenShell? **Criteria**, changed by them: open internet and
Docker are musts; the boundary lies between untrusted and trusted alone; a restart may interrupt an agent that goes on after it. **Method.** The existing pages again, OpenShell's policy code at v0.1.14 and
v0.1.15, `iron-proxy`'s README, our code and `spec/` at `ada5fc3d`. Nothing was run. Set down together with the results.

## Third follow-up of 2026-12-30: preparing the PoC

No new analysis: the user's decisions recorded, two ideas of the lead's checked against OpenShell's source at v0.1.15, the assumptions reworded for the engineer. See [page 12](findings/12-poc-openshell.md).

## Fourth follow-up, of 2027-01-01: a container for each part, and every agent-controlled one a sandbox

**Question.** Does the design that the user worked out on 2027-01-01 ([page 15](findings/15-levels.md#the-decisions)) hold on OpenShell v0.1.15, and what must a PoC show? **Decision it serves.** The layout to build, **if** OpenShell is adopted; that stays open.
**Order.** First what could sink it: the host's `/dev/kvm` in a sandbox, a guest's network, connections into a sandbox, policies that change while it runs. Then the three levels, the caller's identity, a VPN for each credential, secrets as files, where to test.
**Criteria.** (1) no agent-controlled container has a network outside a policy; (2) little logic of ours, no patch of OpenShell; (3) programs in the sandbox need no change; (4) what lab/050 to 055 showed can be kept.
**Method.** OpenShell's documentation and source at v0.1.15 (`8805a42d`), its Docker driver at v0.1.15 (`c56a2d2e`), the issues on 2027-01-01, QEMU's, libslirp's, Docker's and CDI's own documents, pull request #606 at `origin/claude-code/20261231-3ce769`. Nothing was run. Written
down here after reading the sources and before the pages.

**Changed the same day by the user's rule** that all access goes through OpenShell, without tokens or Docker networks of ours for it ([decision 7](findings/15-levels.md#the-decisions)). It is now the first criterion: what OpenShell offers as shipped comes before a way of ours, and each thing of ours that stays is named as an exception.
