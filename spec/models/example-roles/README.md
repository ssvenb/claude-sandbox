# The example roles' model

`example-roles.smt2` models REQUIREMENTS.md's Plugins › orchestrator › Example roles (SPEC-37): what
the example roles in `examples/roles/` brief their agents to do with one task on one repository. That
covers the lead's choice of sessions, the coder's and the reviewer's pull request cycle with its
rounds, the lead's final check, and which paths each role's pushes may change. Requirements that only
shape a briefing's text are marked not modelled.

The diagram follows one pull request through the cycle. Each transition is labelled with its
trigger and the requirements behind it.

```mermaid
stateDiagram-v2
    state "Lead plans the task" as Plan
    state "Requirements engineer (pushes spec/ alone)" as RE
    state "Quality engineer (pushes acceptance/ and workflows alone)" as QE
    state "Coder: draft pull request, its CI its own" as Draft
    state "Reviewer waits for CI to finish" as Waiting
    state "Reviewer's verdict" as Verdict
    state "Changes requested" as Changes
    state "Ready for review, integration stage" as Ready
    state "Approved" as Approved
    state "Both stopped: lead asks the user" as Stuck
    state "Lead checks CI itself" as Final
    state "Summary, sessions deleted" as Done

    [*] --> Plan
    Plan --> RE : task changes requirements, spec/REQUIREMENTS.md there (ORC-166)
    Plan --> Draft : no requirement changes, or no REQUIREMENTS.md: coder on its own branch (ORC-149)
    RE --> QE : requirements agreed (ORC-166, ORC-139, ORC-164)
    QE --> Draft : head commit, CI run, failing tests handed on (ORC-139, ORC-135, ORC-138)
    Draft --> Draft : red CI, the coder fixes it (ORC-168)
    Draft --> Waiting : coder reports green CI, lead starts the reviewer without checking it (ORC-121)
    Waiting --> Verdict : CI finished on the head commit (ORC-116, ORC-151)
    Verdict --> Changes : text addressing it, unreadable diff, red CI or a blocking finding (ORC-116)
    Verdict --> Ready : draft, nothing blocks: comment, coder marks it ready (ORC-119, ORC-145)
    Verdict --> Approved : ready for review, nothing blocks (ORC-119)
    Ready --> Waiting : integration stage runs (ORC-119)
    Ready --> Draft : integration stage red, back to draft first (ORC-146)
    Changes --> Draft : first or second round, the coder fixes them (ORC-152, ORC-151)
    Changes --> Stuck : third round: reviewer and coder stop (ORC-153, ORC-147)
    Approved --> Final : (ORC-152, ORC-104)
    Final --> Done : CI green (ORC-104, ORC-123, ORC-128, ORC-106)
    Final --> Plan : CI red, the work not done (ORC-104)
    Stuck --> Plan : as the user says (ORC-147)
    Done --> [*]
```

Waived: the gap in the lead's effort for a very complex task that the user has not yet agreed to
raise (ORC-150 leaves low or medium open there).
