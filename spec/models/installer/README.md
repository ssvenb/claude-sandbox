# The installer's model

[`installer.smt2`](installer.smt2) models one run of `install-host.sh` or `install.sh` (SPEC-09): REQUIREMENTS.md's Installation and running › install-host.sh, › install.sh, › Drivers, › Drivers › Systemd units, › The host services' environment and › Docker's build cache, and SECURITY.md's Installation and running › The host services' environment, › install-host.sh and › install.sh.

The diagrams show the steps in the requirements' order. A stop whose exit status the requirements do not give is labelled "error". Steps the model leaves unordered are drawn in a row.

## install-host.sh

```mermaid
stateDiagram-v2
    state "The stack's command" as Up
    [*] --> RootCheck
    RootCheck --> [*]: not root / refused, nothing changed (INST-10)
    RootCheck --> [*]: --user names root / says to name an ordinary user, status 1, nothing changed (INST-10)
    RootCheck --> Rerun: same arguments, host unchanged since a status 0 run (INST-18)
    Rerun --> [*]: changes nothing (INST-18), but starts a Docker that has failed (INST-150) and brings the stack to a newer bugfix (INST-165)
    RootCheck --> Packages: root, --user an ordinary user, no python3 (INST-59)
    RootCheck --> Checks: root, --user an ordinary user, python3 present
    Packages --> Checks: packages installed (INST-11)
    Checks --> [*]: manifest invalid / error, nothing else changed (INST-59)
    Checks --> Packages2: checks pass, tools missing (INST-11)
    Checks --> Range: checks pass, tools present
    Packages2 --> Range: packages installed (INST-11)
    Range --> [*]: Docker Engine older than 28.0 / status 1, no more changed (INST-146)
    Range --> [*]: Docker stopped by somebody / says that it does not run, left so, status 1, no more changed (INST-146)
    Range --> [*]: range not allowed or over a route of the host narrower than half the address space, not the sandbox's own / status 1, no more changed (INST-145)
    Range --> Sysbox: the runs' address range set (INST-144)
    Sysbox --> DockerGroup: Sysbox missing or only begun (INST-153), no containers but the services' - those removed, install, pinned with --sysbox-version, those brought up again whatever stops the run after it (INST-11, INST-12, INST-151) · others running: left as is, said (INST-108)
    DockerGroup --> DaemonJson: --remove-from-docker-group, NAME in group: removed (INST-14)
    DaemonJson --> [*]: daemon.json unreadable / error, file unchanged (INST-104)
    DaemonJson --> Docker: cache under 40 GB, no containers but the services' - set, Docker restarted, which starts those again itself (INST-15, INST-39, INST-49, INST-151)
    DaemonJson --> Units: cache under 40 GB, others running - unchanged, said (INST-41)
    DaemonJson --> Docker: enough or GC off - unchanged (INST-42), Docker's unit has failed - started (INST-150)
    DaemonJson --> Units: enough or GC off, Docker runs - left as it is (INST-42)
    Docker --> Units: Docker runs
    Docker --> Units: Docker did not start - said that it is down (INST-149)
    Units --> Up: the broker's two units and no other (INST-158), the broker on this run's code, also after a run cut short (INST-154)
    Up --> [*]: no systemd, or the stack has no options yet / none of its containers started, status 0
    Up --> [*]: the stack's command brings the stack up (INST-165), status 0
    Up --> [*]: the stack's command fails / warns, says what to do (INST-166), status 0
```

## install.sh

```mermaid
stateDiagram-v2
    [*] --> Help
    Help --> [*]: --help / changes nothing (INST-103)
    Help --> Rerun: same arguments, checkout, environment, host unchanged since a status 0 run (INST-25)
    Rerun --> [*]: changes nothing, status 0 (INST-25, INST-107)
    Help --> Checks: no --help
    Checks --> [*]: host lacks git, jq, curl, docker or python3 / status 1 (INST-21)
    Checks --> [*]: --skip names no driver / error, nothing changed (INST-53)
    Checks --> [*]: manifest invalid / error, nothing changed (INST-59)
    Checks --> [*]: duplicate launcher or flag / error, nothing changed (INST-60)
    Checks --> [*]: unknown argument, two flags that exclude each other, or --env with a variable not set / status 1, nothing changed (INST-61)
    Checks --> EnvFile: checks pass
    EnvFile --> [*]: a value has a line break / status 1, file unchanged (INST-140)
    EnvFile --> Setup: the stack's environment file worked out, handed over with the stack's options (INST-88)
    Setup --> Drivers: --dev: test tools (INST-27) · daemon cache low: hint (INST-43)
    Drivers --> [*]: run as root / the published driver not installed
    Drivers --> [*]: a driver's install hook fails / status 1 (INST-67)
    Drivers --> [*]: web skipped / nothing installed, no container of its in the stack, an earlier run's launchers left (INST-26, INST-54), flag ignored (INST-55), status 0
    Drivers --> Stack: the published driver installed (INST-19), launchers linked unless --no-launchers (INST-63, INST-64)
    Stack --> Published: no systemd unit but the broker's two (INST-158), a flag the last run had is left out / said (INST-161) · none left out
    Published --> [*]: the flag for an address / the web UI at HOST, login off (INST-29, INST-30), status 0
    Published --> [*]: the flag for a sign-in / the sign-in's port alone (INST-157, INST-102), a port given beside it ignored with a warning (INST-164), status 0
    Published --> [*]: neither / the web UI on loopback, login on (INST-109, INST-102), status 0
```
