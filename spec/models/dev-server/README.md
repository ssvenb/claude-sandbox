# The dev-server plugin's model

`dev-server.smt2` models REQUIREMENTS.md's Plugins › dev-server and its subsections, and SECURITY.md's
Plugins › dev-server (SPEC-43). It covers how the sandbox starts or refuses a session for its branch's
demo lock and how the plugin's host stage checks its settings. It also covers what the run then has
(the server in the sandbox, the agent's tools, a demo container) and one thing that happens to the
demo: a file changes, its server is not running, a demoSetup command fails, or the run ends.

The diagram shows one session from its start to its end. Each transition is labelled with its
condition and the requirements whose clauses give it. What the demo container is given (DEV-54,
DEV-56, DEV-65, DEV-66, DEV-67, DEV-103), where its port is published (DEV-59), what the agent's code runs in
(DEV-64) and what the sandbox publishes (DEV-50) hold wherever the run goes, and are not drawn.

```mermaid
stateDiagram-v2
    state "Session asked for" as Asked
    state "Session refused, nothing started" as Refused
    state "Host stage checks" as Checks
    state "Run refused with an error message" as Stopped
    state "Sandbox without the project's server" as Plain
    state "Server in the sandbox, MCP tools given" as Serving
    state "Demo container running" as Demo
    state "Demo server restarted" as Restarted
    state "Demo removed, lock freed" as Ended

    [*] --> Asked : start or resume by the web UI, run.sh or the orchestrator
    Asked --> Refused : demo wanted, existing branch, lock held by a running session (DEV-83)
    Refused --> [*] : error names the holder (DEV-84), shown where asked, printed with status 1, or the tool's answer (DEV-85, DEV-86, DEV-87)
    Asked --> Checks : demo wanted, lock free or a branch of its own, lock given (DEV-81, DEV-82)
    Asked --> Checks : no demo wanted, no lock (DEV-89)
    Checks --> Stopped : run, agentHome, port, demoSetup or ignore malformed (DEV-94, DEV-95, DEV-97, DEV-98, DEV-105)
    Checks --> Stopped : role's demo not true or false (DEV-76)
    Checks --> Plain : no command, or run false (DEV-02, DEV-93)
    Checks --> Serving : command set, run not false (DEV-51, DEV-52)
    Serving --> Demo : role demo on, port set, run's container running (DEV-74, DEV-54), tied to the session (DEV-61)
    Serving --> [*] : role demo off or no port, no demo (DEV-75, DEV-100)
    Demo --> Demo : demoSetup first, a failed command warned (DEV-55, DEV-99)
    Demo --> Restarted : a file changes outside .git, node_modules, .venv, __pycache__, dist, not matched by ignore, not ignored by git (DEV-57)
    Demo --> Demo : a change under one of them, kept (DEV-57)
    Demo --> Demo : a change matched by ignore, or of a file git ignores, kept (DEV-106, DEV-107)
    Demo --> Restarted : a file changes that git ignores, but git cannot say so (DEV-108)
    Demo --> Restarted : server not running, tried again every 10 s (DEV-58)
    Restarted --> Demo
    Demo --> Ended : session ended, the demo container removed by the sandbox service, its link by the plugin (DEV-61, DEV-90)
    Ended --> [*]
    Plain --> [*]
    Stopped --> [*]
```
