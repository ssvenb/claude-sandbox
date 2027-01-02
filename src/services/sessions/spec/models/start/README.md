# A session's start

One start or resume that a driver asks for ([start.smt2](start.smt2)).

```mermaid
stateDiagram-v2
  [*] --> Planned : started or resumed (SBX-67)
  [*] --> Conflict : a session of the run runs (SBX-69)
  Planned --> Ended : refused (SBX-68, SBX-78)
  Planned --> Minted : its tokens are there
  Planned --> Ended : a token cannot be minted (SBX-68)
  Minted --> Built : the image is there or built (INST-31)
  Minted --> Ended : a package or a build command fails (SBX-74)
  Built --> Container : its sidecars are ready (SBX-67)
  Built --> Ended : one is not (SBX-68)
  Container --> Working : the start commands ran (SBX-75), or one that only warns failed (SBX-76)
  Container --> Ended : another start command failed (SBX-76)
  Working --> Working : the driver goes away (INST-02), a background command is started again (SBX-77)
  Working --> Ended : the agent ends (INST-05)
```
