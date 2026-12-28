# The mirror's model

`mirror.smt2` models what the sandbox service does with a run's mirror of `/workspace`, from the run's start to its end. Each transition is labelled with its condition and the requirements whose clauses give it.

```mermaid
stateDiagram-v2
    state "Host stages start, left-over mirrors removed" as Staged
    state "No mirror" as NoMirror
    state "Run stopped with an error message" as Stopped
    state "New mirror mounted at /workspace" as Made
    state "Resumed run's mirror emptied and mounted" as Reused
    state "Container running, mirror's path handed on" as Running
    state "Mirror removed" as Removed
    state "Mirror left for the next run's start" as Left
    state "sudo rm -rf hint said" as Hint

    [*] --> Staged : the run opens, mirrors of runs with no running session in the same HOME's session daemon removed (MIR-11, MIR-05)
    Staged --> NoMirror : no plugin asks (MIR-02)
    Staged --> Made : a plugin asks, no resumed run's directory (MIR-01, MIR-02)
    Staged --> Reused : a plugin asks in a resumed run, its directory there (MIR-03)
    Reused --> Stopped : it cannot be emptied (MIR-10, MIR-05)
    Made --> Running : handed as a volume (MIR-08)
    Reused --> Running : handed as a volume (MIR-08)
    Running --> Removed : container gone, ended, failed, interrupted or killed (MIR-04)
    Running --> Left : the run's job killed (SBX-05), no on_exit hook
    Removed --> Hint : not everything could be removed (MIR-05)
    NoMirror --> [*]
    Stopped --> [*]
    Removed --> [*]
    Hint --> [*]
    Left --> [*]
```
