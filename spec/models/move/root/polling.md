# The polling model

`polling.smt2` models what the polling service does and what a plugin declares for it: REQUIREMENTS.md's Polling service, Plugins › The plugin interface, › The provider
interface and › No bash host side, and SECURITY.md's Polling service. It covers a plugin's host side as the sandbox loads it, the service's catalogs, calls and
requests, and the driver's asks for a provided operation (`views.provided`). The run's mirror and the page commands are models of their own, of the sandbox service
and of the web driver.

The first diagram shows one run: the sandbox's run, whichever driver started it. Each transition is labelled with its condition and the requirements whose clauses give it.

```mermaid
stateDiagram-v2
    state "Run starts" as Start
    state "Run stopped with an error message" as Stopped
    state "Plugins loaded" as Loaded
    state "Host stages start" as Staged

    [*] --> Start
    Start --> Stopped : an enabled plugin has a host.sh or web.sh (PLG-39)
    Start --> Stopped : register raises, a bad interval or timeout, or an operation or events source its manifest does not declare among it (PLG-16, PLG-24, PLG-26, PLG-57, PLG-68)
    Start --> Loaded : every register returns (PLG-14)
    Loaded --> Staged
    Staged --> Stopped : a host hook raises or calls die (PLG-22)
    Staged --> [*]
    Stopped --> [*]
```

The second diagram shows one project in the polling service, from a client's first ask to the loss
of its file.

```mermaid
stateDiagram-v2
    state "Not polled" as Idle
    state "Catalog being made" as Cataloging
    state "Catalog failed, view noted" as CatFailed
    state "Polled, not described yet" as Undescribed
    state "Polled, described" as Described
    state "Source call in the source's job worker" as Call
    state "Events function in the same worker, fn(previous, current)" as Events
    state "Worker ended" as WorkerEnded
    state "Dropped, subscribers told it is gone" as Gone

    [*] --> Idle
    Idle --> Cataloging : first get, subscribe, want, refresh or action of a project whose file the user's executor finds there (POLL-03, POLL-48)
    Cataloging --> CatFailed : a host.sh or web.sh (PLG-50), longer than 30 s (POLL-11), over 64 MiB (SEC-46), or another failure
    CatFailed --> Cataloging : 60 s later or a file changed (POLL-30), logged once per reason (POLL-26)
    Cataloging --> Undescribed : catalog in, a plugin whose register raised left out with a note (PLG-17)
    Undescribed --> Call : each source at once, a new worker where none runs (POLL-03, POLL-10, POLL-33)
    Described --> Call : due at the shortest of its interval and the open wants, clamped to 2..3600 s, a new worker where none runs (POLL-06, POLL-07, POLL-08, POLL-33)
    Call --> Described : answered, its part composed in priority order, then the map filters, the source said to have succeeded (PLG-23, POLL-13, PLG-31, POLL-39)
    Call --> Events : answered, the source has an events function and a previous result, kept across a new catalog: fn(previous, current) (POLL-40, POLL-41, PLG-69)
    Call --> Described : answered, the source has an events function but no previous result (a restart, a first poll, a new source): a baseline, no call, no event (POLL-41)
    Events --> Described : each declared event sent once to the project's subscribers, an undeclared one dropped and logged (POLL-40, POLL-42)
    Events --> Described : it raises, runs past the timeout or returns no list of events: none sent, a note (POLL-43)
    Call --> Described : failed, its worker dead, killed at its timeout or over 64 MiB (that worker alone), last result kept with a note, the source said to have failed, next call to a new worker (POLL-11, POLL-12, POLL-35, POLL-39, SEC-46)
    Described --> WorkerEnded : no open want names a source whose worker runs no call (POLL-37)
    WorkerEnded --> Described
    Described --> Cataloging : its file, its group's or this machine's settings changed, later calls going to new workers, old ones ending once their calls return (POLL-05, POLL-34)
    Described --> Gone : the user's executor says its file is gone, its sources' workers ended (POLL-03, POLL-27, POLL-38)
    Undescribed --> Gone : the user's executor says its file is gone, its sources' workers ended (POLL-27, POLL-38)
    Gone --> [*]
```

A catalog and an action each run in a job of their own that ends when it returns; a source's calls
run one at a time in that source's long-lived job worker (POLL-10), each a job of the user's executor
(POLL-31). The executor looks for what was left behind, among the job's own descendants, only when a job or
worker ends or is killed (POLL-36), and every worker ends when the service's daemon exits (POLL-38).

A project with no source is described once its catalog is in (POLL-15). A map filter that fails leaves
its items as they were, with a note (PLG-51). A status command declared with `api.on_status` wins
over one a source returns (PLG-40).

The third diagram shows one client's connection and its requests.

```mermaid
stateDiagram-v2
    state "Connected, hello due" as Hello
    state "Served" as Served
    state "Refused, connection ended" as Ended
    state "Request refused, naming which" as Refused
    state "Answered" as Answered

    [*] --> Hello : a client connects to the user's one service, its systemd unit (POLL-01)
    Hello --> Served : hello answered
    Served --> Ended : a request line over 1 MiB (SEC-44)
    Served --> Refused : a project that there is not, as the stack's executor finds, a plugin not enabled, a source or action not registered (POLL-19, POLL-25, POLL-48)
    Served --> Refused : an action's argument over 64 KiB (SEC-45)
    Served --> Answered : get, the view as last composed (POLL-14)
    Served --> Answered : subscribe, the view, then each change (POLL-16)
    Served --> Answered : refresh, the view once its calls ended and it is composed (POLL-17)
    Served --> Answered : refresh, still composing 15 s later, the view as it is with a note (POLL-29)
    Served --> Answered : action, done or failed and why, then the plugin's sources called (POLL-18)
    Refused --> Served
    Answered --> Served
    Served --> [*] : connection closed, its wants end (POLL-07)
    Ended --> [*]
```

The service runs as the user's systemd unit and does not exit when idle (POLL-01). It refuses to start where
its address is not a loopback address or is in use (POLL-23).

The fourth diagram shows the driver asking for a provided operation on a project (`views.provided`,
such as the orchestrator driver's `forge.create-branch` or `forge.merge`).

```mermaid
stateDiagram-v2
    state "Asked for an operation on a project" as Asked
    state "Provider's function run as an action" as Running
    state "Declared fields answered" as Answered
    state "None provides it, nothing run" as NoneProv
    state "Configuration error naming the plugins, nothing run" as ConfigError
    state "Provider failed, with its message or the bad field" as Failed

    [*] --> Asked
    Asked --> NoneProv : no enabled plugin provides it (PLG-59)
    Asked --> ConfigError : more than one enabled plugin provides it (PLG-60)
    Asked --> Running : exactly one enabled plugin provides it (PLG-58)
    Running --> Answered : its answer has the shape its plugin's manifest declares (PLG-58, PLG-55, PLG-68)
    Running --> Failed : a declared field missing or of another type (PLG-61)
    Running --> Failed : it raises, says it failed or is killed at its timeout (PLG-62)
    NoneProv --> [*]
    ConfigError --> [*]
    Answered --> [*]
    Failed --> [*]
```
