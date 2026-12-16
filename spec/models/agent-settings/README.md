# The agent settings' model

`agent-settings.smt2` models REQUIREMENTS.md's Settings › Sandbox and agent settings, › Agent
profiles, › Model and reasoning effort and › Mounts and ownership, and SECURITY.md's Settings ›
Sandbox and agent settings (SPEC-29): which agent and profile the sandbox's run starts with, where
the agent's credentials come from, its home mount, CLI version, model and reasoning effort, and
whose uid the agent's user takes.

The diagram shows one start of the sandbox's run, whichever driver started it. Each transition is
labelled with its condition and the requirements whose clauses give it. The model and effort are
the claude agent's (deepseek's model is Agents › deepseek's); the credentials and the home mount are
the claude and copilot agents'. Refusals of the role's settings (SET-61, SET-64, SET-71) and of the
profiles (SET-47, SET-66, SET-56) end the run the same way as those shown.

```mermaid
stateDiagram-v2
    state "Picking the agent and profile" as Pick
    state "The group's agent and profile" as GroupPick
    state "The kept agent and profile" as KeptPick
    state "Run refused, naming why" as Refused
    state "Profile settled" as Profiled
    state "Home: copy of the agent's config mounted" as Mounted
    state "Home: left out" as LeftOut
    state "Credentials settled" as Creds
    state "CLI version settled" as Version
    state "Model and effort settled" as ModelEffort
    state "Agent running as node" as Running

    [*] --> Pick
    Pick --> GroupPick : not resumed (SET-48), or resumed and kept nothing (SET-73)
    Pick --> KeptPick : resumed, kept agent and profile (SET-54)
    GroupPick --> Profiled : agentProfile names one of the agent's profiles (SET-49), or none set, the defaults (SET-50)
    GroupPick --> Refused : agentProfile names no profile of the agent (SET-51)
    KeptPick --> Profiled : kept profile none, or the agent still has it (SET-54)
    KeptPick --> Refused : the agent no longer has the kept profile (SET-67)
    Profiled --> Refused : agent not shipped (SET-69), bad profile key or name (SET-66, SET-47)
    Profiled --> Mounted : homeMount on and homeDir a directory (SET-07, SET-11)
    Profiled --> LeftOut : homeMount off (SET-07, SET-11)
    Profiled --> Refused : homeMount on, homeDir no directory (SET-68)
    Mounted --> Creds : profile sets auth, its token (SET-03, SET-09), else the login through the proxy (SET-43, SET-44)
    LeftOut --> Creds : profile sets auth, its token (SET-03, SET-09), else a plugin's (SET-70)
    LeftOut --> Refused : no auth, no plugin provides credentials (SET-04, SET-10)
    Creds --> Version : agentVersion pinned, else the registry's latest (SET-02)
    Creds --> Version : registry silent 10 s, the image's version with a warning (SET-72)
    Version --> ModelEffort : not resumed, role's model else claude-opus-5-5 (SET-60), start_session's effort (ORC-84), else role's, else medium (SET-59)
    Version --> ModelEffort : resumed, last picked, else kept (SET-75), else role's current, else the effort the orchestrator started it with (ORC-86), else the defaults (SET-63, WEB-219)
    ModelEffort --> Running : node takes the uid of who runs it, root aside (SET-36, SET-74)
    Running --> [*]
    Refused --> [*]
```
