# The agent interface's model

`agent-interface.smt2` models what this interface says of any agent: one start of a run, from loading the agent's `agent.py` to its host hooks, and one of its hooks
that run outside a run. Each transition is labelled with its condition and the requirements whose clauses give it. What an agent does then is that agent's model's.

```mermaid
stateDiagram-v2
    state "Loading agent.py" as Load
    state "Home hooks, before the plugins' host stages" as Home
    state "Host hooks, after the plugins' host stages" as Host
    state "Start stopped with an error message" as Stopped
    state "Hook outside a run" as Outside
    state "Hooks run" as HooksRun
    state "Reported failed, signed in or run deleted all the same" as Failed

    [*] --> Load : a run starts
    [*] --> Outside : a sign-in succeeded, or a run deleted for good (its last session deleted and nothing keeping it, or the sweep)
    Outside --> HooksRun : hooks registered (AGT-78, AGT-79)
    HooksRun --> Failed : a hook raises (AGT-81)
    HooksRun --> [*]
    Failed --> [*]
    Load --> Stopped : no register(api), it or a hook raises or dies (AGT-80)
    Load --> Stopped : a home.sh, host.sh, after-sign-in.sh or forget-run.sh (AGT-83)
    Load --> Home : register(api) gave the hooks (AGT-74, AGT-75)
    Home --> Host : every plugin's host stage done (AGT-76)
    Host --> [*]
    Stopped --> [*]
```
