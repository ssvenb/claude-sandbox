# The deepseek agent's model

`deepseek.smt2` models this agent's requirements, its security requirement among them: one start of a run, from its host hook to launching its CLI.

Each transition is labelled with its condition and the requirements whose clauses give it. What holds wherever the run goes on is not drawn: the key stays out of the container (AGT-65), the routes allow only their listed paths (AGT-60), the dsh home is kept (AGT-62).

```mermaid
stateDiagram-v2
    state "API URL and key" as Host
    state "Start stopped with an error message" as Stopped
    state "Routes declared, container gets proxied URLs and placeholder" as Routes
    state "No route of the agent's, the plugin's credentials" as NoRoute
    state "Chat bridge started" as Bridge
    state "Refused, exit status 1" as Refused
    state "Conversation carried on" as Carried
    state "New conversation" as New

    [*] --> Host
    Host --> Stopped : apiUrl not http(s) (AGT-66)
    Host --> Stopped : no auth, no plugin's credentials (AGT-53)
    Host --> Routes : an api-key (AGT-52, AGT-60, AGT-61)
    Host --> NoRoute : no auth, a plugin's (AGT-52, AGT-88)
    Routes --> Bridge : --chat (AGT-54)
    NoRoute --> Bridge : --chat (AGT-54)
    Routes --> Refused : without --chat (AGT-55)
    NoRoute --> Refused : without --chat (AGT-55)
    Bridge --> Carried : resumed, the agent still has it (AGT-63), no replay (AGT-64)
    Bridge --> New : not resumed, or it is gone (AGT-63), on the model named, else dsh's own model with a warning (AGT-56, AGT-57)
    Carried --> [*]
    New --> [*]
    Refused --> [*]
    Stopped --> [*]
```
