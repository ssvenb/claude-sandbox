# The orchestrator's model

`orchestrator.smt2` models REQUIREMENTS.md's Plugins › orchestrator, › Orchestrator runs, › Tools,
› Delegation service and › Sessions it starts, and SECURITY.md's Plugins › orchestrator (SPEC-36):
how a run of a role that orchestrates its group (the core's `orchestrates`, ORC-222) starts, on no project or on one of the group's projects (ORC-231), with the orchestrator plugin on or off, how the delegation service checks and answers
the requests of the run's container and hands them to the orchestrator driver, which does the work (ORC-295),
how a `wait_sessions` call is answered, what becomes of the run's requests and its sessions as it ends, and
of the sockets as the service starts again, and how the orchestrator driver connects.

The diagrams show one orchestrator run, one request of its container, one `wait_sessions` call, one
start of the delegation service and one of the orchestrator driver. Each transition is labelled with its condition and the requirements
whose clauses give it. What the sessions run with (ORC-67, ORC-70), how the lists and the web UI show
them (ORC-69, ORC-78) and the tokens of the run (ORC-53, ORC-54) hold throughout, and are not
drawn. A group's run started on a project stays the group's run of its role, shown in the orchestrators
band (ORC-232), and a resumed one keeps its project and branch (ORC-235).

## A run and its requests

```mermaid
stateDiagram-v2
    state "run.sh or the start box" as Asked
    state "Plugin off" as Off
    state "Group run, not an orchestrator" as Plain
    state "Plugin on, role not orchestrating: no MCP server, nothing asked" as Idle
    state "Orchestrator run without tools (no MCP server), nothing refused" as Bare
    state "Orchestrator run starting (MCP server)" as Starting
    state "On no project: empty /workspace, no project's settings" as AllRepos
    state "On a project: its repo and settings, on the run's branch" as OnProject
    state "Asking for forge.create-branch of the run's branch" as BranchAsk
    state "Orchestrator run's sandbox set up" as Ready
    state "Stopped with an error message" as Stopped
    state "Asking the delegation service" as Asking
    state "Running, its container reaching the service with its own key" as Running
    state "Ended: its requests taken no more, sessions run on" as Ended
    state "Deleted: its requests taken no more, sessions deleted" as Deleted

    [*] --> Asked
    Asked --> Off : plugin's enabled not set (ORC-01) or false (ORC-03) — ORCHESTRATES=1 where the role orchestrates (ORC-222)
    Off --> Plain : --group, role not orchestrating (ORC-51)
    Asked --> Idle : plugin on (ORC-03), role not orchestrating (ORC-223)
    Asked --> Stopped : --project as a role that orchestrates its group (ORC-157)
    Asked --> Stopped : --group with a --project not of the group (ORC-233), --branch without --project (ORC-234), or --base (ORC-239)
    Asked --> AllRepos : --group as such a role (ORC-51), or the start box with Repo All (ORC-74) (ORC-50, ORC-52)
    Asked --> OnProject : --group --project, or the start box with a project in Repo (ORC-51, ORC-74, ORC-231, ORC-232)
    OnProject --> BranchAsk : before the container starts, new or resumed (ORC-236)
    BranchAsk --> Stopped : configuration error or the provider fails, its message in one line (ORC-237)
    BranchAsk --> Ready : created, or existed already, or no plugin provides it: the branch cut in the container alone (ORC-238)
    AllRepos --> Ready
    Ready --> Starting : plugin on (ORC-03, ORC-02)
    Ready --> Bare : plugin off (ORC-224)
    Starting --> Stopped : maxSessions or roles invalid (ORC-160)
    Starting --> Stopped : what answers at the service's address proves not to be the user's service, sent nothing (ORC-87)
    Starting --> Asking : otherwise (ORC-61)
    Asking --> Stopped : the service does not answer, how to start it named (ORC-63)
    Asking --> Stopped : it answers, no orchestrator driver connected within 10 s, its unit named (ORC-296)
    Asking --> Running : it answers, the driver connected: the run's requests taken (ORC-61, ORC-56)
    Running --> Running : a request (below)
    Running --> Ended : stopped, its agent exits or it fails: the plugin ends that (ORC-62, ORC-71)
    Running --> Ended : host stage gone: the service ends that within 10 s (ORC-77, ORC-71)
    Running --> Deleted : the user deletes it (ORC-103)
    Ended --> Running : resumed, the same run id: list_sessions holds its sessions (ORC-72)
    Plain --> [*]
    Idle --> [*]
    Bare --> [*]
    Stopped --> [*]
    Ended --> [*]
    Deleted --> [*]
```

## A request of the run's container

```mermaid
stateDiagram-v2
    state "Request of the run's container" as Arrived
    state "Handed to the orchestrator driver" as Request
    state "Answered failed, the driver's unit or the doubt named" as Failed
    state "Refused" as Refused
    state "Session started" as Started
    state "Session started again" as Restarted
    state "Nothing changed" as Same
    state "Sessions and kept child runs listed" as Listed
    state "Session deleted, branch and pull request kept, its run kept while an open item is on its branch (SVC-54)" as Gone
    state "wait_sessions (below)" as Wait
    state "create_branch or merge_pull_request (below)" as Forge

    [*] --> Arrived
    Arrived --> Refused : no tool, wrong arguments, empty or too long text, bad ids or names (ORC-159)
    Arrived --> Refused : the run's requests are taken no longer (ORC-62)
    Arrived --> Failed : no orchestrator driver connected within 10 s, nothing done (ORC-297)
    Arrived --> Request : otherwise (ORC-295)
    Request --> Failed : the driver's connection ends before its answer, never handed out again, may have been carried out (ORC-298)
    Request --> Refused : bad branch, base or target (ORC-82), effort (ORC-85) or timeout (ORC-101)
    Request --> Refused : start_session with both a branch and a base (ORC-178)
    Request --> Refused : a session it did not start, or a kept run whose record does not name it as parent (ORC-65)
    Request --> Refused : send_message to a session with an open question: conflict naming answer_question and the question's id, nothing delivered (ORC-225)
    Request --> Refused : start or resume: project not the group's, or role its own, one that orchestrates the group, or not in roles (ORC-65, ORC-73)
    Request --> Refused : start, or resume of an ended session, with maxSessions running (ORC-65)
    Request --> Started : start_session allowed (ORC-73), on its branch (ORC-81), cut from its base (ORC-176), aimed at its target (ORC-177), at its effort (ORC-84)
    Request --> Restarted : resume_session of an ended session, allowed (ORC-80), with its base and target (ORC-179), at its effort unless the composer picked one (ORC-86)
    Request --> Same : resume_session of a running session (ORC-80)
    Request --> Restarted : resume_session of a kept child run by its run id, back in the session list with its conversation, role and parent (ORC-268)
    Request --> Listed : list_sessions, its kept child runs among them, marked deleted (ORC-267)
    Request --> Gone : delete_session (ORC-94, ORC-95)
    Request --> Wait : wait_sessions
    Request --> Forge : create_branch or merge_pull_request
    Forge --> [*]
    Failed --> [*]
    Refused --> [*]
    Started --> [*]
    Restarted --> [*]
    Same --> [*]
    Listed --> [*]
    Gone --> [*]
    Wait --> [*]
```

## create_branch and merge_pull_request

The orchestrator's integration branch on the project its run was started on is the run's branch
(`RUN_BRANCH`), and on every other project the orchestrator run's own branch name as the sandbox kept it
with the run (ORC-180, SET-78). The orchestrator driver asks for the forge operations
`forge.create-branch` and `forge.merge` through the driver interface (`views.provided`), which has the
polling service run the one enabled plugin that provides them (ORC-183, PLG-58): the github plugin,
with the project's `hostTokens` token (GH-26), which is never handed to the orchestrator
(ORC-192); it creates no other branch and moves, resets or deletes none (ORC-191). What the github
plugin checks before it merges is the tokens' model's (GH-27..GH-32). The model takes the github
plugin as the provider: one that fails a merge whose pull request has another base than the
integration branch (GH-30), which ORC-190's refusal rests on.

```mermaid
stateDiagram-v2
    state "Request" as FReq
    state "Refused, nothing changed" as FRefused
    state "Asking the forge provider" as Asking
    state "The provider's message passed on, no branch, no merge" as GhError
    state "Branch name answered: created" as Created
    state "Branch name answered: existed already" as Existed
    state "Merge commit and message answered" as Merged

    [*] --> FReq
    FReq --> FRefused : wrong shape (ORC-159), or project not the group's (ORC-65)
    FReq --> FRefused : no repo, no plugin providing the operation, or more than one (ORC-184, PLG-59, PLG-60)
    FReq --> FRefused : merge, number not from 1 to 2147483647 (ORC-185)
    FReq --> Asking : otherwise, by the orchestrator driver (ORC-295, without one see above)
    Asking --> GhError : the provider fails or answers out of shape (ORC-189, PLG-61, PLG-62)
    Asking --> GhError : merge, base not the integration branch, the default branch among them: the provider fails it (ORC-190, GH-30)
    Asking --> Created : create_branch, created true (ORC-181)
    Asking --> Existed : create_branch, created false (ORC-182)
    Asking --> Merged : merge, the provider answers (ORC-186)
    FRefused --> [*]
    GhError --> [*]
    Created --> [*]
    Existed --> [*]
    Merged --> [*]
```

## A wait_sessions call

```mermaid
stateDiagram-v2
    state "Called" as Called
    state "Blocking (at most timeout, else 600 s)" as Blocking
    state "Answered: the changed sessions" as Changes
    state "Answered: the previous answer's entries" as Previous
    state "Answered: []" as Empty
    state "Ended unanswered, changes kept for the next wait" as Unanswered

    [*] --> Called
    Called --> Changes : a session's status changed or it asked a new question since the previous answer, at once (ORC-97, ORC-99, ORC-98)
    Called --> Previous : within 0.5 s of the last counted answer, nothing called between, none changed, at once (ORC-112, ORC-113)
    Called --> Blocking : otherwise (ORC-96, ORC-100)
    Blocking --> Changes : a session changes (ORC-96, ORC-98)
    Blocking --> Empty : the timeout passes (ORC-96, ORC-98)
    Blocking --> Empty : a newer wait is called, changes left to it (ORC-158)
    Blocking --> Empty : a triggered message is sent to the orchestrator's own session, changes left to the next wait (ORC-285)
    Blocking --> Unanswered : the agent gives up on the call (ORC-108)
    Changes --> [*]
    Previous --> [*]
    Empty --> [*]
    Unanswered --> [*]
```

## The delegation service's start

```mermaid
stateDiagram-v2
    state "Starting" as SvcStart
    state "Stopped, exit status 1" as SvcStopped
    state "Serving" as Serving

    [*] --> SvcStart
    SvcStart --> SvcStopped : its directory not the user's own, or a link (SEC-59)
    SvcStart --> SvcStopped : its address is in use (ORC-161)
    SvcStart --> Serving : otherwise (ORC-58), each run whose requests it took: taken again where its host stage runs, no more where not (ORC-64)
    SvcStopped --> [*]
```

## The orchestrator driver's connection

```mermaid
stateDiagram-v2
    state "Starting, or its connection ended" as DrvStart
    state "Trying again every 2 s, no event delivered" as Retrying
    state "Connected: takes requests, delivers events" as Connected
    state "Stopped, exit status 1" as DrvStopped

    [*] --> DrvStart
    DrvStart --> DrvStopped : the environment file missing or not sound (ORC-301)
    DrvStart --> Retrying : the delegation service does not answer (ORC-300)
    Retrying --> DrvStart
    DrvStart --> DrvStopped : another orchestrator driver connected (ORC-299)
    DrvStart --> Connected : otherwise (ORC-300)
    Connected --> DrvStart : its connection ends, each open request answered failed (ORC-298)
    DrvStopped --> [*]
```

## An event delivered

One event the polling service sends the orchestrator driver (POLL-40), for one session of the event's
project and one entry of that session's triggers, as its role's `triggers` were at its start (ORC-269,
ORC-270), kept in its run's record. The orchestrator driver wants and subscribes to every project with a live session that has
triggers (ORC-271, ORC-111). A session's branches (ORC-284) are the branch its run's record works on and
the run's target branch as the record keeps it (SET-88): a name, or the default-branch mark, for which
the orchestrator driver takes the branch the project's view, as last sent, marks as the default; the
first alone where the record keeps no target or the view marks no single default branch. An
orchestrator's session is matched on its own branches alone, never on those of the sessions it started.

```mermaid
stateDiagram-v2
    state "Event of the project" as Event
    state "Session's branches: its own, and its target (named, or the view's default branch)" as Branches
    state "Session's branches: its own alone" as OwnAlone
    state "Message filled (values tagged, cut, control-free) and sent at once, idle or mid-turn, once per trigger" as Sent
    state "Nothing sent, nothing resumed, the drop logged" as Dropped
    state "Entry skipped, warning logged" as Skipped
    state "Nothing for this session" as Nothing

    [*] --> Event
    Event --> Branches : the record names a target, or marks the default branch and the view marks exactly one (ORC-284, SET-88)
    Event --> OwnAlone : the record keeps no target, or the view marks no single default branch (ORC-284)
    Branches --> Sent : a live session, one of its branches the event's, an entry naming the event, each time it comes, nothing of it kept in the record (ORC-272, ORC-273, ORC-276, ORC-283)
    OwnAlone --> Sent : the same, on its own branch (ORC-272)
    Branches --> Dropped : an ended session, one of its branches the event's, an entry naming the event, nothing of it kept (ORC-274)
    OwnAlone --> Dropped : the same, on its own branch (ORC-274)
    Branches --> Skipped : the entry is malformed (ORC-275)
    OwnAlone --> Skipped : the entry is malformed (ORC-275)
    Branches --> Nothing : none of its branches, or no entry naming the event
    OwnAlone --> Nothing : another branch, or no entry naming the event
    Sent --> [*]
    Dropped --> [*]
    Skipped --> [*]
    Nothing --> [*]
```
