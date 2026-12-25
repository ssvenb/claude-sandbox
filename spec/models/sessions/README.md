# Sessions model

`sessions.smt2` is the formal model of SPEC-26: one call of `run.sh` and the sessions of the session daemon it starts, attaches to, stops and lists, covering the sections *Installation and running › Sessions* and *Installation and running › Host prerequisites* of `REQUIREMENTS.md`.

```mermaid
stateDiagram-v2
    state "run.sh called" as Call
    state "Started" as Started
    state "Attached" as Attached
    state "Detached (running)" as Running
    state "Ended" as Ended
    state "Removed" as Removed
    state "exit 0" as Exit0
    state "exit 1 (error)" as Exit1
    state "exit: the session's status" as ExitSession
    state "exit: the run's status" as ExitRun

    [*] --> Call
    Call --> Exit1: run / --attach without a terminal (INST-07)
    Call --> Exit1: --attach / --stop of an unknown id (INST-112)
    Call --> Exit1: run / --attach of a web UI session, says it opens in the web UI (INST-113)
    Call --> Started: run, no live session of that run (INST-01)
    Call --> Attached: run, its session live (INST-116)
    Call --> Attached: --attach of a known session (INST-03)
    Call --> Exit0: --list prints the sessions (INST-110), an orchestrator's run on a project with that project (INST-143)
    Call --> ExitRun: --chat, prints the session's id, then what the run said outside its conversation (INST-111)
    Call --> ExitRun: --chat, refused, another run of the run id is open (INST-147)
    Call --> Removed: --stop of a known session (INST-06)

    Started --> Attached: attaches the terminal (INST-01)
    Started --> Ended: refused, another run of the run id is open (INST-147)
    Started --> Started: another run of the run id still ends, the first hook waits for that (INST-148)
    Attached --> Running: user detaches, Ctrl-P Ctrl-Q (INST-02)
    Attached --> Running: terminal closed (INST-02)
    Running --> Exit0: on detach, says how to attach again (INST-115)
    Running --> Attached: --attach (INST-03)
    Attached --> Ended: the session's run ends, or had ended already (INST-05, INST-44)
    Ended --> Removed: run.sh removes it (INST-114)
    Removed --> ExitSession: attached run.sh (INST-44)
    Removed --> Exit0: --stop (INST-06)

    Exit0 --> [*]
    Exit1 --> [*]
    ExitSession --> [*]
    ExitRun --> [*]
```

A closed terminal may take `run.sh` with it; the requirements give no exit status there.

Every call above reaches the one session daemon, at the sandbox service's address (INST-141, SVC-71), the sandbox service's own, in its container, which no process starts itself (INST-142). Neither has a transition of its own: the model takes the session daemon as one.
