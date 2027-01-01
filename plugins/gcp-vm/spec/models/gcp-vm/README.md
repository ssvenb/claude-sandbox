# The gcp-vm plugin's model

`gcp-vm.smt2` models REQUIREMENTS.md's Plugins › gcp-vm and its subsections, and SECURITY.md's Plugins ›
gcp-vm (SPEC-38). It covers how a run with the plugin starts its broker on the host, and how the run's one VM comes and goes:
`gcp up` through the region's zones, `gcp down`, the idle watch, the run's end. It also covers what `ssh gcp`,
`gcp quota` and the agent's two tools answer.

The diagram shows the run's broker and the run's VM. Each transition is labelled with its trigger and the
requirements whose clauses give it. Exit statuses are `gcp`'s. What every VM is created with (its keys and
startup script VM-73, VM-74, VM-75; address and tag VM-77; Google's 5 hours VM-82; boot disk VM-85;
name VM-92; service account VM-86, VM-87), what the container gets (VM-101) and the setup in Google Cloud
(VM-89..VM-96, VM-104, VM-105) hold wherever the run goes, and are not drawn.

```mermaid
stateDiagram-v2
    state "Host stage checks" as Checks
    state "Run stopped with an error message" as Stopped
    state "Broker starting" as Starting
    state "No VM" as NoVM
    state "gcp up: checks" as UpChecks
    state "Quota check" as Quota
    state "Trying a zone" as Zone
    state "VM up" as Up
    state "Deleting the VM" as Deleting
    state "Run ended, broker gone" as Ended

    [*] --> Checks : plugin enabled (VM-01)
    Checks --> Stopped : no serviceAccount, bad region, no project, credentialFile unreadable, bad vmAuth (VM-111..VM-115)
    Checks --> Starting : an earlier broker of the run gone, broker started (VM-58), token as auth (VM-59)
    Starting --> Stopped : no token, Compute Engine refuses, not answering on its port in 30 s, error holds the log (VM-116, VM-117)
    Starting --> NoVM : its address and secret handed to the agent's container (VM-101), sweep of orphans (VM-83), VM from before deleted (VM-84)
    Starting --> Up : VM from before running, keys and host keys kept (VM-84)

    NoVM --> NoVM : gcp down, exit 0 (VM-64)
    NoVM --> UpChecks : gcp up (VM-61)
    UpChecks --> NoVM : vmAuth is the broker's own, exit 1 (SEC-69)
    UpChecks --> NoVM : no zone UP, or zone list fails, exit 1 (VM-123, VM-121)
    UpChecks --> NoVM : machine type offered nowhere, exit 1 (VM-124)
    UpChecks --> Quota : zones UP by name, or all the region lists if refused (VM-67, VM-91)
    Quota --> NoVM : no room, exit 3 (VM-65), check fails, exit 1 (VM-121)
    Quota --> Zone : room (VM-108)
    Zone --> Zone : zone out of the machine type: delete what was made, next zone (VM-68)
    Zone --> NoVM : every zone out of it, exit 4 (VM-70)
    Zone --> NoVM : QUOTA_EXCEEDED exit 3 (VM-65), vmAuth refused exit 1 (VM-88), other exit 1 (VM-121), no other zone (VM-69)
    Zone --> NoVM : not running, or no login, in 5 min: deleted, exit 1 (VM-119)
    Zone --> NoVM : host keys not learnt, or another presented: deleted, exit 1 (SEC-72)
    Zone --> Up : running, host keys from guest attributes (SEC-70), broker's login taken, exit 0 (VM-61)

    Up --> Up : gcp up, exit 0 (VM-118)
    Up --> Up : ssh gcp relayed (VM-76), host key checked (SEC-71), as agent with sudo (VM-55)
    Up --> Up : probe finds the agent's processes (VM-80)
    Up --> Up : gcp down, delete fails, exit 1 (VM-120)
    Up --> NoVM : gcp down, deleted, exit 0 (VM-64)
    Up --> NoVM : 5 min with no connection and no process (VM-79)
    Up --> NoVM : probe login fails, VM gone or stopping (VM-126)
    Up --> Deleting : run ends (VM-81)
    NoVM --> Ended : run ends (VM-81)
    Deleting --> Ended : deletion sent, broker exits, exit hook removes the run's plugin data entries (SEC-73)
    Ended --> [*]
    Stopped --> [*]
```

What the other commands and the tools answer, in any state of the broker:

- `gcp quota` exits 0 when there is room and 3 when there is none (VM-62), and 1 when it cannot tell
  (VM-121). `gcp status` exits 0 (VM-63). `gcp proxy` exits 1 with no VM or a silent port 22 (VM-125).
  Every `gcp` command exits 1 when the broker does not answer (VM-122).
- `start` runs `gcp up` in the background when no start runs and the broker says that there is no VM
  (VM-53). It does nothing when a start runs or the VM is up (VM-109), and returns an error when the
  broker does not answer (VM-127).
- `status` says the VM is starting, up, not there, or why the last start failed (VM-54). After a start
  that failed on the quota it runs `gcp quota` and says to start again or to keep polling (VM-66). After
  one that failed on capacity it says to start again in a few minutes (VM-110).
- While the broker has the VM, the web UI shows its icon badge on the session window and its chip in the chat header, and a click on either opens the VM in the Cloud
  console (VM-72, VM-102).
