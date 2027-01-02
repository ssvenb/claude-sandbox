# install.sh

One call of it ([installer.smt2](installer.smt2)).

```mermaid
stateDiagram-v2
  [*] --> Called
  Called --> Stopped : not root or a wrong user (INST-10), a wrong option (INST-61)
  Called --> TestTools : --dev (INST-170)
  Called --> Exported : --export (CFG-31)
  Called --> Imported : --import, a good file (CFG-30)
  Called --> Stopped : --import, a bad file (CFG-32)
  Called --> Checked : else
  Checked --> Stopped : the version before (MIG-29), other containers in the way (INST-108), an address range that is taken (INST-144), another user's sandbox (STK-18)
  Checked --> Unchanged : as the last run left it (INST-18)
  Checked --> Installed : else (INST-167)
  Installed --> Ready : status 0 (INST-168)
  Installed --> NotReady : status 1 (INST-168)
```
