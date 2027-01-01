# The example roles' model

`example-roles.smt2` models REQUIREMENTS.md's Example roles: what
the example roles in `examples/roles/` brief their agents to do where they meet. These are the lead's
plan for one repository and the review cycle of one pull request between its author (a coder, a
researcher or a PoC engineer), the reviewer and the lead.

The diagram shows one repository's work, from the lead's plan to the end of the review cycle. Each
transition is labelled with its condition and the requirements whose clauses give it. A "round" is a
review that requests changes, one for red CI included (ORC-153). What each role may push (ORC-135,
ORC-138, ORC-165, ORC-241, ORC-258, ORC-259), what the agents' messages hold and how the requirements
engineer writes requirements (ORC-166..174, ORC-312, ORC-313) do not depend on these steps, and are not drawn; nor are how the researcher
researches and what the reviewer checks on its pull request (ORC-197..206, ORC-208..211), nor how the
PoC engineer experiments in `lab/`, what the reviewer checks on its pull request and where the lead
hands its verdicts (ORC-240..249, ORC-251, ORC-252, ORC-256..259, ORC-314), nor the trace from research
assumptions to experiments to requirements (ORC-260..266): the researcher, or the requirements
engineer, takes a PoC engineer's results on the integration branch, once its pull request is merged there (ORC-256, ORC-265), and
CI checks the trace. A researcher and a PoC engineer take
their pull requests through the same states as a coder (ORC-207, ORC-250): "Coder" in the diagram
stands for any of them, and the lead uses a researcher's or a PoC engineer's results only once its pull
request is approved (ORC-214, ORC-255). Between the steps an agent waits for, watches and polls
nothing: it ends its turn, and goes on when its role's triggers message it that CI has finished, a review
came, or the pull request was pushed or marked ready (ORC-277..ORC-280); the lead goes on when
`wait_sessions` reports a session's status changed. Each message names the event's branch: the agent's
own, or its target branch, whose events it acts on only where CI failed there because of its own
branch's changes (ORC-289). The lead's own triggers tell it when CI finished on the default branch or
on its own branch (ORC-286, ORC-280), and it acts on a failure there (ORC-287, ORC-288); the second
diagram shows these steps, and which role brings a conflicted branch up to date (ORC-107), which may come
at any point of the first.

```mermaid
stateDiagram-v2
    state "Lead plans the repository's work" as Plan
    state "Requirements engineer" as RE
    state "Quality engineer" as QE
    state "Coder: draft pull request" as Draft
    state "Researcher: draft pull request of research/" as RDraft
    state "PoC engineer: draft pull request of lab/" as PDraft
    state "Lead: wait_sessions reports the coder's status changed" as CiOk
    state "Coder reports draft, CI green" as Report
    state "Quality engineer validates its acceptance tests against the code, corrects wrong ones" as Validate
    state "Reviewer reviews the head commit" as Verdict
    state "Coder fixes the requested changes" as Fix
    state "Coder marks ready (integration stage)" as Ready
    state "Reviewer ends its turn until CI has finished" as Waiting
    state "Coder and reviewer stop: a third round" as Stopped
    state "Approved" as Approved
    state "Lead asks the user how to go on" as StepIn
    state "Repository done" as Done
    state "Integration branch created" as IntBranch
    state "Pull request merged into the integration branch" as PartMerged
    state "Coder opens the pull request from the integration branch, then a reviewer" as Final
    state "A person merges, or the repository's own workflow on approval" as Person

    [*] --> Plan
    Plan --> IntBranch : none yet, and the work split into more than one part or a researcher or PoC engineer to start, even a single one: create_branch first (ORC-193)
    Plan --> StepIn : the integration branch cannot be created: no researcher or PoC engineer into the default branch instead (ORC-290)
    IntBranch --> Plan : each part, or the whole work as one, its sessions with the integration branch as target and base (ORC-193)
    Plan --> RE : the task changes a requirement and spec/REQUIREMENTS.md exists (ORC-164)
    Plan --> RDraft : optional, a deeper technical analysis needed or a PoC engineer's verdicts to relay, the integration branch as target and base, once any work it builds on is merged there (ORC-212, ORC-256)
    RDraft --> Draft : the researcher takes its pull request through the coder's states (ORC-207)
    Plan --> PDraft : optional, assumptions or concepts to test, the integration branch as target and base, once any work it builds on, such as a researcher's, is merged there (ORC-253)
    PDraft --> Draft : the PoC engineer takes its pull request through the coder's states (ORC-250)
    Plan --> Draft : no requirement changes, or no spec/REQUIREMENTS.md, and nothing under .github/: a branch of its own (ORC-149)
    Plan --> QE : the same, but a file under .github/ outside .github/spec/ changes: a branch of its own (ORC-149, ORC-310)
    RE --> QE : on the requirements engineer's branch (ORC-139)
    QE --> Draft : on that branch, with its head commit and the first draft of its acceptance tests, not run yet (ORC-133, ORC-139), what changes under .github/ made already (ORC-311, ORC-310), the coder only opens the pull request where nothing else changes (ORC-309)
    Draft --> Draft : messaged CI red: fix, push, end its turn (ORC-175, ORC-277)
    state "Coder reports it cannot get CI green, ends its turn" as CiStuck
    Draft --> CiStuck : CI red, the coder cannot fix it itself (ORC-230, a researcher's and a PoC engineer's too: ORC-207, ORC-250)
    CiStuck --> StepIn : no reviewer started, neither moves (ORC-147)
    state "Other role makes the matching change on the same branch" as Renumber
    Draft --> Renumber : trace check red only from a renumbering the other folder does not follow yet, lead has the other role follow (ORC-292, ORC-293)
    Renumber --> Draft : pushed, CI runs anew (ORC-292)
    Waiting --> Renumber : the same after a review, the reviewer ends its turn without a review or a round (ORC-292, ORC-294)
    Draft --> Report : messaged CI green on the head commit (ORC-162, ORC-277), a researcher's or PoC engineer's head commit no check started on counts as green (ORC-208, ORC-281)
    Report --> CiOk : the coder ends its turn (ORC-162, ORC-218): its status changes (ORC-97)
    CiOk --> Verdict : no acceptance tests of a quality engineer's on the branch: lead reads the session (read_session, ORC-105), finds the report, starts the reviewer, without checking CI itself (ORC-121, ORC-213, ORC-254, ORC-104)
    CiOk --> Validate : a quality engineer wrote acceptance tests on the branch: lead reads the report, tells or resumes that session (ORC-308, ORC-306)
    Validate --> Draft : the code misses a requirement: lead hands it to the coder (ORC-308)
    Validate --> Verdict : no such miss: lead starts the reviewer, with the quality engineer's head commit and the tests' results (ORC-121)
    Verdict --> Fix : blocking finding or red CI, draft too: request changes, a round (ORC-116, ORC-153), in rounds 1 and 2 (ORC-151, ORC-152)
    Verdict --> Stopped : the third request of changes (ORC-153)
    Verdict --> Ready : draft, no blocking finding, CI green: a comment (ORC-119), coder marks ready (ORC-145)
    Verdict --> Approved : ready, no blocking finding, CI green (ORC-119, ORC-151)
    Fix --> Waiting : pushed, turned back into a draft first where it was ready, the coder ends its turn (ORC-146, ORC-152)
    Ready --> Waiting : reviewer messaged it is ready, integration stage runs (ORC-119, ORC-278)
    Waiting --> Verdict : messaged CI finished on the head commit (ORC-119, ORC-151, ORC-278)
    Stopped --> StepIn : the cycle is stuck (ORC-147)
    Approved --> Done : into the default branch: lead checks the CI only now, not done before it is green (ORC-104)
    Approved --> PartMerged : into an integration branch, CI green: lead merges a part's, a researcher's or a PoC engineer's unless merged already (ORC-194)
    PartMerged --> Plan : the next part, researcher or PoC engineer, from the integration branch (ORC-193, ORC-212, ORC-253)
    PartMerged --> Final : every pull request of the task's work merged, none still to come (ORC-195)
    Final --> Verdict : reviewed as one pull request, checking it holds the approved parts (ORC-196)
    Done --> Person : the pull request into the default branch (ORC-195)
    Person --> [*]
    StepIn --> [*]
```

