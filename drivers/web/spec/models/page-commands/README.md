# The page commands' model

`page-commands.smt2` models what the web UI server does when a page asks it for a plugin's page command for a run. Each transition is labelled with its condition and the requirements whose clauses give it.

```mermaid
stateDiagram-v2
    state "Page asks for a command" as Ask
    state "Command run for the run" as Runs
    state "JSON answered" as Json
    state "No result" as None

    [*] --> Ask
    Ask --> None : the run has no mirror (MIR-09)
    Ask --> None : not declared, or an argument it does not take, or none it takes (MIR-13)
    Ask --> Runs : declared, the run has a mirror (MIR-07)
    Runs --> Json : prints JSON within 20 s (MIR-07)
    Runs --> None : cannot start, longer than 20 s or no JSON (MIR-12)
    Json --> [*]
    None --> [*]
```
