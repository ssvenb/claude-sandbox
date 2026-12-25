# The agents' model

`agents.smt2` models REQUIREMENTS.md's Agents, › The agent interface, › claude, › claude › MCP servers,
› copilot and › deepseek, and SECURITY.md's Agents › copilot and › deepseek (SPEC-34). It covers one
start of a run with the claude, copilot or deepseek agent, from loading its `agent.py` to launching its
CLI, with at most one request on a claude route. It also covers one of the agent's hooks that run
outside a run. The claude agent's chat bridge is [its own model](../chat-bridge/README.md) (SPEC-35).

Each transition is labelled with its condition and the requirements whose clauses give it. "No own
credential" means the profile sets no `auth` and `homeMount` is off. What holds wherever the run goes on
is not drawn:

- the credential stays out of the container (AGT-08, AGT-36, AGT-65);
- the routes allow only their listed paths (AGT-10, AGT-43, AGT-60);
- the token goes to Copilot's part of GitHub alone (AGT-49);
- the copilot home is copied, kept and never copied back (AGT-38..AGT-42);
- the dsh home is kept (AGT-62);
- the MCP servers' entries are as stated (AGT-23, AGT-25, AGT-26, AGT-28, AGT-30, AGT-51).

The refusals that Settings gives (SET-04, SET-10, SET-68) belong to the agent settings' model, and
appear here as "another model's stop".

```mermaid
stateDiagram-v2
    state "Loading agent.py" as Load
    state "Home hooks, before the plugins' host stages" as Home
    state "Host hooks, after the plugins' host stages" as Host
    state "Start stopped with an error message" as Stopped
    state "claude: credential and MCP servers" as Claude
    state "copilot: credential and Copilot API" as Copilot
    state "deepseek: API URL and key" as Deepseek
    state "Routes declared, container gets proxied URLs and placeholder" as Routes
    state "No route of the agent's, the plugin's credentials" as NoRoute
    state "Launched in a terminal" as Terminal
    state "Chat bridge started" as Bridge
    state "Refused, exit status 1" as Refused
    state "Conversation carried on" as Carried
    state "New conversation" as New
    state "Request on a claude route" as Request
    state "Token refreshed and written back" as Refreshed
    state "Stale token sent as it is" as AsIs
    state "Hook outside a run" as Outside
    state "Hooks run" as HooksRun
    state "Reported failed; signed in / run deleted all the same" as Failed

    [*] --> Load : a run starts
    [*] --> Outside : a sign-in succeeded, or a run deleted for good (its last session deleted and nothing keeping it, or the sweep, SVC-53, SVC-57)
    Outside --> HooksRun : hooks registered (AGT-78, AGT-79)
    HooksRun --> Failed : a hook raises (AGT-81)
    HooksRun --> [*]
    Failed --> [*]

    Load --> Stopped : no register(api), it or a hook raises or dies (AGT-80)
    Load --> Stopped : a home.sh, host.sh, after-sign-in.sh or forget-run.sh (AGT-83)
    Load --> Home : register(api) gave the hooks (AGT-74, AGT-75)
    Home --> Host : every plugin's host stage done (AGT-76)
    Host --> Stopped : another model's stop (SET-04, SET-10, SET-68)
    Host --> Claude : agent claude
    Host --> Copilot : agent copilot
    Host --> Deepseek : agent deepseek

    Claude --> Stopped : mcp malformed, a server of no known kind, a clash (AGT-86)
    Claude --> Stopped : mcp names what does not exist (AGT-32)
    Claude --> Stopped : a connector named, no login or listing fails (AGT-21, AGT-22)
    Claude --> Stopped : on the login, none in .credentials.json (AGT-85)
    Claude --> Routes : claude-token or login (AGT-06, AGT-10, AGT-11, AGT-14), the mcp setting's alone (AGT-16, AGT-18, AGT-31)
    Claude --> NoRoute : no own credential, a plugin's (AGT-06, AGT-15)

    Copilot --> Stopped : on the login, no plain-text one (AGT-47)
    Copilot --> Routes : copilot-token or login (AGT-33, AGT-43, AGT-44, AGT-46, AGT-48), Copilot API GitHub names, else the standard one (AGT-44, AGT-45)
    Copilot --> NoRoute : no own credential, a plugin's (AGT-33, AGT-50)

    Deepseek --> Stopped : apiUrl not http(s) (AGT-66)
    Deepseek --> Stopped : no auth, no plugin's credentials (AGT-53)
    Deepseek --> Routes : an api-key (AGT-52, AGT-60, AGT-61)
    Deepseek --> NoRoute : no auth, a plugin's (AGT-52, AGT-88)

    Routes --> Terminal : claude or copilot, no --chat (AGT-09, AGT-37)
    NoRoute --> Terminal : claude or copilot, no --chat (AGT-09, AGT-37)
    Routes --> Bridge : --chat (AGT-54 for deepseek)
    NoRoute --> Bridge : --chat (AGT-54 for deepseek)
    Routes --> Refused : deepseek without --chat (AGT-55)
    NoRoute --> Refused : deepseek without --chat (AGT-55)

    Terminal --> Carried : resumed, the agent still has it (AGT-84, AGT-87)
    Bridge --> Carried : resumed, the agent still has it (AGT-84, AGT-87, AGT-63), no replay for deepseek (AGT-64)
    Terminal --> New : not resumed, or it is gone (AGT-84, AGT-87)
    Bridge --> New : not resumed, or it is gone (AGT-84, AGT-87, AGT-63), deepseek on the model named, else dsh's own model with a warning (AGT-56, AGT-57)

    Carried --> Request
    New --> Request
    Request --> Refreshed : the login's token lapses within 5 min (AGT-12), a new sign-in taken within 2 s (AGT-13)
    Request --> SignInAgain : the login's refresh fails, 502 saying to sign in to Claude again (AGT-91, CPX-06)
    Request --> Refreshed : an MCP server's token lapses, a refresh token, the refresh works (AGT-29)
    Request --> AsIs : the MCP server's refresh fails (AGT-29)
    Refreshed --> [*]
    AsIs --> [*]
    SignInAgain --> [*]
    Carried --> [*]
    New --> [*]
    Refused --> [*]
    Stopped --> [*]
```

How the copilot agent launches (AGT-37): `-i` carries the briefing followed by the task, or by a
request to wait where there is no task, or the task alone, and is left out where there is neither.
The claude agent (AGT-09) appends the briefing to its system prompt and passes the task as its first
message, each only where there is one.
