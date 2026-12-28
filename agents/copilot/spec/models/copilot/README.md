# The copilot agent's model

`copilot.smt2` models this agent's requirements, its security requirement among them: one start of a run, from its host hook to launching its CLI.
"No own credential" means that the profile sets no `auth` and nobody is signed in on the dashboard.

Each transition is labelled with its condition and the requirements whose clauses give it. What holds wherever the run goes on is not drawn: the credential stays out of the container (AGT-36), the routes allow only their listed paths (AGT-43),
the token goes to Copilot's part of GitHub alone (AGT-49), the run's home holds nothing of the user's own (AGT-95) and is kept (AGT-38, AGT-39).

```mermaid
stateDiagram-v2
    state "Credential and Copilot API" as Host
    state "Start stopped with an error message" as Stopped
    state "Routes declared, container gets proxied URLs and placeholder" as Routes
    state "No route of the agent's, the plugin's credentials" as NoRoute
    state "Launched in a terminal" as Terminal
    state "Chat bridge started" as Bridge
    state "Conversation carried on" as Carried
    state "New conversation" as New

    [*] --> Host
    Host --> Stopped : on the login, no plain-text one (AGT-47)
    Host --> Routes : copilot-token or login (AGT-33, AGT-43, AGT-44, AGT-46, AGT-48), Copilot API GitHub names, else the standard one (AGT-44, AGT-45)
    Host --> NoRoute : no own credential, a plugin's (AGT-33, AGT-50)
    Routes --> Terminal : no --chat (AGT-37)
    NoRoute --> Terminal : no --chat (AGT-37)
    Routes --> Bridge : --chat
    NoRoute --> Bridge : --chat
    Terminal --> Carried : resumed, the agent still has it (AGT-87)
    Bridge --> Carried : resumed, the agent still has it (AGT-87)
    Terminal --> New : not resumed, or it is gone (AGT-87)
    Bridge --> New : not resumed, or it is gone (AGT-87)
    Carried --> [*]
    New --> [*]
    Stopped --> [*]
```

In a terminal `-i` carries the briefing followed by the task, or by a request to wait where there is no task, or the task alone, and is left out where there is neither (AGT-37).
