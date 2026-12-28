# The agent-status plugin's model

`agent-status.smt2` models this plugin's requirements: what the terminal and the webhook hear of an agent's status. Each transition is labelled with its condition and the requirements whose clauses give it.

```mermaid
stateDiagram-v2
    state "Agent running" as Running
    state "Status told" as Told

    [*] --> Running
    Running --> Told : hook event, the terminal's agent_status (AST-02), silent without a terminal (AST-06)
    Told --> Told : session idle or waiting on the user, webhook POST generic or google-chat (AST-03, AST-04, AST-05)
    Told --> Told : the idle its start-up ends in, no POST (AST-03)
    Told --> [*]
```

The plugin runs for one agent alone (AST-01): for another the terminal is told nothing.
