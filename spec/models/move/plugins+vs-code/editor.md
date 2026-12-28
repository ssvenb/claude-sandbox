# The editor's model

`editor.smt2` models what this plugin's REQUIREMENTS.md and SECURITY.md say of a run's VS Code in the web
UI (SPEC-39): what the web UI server answers a request for it, and how it opens, starts and goes. How a
request gets past the web UI server's checks of its Host and Origin, the web UI's model says.

Each situation is one event, and the diagrams show one event each. Each transition is labelled with its
condition and the requirements whose clauses give it. Some facts hold wherever their event happens, and are
not drawn. A started VS Code runs in a container of the run's own, as the user, with no capabilities, on a
network of its own that leads nowhere outside, with the web UI's container alone, and cannot open a
connection to the host (SEC-131). It sees only the run's mirror, its own data and what the plugin hands it
(WEB-109, WEB-111, WEB-142, WEB-113), opens in restricted mode (WEB-114), has its AI chat off (WEB-115) and
listens on a port that answers only with the web UI server's secret (WEB-116).

## A request for a run's VS Code

```mermaid
stateDiagram-v2
    state "Request under /plugins/vs-code/, let through" as Vsc
    state "Relayed to VS Code, sign-in cookies removed" as VscOk
    state "Answered 502 with the reason" as Vsc502
    state "Answered 503, Retry-After 5" as Vsc503

    [*] --> Vsc
    Vsc --> VscOk : its server answers (WEB-143)
    Vsc --> Vsc502 : no run, no running session of it, plugin off, server exits (WEB-252)
    Vsc --> Vsc503 : a session of the run runs, view not come within 20 s (WEB-253)
    VscOk --> [*]
    Vsc502 --> [*]
    Vsc503 --> [*]
```

## A run's VS Code, from its button to its end

```mermaid
stateDiagram-v2
    state "No VS Code button" as NoButton
    state "VS Code button clicked" as Clicked
    state "Tab of the run's own shows VS Code" as Shown
    state "Tab closed, error shown" as Closed
    state "Server started" as Started
    state "Server stopped, data directory removed" as Removed

    [*] --> NoButton : the session has ended (WEB-328), or its agent is not ready yet (WEB-334)
    [*] --> Clicked : vs-code enabled, run mirrored, the session runs and its agent is ready (WEB-108)
    Clicked --> Shown : its server answers without an error (WEB-108)
    Clicked --> Closed : its server answers with an error (WEB-251)
    Shown --> Closed : the session's page goes with its session (WEB-254)
    [*] --> Started : first request for the run's VS Code while a session of it runs and none of its servers does, image built where stale (WEB-110)
    Started --> Removed : run's last session deleted while the server runs, its container gone with the session before (WEB-112)
    NoButton --> [*]
    Shown --> [*]
    Closed --> [*]
    Removed --> [*]
```
