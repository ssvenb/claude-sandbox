# The project-setup plugin's model

`project-setup.smt2` models this plugin's requirements: how the project's tools are built into the image, and its setup commands at boot.
Each transition is labelled with its condition and the requirements whose clauses give it. Which recipes and packages are built in (PS-02, PS-06, PS-07) and what Node the agent's PATH has (PS-03, PS-04) hold wherever the run goes, and are not drawn.

```mermaid
stateDiagram-v2
    state "Host stage checks" as Checks
    state "Run stopped with an error message" as Stopped
    state "Image built" as Built
    state "Setup commands run" as Setup
    state "Agent working" as Working

    [*] --> Checks
    Checks --> Stopped : npm without node, a malformed setting (PS-05, PS-10)
    Checks --> Built : node warning where setup calls it unset (PS-13)
    Built --> Stopped : Node release without a build or failing its checksum (PS-14)
    Built --> Setup
    Setup --> Working : in order (PS-08), failures briefed and the boot goes on (PS-11), success briefed (PS-12)
    Stopped --> [*]
    Working --> [*]
```
