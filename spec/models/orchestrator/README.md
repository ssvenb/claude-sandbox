# The orchestrator's model

`orchestrator.smt2` models REQUIREMENTS.md's Plugins › orchestrator, › Orchestrator runs, › Tools,
› Delegation service and › Sessions it starts, and SECURITY.md's Plugins › orchestrator (SPEC-36):
how a run of a role with the orchestrator plugin starts, how the delegation service checks and answers
the requests on the run's socket, how a `wait_sessions` call is answered, and what becomes of the run's
socket and its sessions as it ends, and of the sockets as the service starts again.

The diagrams show one orchestrator run, one request on its socket, one `wait_sessions` call and one
start of the delegation service. Each transition is labelled with its condition and the requirements
whose clauses give it. What the sessions run with (ORC-67, ORC-70), how the lists and the web UI show
them (ORC-69, ORC-78) and the tokens and settings of the run (ORC-52..54) hold throughout, and are not
drawn.

## A run and its socket

```mermaid
stateDiagram-v2
    state "run.sh or the start box" as Asked
    state "Plugin off" as Off
    state "Group run, not an orchestrator" as Plain
    state "Orchestrator run starting (empty /workspace)" as Starting
    state "Stopped with an error message" as Stopped
    state "Asking the delegation service" as Asking
    state "Running, socket mounted read-only at /run/delegation" as Running
    state "Ended: socket closed, sessions run on" as Ended
    state "Deleted: socket closed, sessions deleted" as Deleted

    [*] --> Asked
    Asked --> Off : enabled not set (ORC-01) or false (ORC-03)
    Off --> Plain : --group (ORC-51)
    Asked --> Stopped : --project as a role with the orchestrator for its group (ORC-157)
    Asked --> Starting : --group as such a role (ORC-50, ORC-51), or the start box (ORC-74), plugin on (ORC-03)
    Starting --> Stopped : maxSessions or roles invalid (ORC-160)
    Starting --> Stopped : the service's directory (under HOME) not the user's alone, not connected (ORC-87)
    Starting --> Asking : otherwise (ORC-61)
    Asking --> Stopped : the service does not answer, how to start it named (ORC-63)
    Asking --> Running : it answers: the run's socket mounted (ORC-61, ORC-56)
    Running --> Running : a request (below)
    Running --> Ended : stopped, its agent exits or it fails: the plugin closes it (ORC-62, ORC-71)
    Running --> Ended : host stage gone: the service closes it within 10 s (ORC-77, ORC-71)
    Running --> Deleted : the user deletes it (ORC-103)
    Ended --> Running : resumed, the same run id: list_sessions holds its sessions (ORC-72)
    Plain --> [*]
    Stopped --> [*]
    Ended --> [*]
    Deleted --> [*]
```

## A request on the socket

```mermaid
stateDiagram-v2
    state "Request" as Request
    state "Refused" as Refused
    state "Session started" as Started
    state "Session started again" as Restarted
    state "Nothing changed" as Same
    state "Session deleted, branch and pull request kept" as Gone
    state "wait_sessions (below)" as Wait
    state "create_branch or merge_pull_request (below)" as Forge

    [*] --> Request
    Request --> Refused : no tool, wrong arguments, empty or too long text, bad ids or names (ORC-159)
    Request --> Refused : bad branch, base or target (ORC-82), effort (ORC-85) or timeout (ORC-101)
    Request --> Refused : start_session with both a branch and a base (ORC-178)
    Request --> Refused : a session it did not start (ORC-65)
    Request --> Refused : start or resume: project not the group's, or role its own, an orchestrator for the group, or not in roles (ORC-65, ORC-73)
    Request --> Refused : start, or resume of an ended session, with maxSessions running (ORC-65)
    Request --> Started : start_session allowed (ORC-73), on its branch (ORC-81), cut from its base (ORC-176), aimed at its target (ORC-177), at its effort (ORC-84)
    Request --> Restarted : resume_session of an ended session, allowed (ORC-80), with its base and target (ORC-179), at its effort unless the composer picked one (ORC-86)
    Request --> Same : resume_session of a running session (ORC-80)
    Request --> Gone : delete_session (ORC-94, ORC-95)
    Request --> Wait : wait_sessions
    Request --> Forge : create_branch or merge_pull_request
    Forge --> [*]
    Refused --> [*]
    Started --> [*]
    Restarted --> [*]
    Same --> [*]
    Gone --> [*]
    Wait --> [*]
```

## create_branch and merge_pull_request

The orchestrator's integration branch on a project is the branch of the project's repo named as the
orchestrator run's own branch (ORC-180). The delegation service has the polling service run the
github plugin's actions for both tools, with the project's `hostTokens` token (ORC-183, GH-26), which
it never hands to the orchestrator (ORC-192); it creates no other branch and moves, resets or deletes
none (ORC-191).

```mermaid
stateDiagram-v2
    state "Request" as FReq
    state "Refused, nothing changed" as FRefused
    state "Asking GitHub" as Asking
    state "GitHub's answer passed on, nothing changed" as GhError
    state "Integration branch created at the default branch's head" as Created
    state "Branch existed, answered, unchanged" as Existed
    state "Merged with a merge commit at the checked head" as Merged
    state "Merged already, answered, unchanged" as Already

    [*] --> FReq
    FReq --> FRefused : wrong shape (ORC-159), or project not the group's (ORC-65)
    FReq --> FRefused : no repo, no github plugin or no hostTokens github-app token (ORC-184)
    FReq --> FRefused : merge, number not from 1 to 2147483647 (ORC-185)
    FReq --> Asking : otherwise
    Asking --> GhError : GitHub refuses or does not answer (ORC-189)
    Asking --> Created : create_branch, the branch not on the repo (ORC-181)
    Asking --> Existed : create_branch, the branch on the repo already (ORC-182)
    Asking --> FRefused : merge, base not the integration branch, the default branch among them (ORC-190)
    Asking --> Already : merge, base the integration branch, merged already (ORC-187)
    Asking --> FRefused : merge, not merged, and closed, a draft, CI not passing or not approved (ORC-188)
    Asking --> Merged : merge, base the integration branch, open, ready, CI passing, approved (ORC-186)
    FRefused --> [*]
    GhError --> [*]
    Created --> [*]
    Existed --> [*]
    Merged --> [*]
    Already --> [*]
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
    Called --> Changes : a session changed since the previous answer, at once (ORC-99, ORC-98)
    Called --> Previous : within 2 s of the last counted answer, nothing called between, none changed, at once (ORC-112, ORC-113)
    Called --> Blocking : otherwise (ORC-96, ORC-100)
    Blocking --> Changes : a session changes (ORC-96, ORC-98)
    Blocking --> Empty : the timeout passes (ORC-96, ORC-98)
    Blocking --> Empty : a newer wait is called, changes left to it (ORC-158)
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
    SvcStart --> SvcStopped : another service answers there (ORC-161)
    SvcStart --> Serving : otherwise (ORC-58), each run it had opened: socket opened again where its host stage runs, closed where not (ORC-64)
    SvcStopped --> [*]
```
