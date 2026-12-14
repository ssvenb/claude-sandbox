# The orchestrator's model

`orchestrator.smt2` models REQUIREMENTS.md's Plugins › orchestrator, › Orchestrator runs, › Tools,
› Delegation service and › Sessions it starts, and SECURITY.md's Plugins › orchestrator (SPEC-36):
how a run whose role enables the orchestrator plugin starts or is refused, how the delegation service
opens, keeps and closes the run's socket, and how it answers one request on it, `wait_sessions` in
detail. The example roles' briefings have a model of their own (`../example-roles/`, SPEC-37).

Each transition is labelled with its trigger and the requirements whose clauses give it. What a
started session runs with (ORC-67, ORC-70, ORC-78, ORC-81, ORC-84) and how a resumed one picks its
effort (ORC-86) hold wherever a start or a resume is done, and are not drawn.

```mermaid
stateDiagram-v2
    state "Plugin not run" as Idle
    state "Run starting" as Starting
    state "Run stopped with an error message" as Stopped
    state "Socket open, mounted read-only at /run/delegation" as Open
    state "Checking the request" as Checking
    state "Refused: error result, nothing done" as Refused
    state "Done" as Done
    state "Waiting" as Waiting
    state "Answered" as Answered
    state "Wait ended unanswered" as Abandoned
    state "Socket closed, sessions run on" as Closed
    state "Sessions deleted, branches and pull requests kept" as Deleted

    [*] --> Idle : plugin not enabled for the role and group (ORC-01)
    [*] --> Starting : enabled (ORC-03); run.sh --group --role or the start box (ORC-51, ORC-74)
    Starting --> Stopped : a project's run, not the group's (ORC-157)
    Starting --> Stopped : maxSessions or roles invalid (ORC-160)
    Starting --> Stopped : /tmp directory not the user's alone, not connected (ORC-87)
    Starting --> Stopped : service not running (ORC-63)
    Starting --> Open : orchestrator run (ORC-50), socket opened (ORC-60, ORC-61, ORC-56)

    Open --> Checking : a tool's request (ORC-55)
    Checking --> Refused : shape (ORC-163), branch (ORC-82), effort (ORC-85), timeout (ORC-101)
    Checking --> Refused : project, role, foreign session, maxSessions (ORC-65, ORC-73)
    Checking --> Refused : question no longer open (ORC-161)
    Refused --> Open : ORC-162
    Checking --> Done : group, start, list, read (ORC-57), send, answer (ORC-79), stop, resume (ORC-80), delete (ORC-94, ORC-95)
    Done --> Open
    Checking --> Answered : wait, a waited session changed since it was last returned (ORC-99, ORC-98)
    Checking --> Answered : wait within 2 s of the last answer, nothing else asked (ORC-112, ORC-113)
    Checking --> Waiting : wait, nothing pending (ORC-96, ORC-100, ORC-159, ORC-110, ORC-111)
    Waiting --> Answered : a change (ORC-96, ORC-97, ORC-98)
    Waiting --> Answered : the timeout, an empty list (ORC-96, ORC-98)
    Waiting --> Answered : a newer wait, an empty list, changes kept (ORC-158)
    Waiting --> Abandoned : the agent gives up, changes kept (ORC-108, ORC-109)
    Answered --> Open
    Abandoned --> Open

    Open --> Closed : run over, the plugin asks (ORC-62, ORC-71)
    Open --> Closed : host stage gone, within 10 s (ORC-77, ORC-71)
    Open --> Open : service restarts, host stage still runs: reopened (ORC-64)
    Open --> Closed : service restarts, host stage gone (ORC-64)
    Closed --> Open : run resumed, lists its sessions again (ORC-72)
    Open --> Deleted : the user deletes the run (ORC-103)
    Closed --> Deleted : the user deletes the run (ORC-103)
    Idle --> [*]
    Stopped --> [*]
    Deleted --> [*]
```
