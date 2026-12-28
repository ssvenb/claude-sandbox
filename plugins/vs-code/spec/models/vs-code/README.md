# The vs-code plugin's model

`vs-code.smt2` holds the marks of this plugin's requirements that are no outcome of a model: where its data and the run's mirror lie (VSC-02, among them).
What happens when VS Code is opened for a run is in the root's model `web-access`.

```mermaid
stateDiagram-v2
    state "The run's mirror and VS Code's data in the stack's volume" as Kept

    [*] --> Kept : wherever the run goes (VSC-02)
    Kept --> [*]
```
