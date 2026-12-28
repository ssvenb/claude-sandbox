# The ca-certs plugin's model

`ca-certs.smt2` models this plugin's requirements: what its host stage finds as a run starts, and what the run's container then gets.
Each transition is labelled with its condition and the requirements whose clauses give it. Whatever else may stop a run at its start is one "other stop".

```mermaid
stateDiagram-v2
    state "Host stage checks" as Checks
    state "Run stopped with an error message" as Stopped
    state "Container starts with the certificates and their variables" as Up

    [*] --> Checks
    Checks --> Stopped : install.sh handed over no certificate (CA-04)
    Checks --> Up : a file that is no certificate skipped with a warning (CA-05), the others handed over (CA-02, CA-03)
    Stopped --> [*]
    Up --> [*]
```