```mermaid
stateDiagram-v2
    state "Lead messaged: CI finished on a branch" as LeadCi
    state "Lead reads why (gh run view --log-failed), starts a session to fix it or asks the user" as LeadFix
    state "Lead instructs the session whose work it is (send_message, or resume_session)" as LeadInstruct
    state "Lead leaves it to that session" as LeadLeave
    state "Agent messaged: an event on its target branch" as TargetEvent
    state "Agent acts on it as on its own branch's failure" as TargetAct
    state "Nothing more for it" as NoMore
    state "Files of a pull request's branch conflict with its base branch" as Conflict
    state "Quality engineer brings it up to date" as ByQe
    state "PoC engineer brings it up to date" as ByPoc
    state "PoC engineer pushes the lab/ files as they are to be after the merge" as LabFirst
    state "Coder merges the base branch, resolves the files outside lab/" as ByCoder
    state "Lead asks the user which role" as AskRole
    state "Requirements engineer brings it up to date" as ByRe
    state "Requirements engineer pushes the .github/spec/ files as they are to be after the merge" as SpecFirst

    [*] --> LeadCi
    LeadCi --> LeadFix : failed on the default branch (ORC-287)
    LeadCi --> LeadInstruct : failed on its own branch, that session not live or not acting on it (ORC-288)
    LeadCi --> LeadLeave : failed on its own branch, that session live and acting on it (ORC-288)
    LeadCi --> NoMore : passed (ORC-287, ORC-288)
    [*] --> TargetEvent
    TargetEvent --> TargetAct : CI failed there, from its own branch's changes (ORC-289)
    TargetEvent --> NoMore : no failure, or one not from its own changes (ORC-289)
    [*] --> Conflict
    Conflict --> ByQe : all under acceptance/ folders and .github/ but .github/spec/ (ORC-107)
    Conflict --> ByPoc : all under lab/ (ORC-107, ORC-291)
    Conflict --> LabFirst : some under lab/, the others under neither (ORC-107, ORC-291)
    LabFirst --> ByCoder : pushed, the coder keeps the branch's lab/ files unchanged (ORC-107, ORC-258)
    Conflict --> ByCoder : none under any of them (ORC-107)
    Conflict --> AskRole : some under acceptance/ folders or .github/, others not (ORC-107)
    Conflict --> ByRe : all under .github/spec/ (ORC-107)
    Conflict --> SpecFirst : some under .github/spec/, others not (ORC-107)
    SpecFirst --> Conflict : pushed, the others go on as if they alone conflicted (ORC-107)
    ByQe --> [*]
    ByRe --> [*]
    ByPoc --> [*]
    ByCoder --> [*]
    AskRole --> [*]
    LeadFix --> [*]
    LeadInstruct --> [*]
    LeadLeave --> [*]
    TargetAct --> [*]
    NoMore --> [*]
```

While the cycle runs and is not stuck, the lead leaves it to the coder and the reviewer and checks no
CI itself (ORC-104, ORC-147), and merges no part's, researcher's or PoC engineer's pull request before it is approved (ORC-194).
