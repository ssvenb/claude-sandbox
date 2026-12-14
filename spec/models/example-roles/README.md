# The example roles' model

`example-roles.smt2` models REQUIREMENTS.md's Plugins › orchestrator › Example roles (SPEC-37): what
the example roles in `examples/roles/` brief their agents to do where they meet. These are the lead's
plan for one repository and the review cycle of one pull request between the coder, the reviewer and
the lead.

The diagram shows one repository's work, from the lead's plan to the end of the review cycle. Each
transition is labelled with its condition and the requirements whose clauses give it. A "round" is a
review that requests changes, one for red CI included (ORC-153). What each role may push (ORC-135,
ORC-138, ORC-165), what the agents' messages hold and how the requirements engineer writes
requirements (ORC-166..174) do not depend on these steps, and are not drawn.

```mermaid
stateDiagram-v2
    state "Lead plans the repository's work" as Plan
    state "Requirements engineer" as RE
    state "Quality engineer" as QE
    state "Coder: draft pull request" as Draft
    state "Coder reports draft, CI green" as Report
    state "Reviewer reviews the head commit" as Verdict
    state "Coder fixes the requested changes" as Fix
    state "Coder marks ready (integration stage)" as Ready
    state "Reviewer waits for CI to finish" as Waiting
    state "Coder and reviewer stop: a third round" as Stopped
    state "Approved" as Approved
    state "Lead asks the user how to go on" as StepIn
    state "Repository done" as Done

    [*] --> Plan
    Plan --> RE : the task changes a requirement and spec/REQUIREMENTS.md exists (ORC-164)
    Plan --> Draft : no requirement changes, or no spec/REQUIREMENTS.md: a branch of its own (ORC-149)
    RE --> QE : on the requirements engineer's branch (ORC-139)
    QE --> Draft : on that branch, with its head commit, CI run and failing tests (ORC-139)
    Draft --> Draft : CI red: fix and push (ORC-175)
    Draft --> Report : CI green on the head commit (ORC-162)
    Report --> Verdict : lead starts the reviewer, without checking CI itself (ORC-121, ORC-104)
    Verdict --> Fix : blocking finding or red CI, draft too: request changes, a round (ORC-116, ORC-153), in rounds 1 and 2 (ORC-151, ORC-152)
    Verdict --> Stopped : the third request of changes (ORC-153)
    Verdict --> Ready : draft, no blocking finding, CI green: a comment (ORC-119), coder marks ready (ORC-145)
    Verdict --> Approved : ready, no blocking finding, CI green (ORC-119, ORC-151)
    Fix --> Waiting : pushed, turned back into a draft first where it was ready (ORC-146)
    Ready --> Waiting : integration stage runs (ORC-119)
    Waiting --> Verdict : CI finished on the head commit (ORC-119, ORC-151)
    Stopped --> StepIn : the cycle is stuck (ORC-147)
    Approved --> Done : lead checks the CI only now, not done before it is green (ORC-104)
    StepIn --> [*]
    Done --> [*]
```

While the cycle runs and is not stuck, the lead leaves it to the coder and the reviewer and checks no
CI itself (ORC-104, ORC-147).
