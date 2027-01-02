# Architecture of `agents/claude`

What it must do: [REQUIREMENTS.md](REQUIREMENTS.md), [SECURITY.md](SECURITY.md). How the components stand together: [the root's](../../../spec/ARCHITECTURE.md#layers).

## Parts

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart LR
  launch["launch.sh"] -- "terminal" --> cli["Claude Code"]
  launch -- "chat" --> chat["chat.mjs:<br/>the chat bridge"]
  chat --> sdk["Claude Agent SDK"]
  chat --> model["model.mjs:<br/>the model it starts on"]
  chat --> retry["retry.mjs:<br/>when a failed turn is tried again"]
```

## A failed turn

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart TB
  START(( ))
  Working(["<b>Working</b>"])
  Waiting(["<b>Waiting</b>"])
  Idle(["<b>Idle</b>"])
  START --> Working
  Working -- "the API failed (AGT-67)<br/>or a usage limit was<br/>reached (AGT-68, AGT-69)" --> Waiting
  Waiting -- "the time is up<br/>or the user sends a prompt<br/>(AGT-71)" --> Working
  Waiting -- "the user stops the agent<br/>(AGT-71, AGT-73)" --> Idle
  Working -- "the turn ended" --> Idle
  Idle -- "a prompt" --> Working
```
