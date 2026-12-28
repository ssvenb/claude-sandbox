# The claude agent's model

`claude.smt2` models this agent's requirements but its chat bridge's, which is [a model of its own](../../chat-bridge/README.md): one start of a run, from its host hook to
launching its CLI, with at most one request on its route. "No own credential" means that the profile sets no `auth` and nobody is signed in on the dashboard.

Each transition is labelled with its condition and the requirements whose clauses give it. What holds wherever the run goes on is not drawn: the credential stays out of the container (AGT-08), the routes allow only their listed paths (AGT-10),
the run's home holds nothing of the user's own (AGT-94), the connectors' entries are as stated (AGT-23, AGT-25, AGT-26).

```mermaid
stateDiagram-v2
    state "Credential and connectors" as Host
    state "Start stopped with an error message" as Stopped
    state "Routes declared, container gets proxied URLs and placeholder" as Routes
    state "No route of the agent's, the plugin's credentials" as NoRoute
    state "Launched in a terminal" as Terminal
    state "Chat bridge started" as Bridge
    state "Conversation carried on" as Carried
    state "New conversation" as New
    state "Request on the route" as Request
    state "Token refreshed, the agent service keeps it" as Refreshed
    state "Answered 502, saying to sign in again" as SignInAgain

    [*] --> Host
    Host --> Stopped : mcp malformed, a clash (AGT-86)
    Host --> Stopped : mcp names what does not exist (AGT-32)
    Host --> Stopped : a connector named, no login or listing fails (AGT-21, AGT-22)
    Host --> Stopped : on the login, not a complete one (AGT-85)
    Host --> Routes : claude-token or login (AGT-06, AGT-10, AGT-11, AGT-14), the mcp setting's alone (AGT-16, AGT-18, AGT-31)
    Host --> NoRoute : no own credential, a plugin's (AGT-06, AGT-15)
    Routes --> Terminal : no --chat (AGT-09)
    NoRoute --> Terminal : no --chat (AGT-09)
    Routes --> Bridge : --chat
    NoRoute --> Bridge : --chat
    Terminal --> Carried : resumed, the agent still has it (AGT-84)
    Bridge --> Carried : resumed, the agent still has it (AGT-84)
    Terminal --> New : not resumed, or it is gone (AGT-84)
    Bridge --> New : not resumed, or it is gone (AGT-84)
    Carried --> Request
    New --> Request
    Request --> Refreshed : the login's token lapses within 5 min (AGT-12), a new sign-in taken within 2 s (AGT-13)
    Request --> SignInAgain : the login's refresh fails (AGT-91)
    Refreshed --> [*]
    SignInAgain --> [*]
    Carried --> [*]
    New --> [*]
    Stopped --> [*]
```

The agent appends the briefing to its system prompt and passes the task as its first message, each only where there is one (AGT-09).
