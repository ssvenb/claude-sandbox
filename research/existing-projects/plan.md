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
