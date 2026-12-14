# The gcp-vm plugin's model

`gcp-vm.smt2` models REQUIREMENTS.md's Plugins › gcp-vm and its subsections (VM and agent tools,
Broker, Zones, Web UI, SSH, VM lifetime, VM service account, Setup and required permissions) and
SECURITY.md's Plugins › gcp-vm (SPEC-38). It covers how a run with the plugin enabled starts its broker or
stops, what each `vm` command and each of the agent's two tools does, and when the run's VM goes.

The diagram shows one run and its VM. Each transition is labelled with its condition and the
requirements whose clauses give it. A `vm` command that leaves the VM as it was (`vm status`,
`vm quota`, VM-62, VM-63, VM-124) is not drawn. Neither are the tools (VM-53, VM-54, VM-66, VM-113,
VM-114), which only start `vm up` or report on it, nor what holds wherever the run goes on: the
container gets only the socket's directory, read-only (VM-101), the broker's key stays on the host
(VM-73), and the run's directory is private (SEC-72).

```mermaid
stateDiagram-v2
    state "Run starting" as Start
    state "Run stopped with an error message" as Stopped
    state "Broker starting" as Broker
    state "Broker serving, no VM" as NoVM
    state "vm up: checks" as Checks
    state "vm up: trying the zones" as Zones
    state "Waiting for RUNNING and the broker's SSH login" as Ready
    state "VM up" as Up
    state "ssh vm relayed" as Relayed
    state "Run ended, directory removed" as Ended

    [*] --> Start : plugin enabled
    Start --> Stopped : auth, region, project, credentialFile or vmAuth bad (VM-109)
    Start --> Stopped : no ssh on the host (VM-97)
    Start --> Stopped : $TMPDIR/gcp-vm-uid not the user's (SEC-73)
    Start --> Broker : earlier broker of the run stopped first (VM-122), one broker (VM-58), token as auth (VM-59)
    Broker --> Stopped : broker exits, or no socket within 30 s (VM-111)
    Broker --> NoVM : sweep other runs' orphans (VM-83); run's VM found but not RUNNING, keys new, or earlier broker stopped: deleted (VM-84, VM-81)
    Broker --> Up : run's VM found RUNNING with its keys, no earlier broker (VM-84)

    NoVM --> Checks : vm up (VM-61)
    Checks --> NoVM : vmAuth is auth's own account, exit 1 (SEC-69)
    Checks --> NoVM : no zone UP, exit 1 (VM-117)
    Checks --> NoVM : machine type offered nowhere, exit 1 (VM-118)
    Checks --> NoVM : Compute Engine refuses a check, exit 1 (VM-123)
    Checks --> NoVM : quota full, exit 3 (VM-65, VM-108)
    Checks --> Zones : room in the quota (VM-108)
    Zones --> Zones : zone out of the machine type, next zone (VM-68); zones UP, or all listed without zones.list (VM-67, VM-91)
    Zones --> NoVM : every zone out of it, exit 4 (VM-70)
    Zones --> NoVM : QUOTA_EXCEEDED, exit 3 (VM-65)
    Zones --> NoVM : vmAuth not attachable, exit 1 (VM-88)
    Zones --> NoVM : any other error, exit 1 (VM-69)
    Zones --> Ready : created, with vmAuth's account or none (VM-86, VM-87)
    Ready --> NoVM : not RUNNING or no login within 5 min, exit 1 (VM-116)
    Ready --> NoVM : host key not learned through the API, or another, exit 1 (SEC-71)
    Ready --> Up : login with the verified host key, exit 0 (VM-61, SEC-70)

    Up --> Up : vm up, exit 0 (VM-115)
    Up --> Relayed : vm proxy, port 22 answers (VM-76)
    Relayed --> Up : connection closed
    NoVM --> NoVM : vm proxy, exit 1 (VM-120); vm down, exit 0 (VM-64)
    Up --> NoVM : vm down, deleted and waited for, exit 0 (VM-64)
    Up --> Up : vm down refused by Compute Engine, exit 1 (VM-119)
    Up --> Up : look once a minute finds a process (VM-80)
    Up --> NoVM : 5 min idle, deleted (VM-79)
    Up --> NoVM : look finds none and Google deleted it, forgotten (VM-121)

    Up --> Ended : run ends: delete sent, not waited for (VM-81, VM-112)
    NoVM --> Ended : run ends (VM-112)
    Ended --> [*]
    Stopped --> [*]
```

Where the VMs run: in `project`, else the authentication's `project`, else the project in its
service account's email (VM-110).
