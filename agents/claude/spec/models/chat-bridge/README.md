# The chat bridge's model

`chat-bridge.smt2` models REQUIREMENTS.md's Agents › claude › Chat bridge (SPEC-35). It covers one turn
of the claude agent in a web chat that has ended, the retry the chat bridge sets for it, and what the
user does while that retry is pending.

Each transition is labelled with its condition and the requirements whose clauses give it. The chat's
warning, which names the reason and when the next try is (AGT-70), goes with every retry set.

```mermaid
stateDiagram-v2
    state "Turn ended" as Ended
    state "Retry pending, status working" as Pending
    state "Agent prompted to carry on" as Prompted
    state "Retry cancelled, user's prompt runs" as ByPrompt
    state "Retry cancelled, status idle" as ByStop

    [*] --> Ended
    Ended --> [*] : done, or ended early for another reason
    Ended --> Pending : the API failed, 2 min after the turn ended (AGT-67, AGT-70, AGT-72)
    Ended --> Pending : a usage limit with a future reset, 1 min after the reset (AGT-68, AGT-70, AGT-72)
    Ended --> Pending : a usage limit with no reset or a past one, 30 min after the turn ended (AGT-69, AGT-70, AGT-72)
    Pending --> Prompted : its time comes
    Pending --> ByPrompt : the user sends a prompt (AGT-71)
    Pending --> ByStop : the user stops the agent (AGT-71, AGT-73)
    Prompted --> [*]
    ByPrompt --> [*]
    ByStop --> [*]
```
