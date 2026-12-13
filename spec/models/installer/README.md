# The installer's model

[`installer.smt2`](installer.smt2) models one run of `install-host.sh` or `install.sh` (SPEC-09): REQUIREMENTS.md's Installation and running › install-host.sh, › install.sh, › Drivers, › Drivers › Systemd units, › The host services' environment and › Docker's build cache, and SECURITY.md's Installation and running › The host services' environment, › install-host.sh and › install.sh.

The diagrams show the steps in the requirements' order. A stop whose exit status the requirements do not give is labelled "error". Steps the model leaves unordered are drawn in a row.

## install-host.sh

```mermaid
stateDiagram-v2
    [*] --> RootCheck
    RootCheck --> [*]: not root / refused, nothing changed (INST-10)
    RootCheck --> Rerun: same arguments, host unchanged since a status 0 run (INST-18)
    Rerun --> [*]: changes nothing (INST-18)
    RootCheck --> Packages: root, no python3 (INST-59, INST-78)
    RootCheck --> Checks: root, python3 present
    Packages --> Checks: packages installed (INST-11)
    Checks --> [*]: manifest invalid / error, nothing else changed (INST-59)
    Checks --> [*]: --checkout DIR not a checkout / error, nothing else changed (INST-78)
    Checks --> Packages2: checks pass, tools missing (INST-11)
    Checks --> Sysbox: checks pass, tools present
    Packages2 --> Sysbox: packages installed (INST-11)
    Sysbox --> DockerGroup: Sysbox missing, no containers: install, pinned with --sysbox-version (INST-11, INST-12) · containers running: left as is, said (INST-108)
    DockerGroup --> DaemonJson: --remove-from-docker-group, NAME in group: removed (INST-14)
    DaemonJson --> [*]: daemon.json unreadable / error, file unchanged (INST-104)
    DaemonJson --> Units: cache under 40 GB, no containers: set, Docker restarted (INST-39, INST-49) · containers: unchanged, said (INST-41) · enough or GC off: unchanged (INST-42)
    Units --> [*]: no --checkout / status 0
    Units --> [*]: checkout dir not absolute / error, no unit written (INST-85)
    Units --> [*]: systemd not running / commands named for by hand, status 0 (INST-80)
    Units --> [*]: systemd runs / system units registered (INST-77), PATH by home (INST-84, INST-86, INST-87), polkit rule or warning (INST-96, INST-98), user unit beside said (INST-79), status 0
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
    Checks --> [*]: --project without --group / error, nothing changed (INST-51)
    Checks --> [*]: --skip names no driver / error, nothing changed (INST-53)
    Checks --> [*]: manifest invalid / error, nothing changed (INST-59)
    Checks --> [*]: duplicate launcher, unit or flag / error, nothing changed (INST-60)
    Checks --> [*]: unknown argument / status 1, nothing changed (INST-61)
    Checks --> EnvFile: checks pass
    EnvFile --> [*]: a value has a line break / status 1, file unchanged (INST-140)
    EnvFile --> Setup: environment file written (INST-88)
    Setup --> Drivers: --dev: test tools (INST-27) · --project/--group: project file (INST-28, INST-45), group added (INST-50) · daemon cache low: hint (INST-43)
    Drivers --> [*]: run as root / web driver not installed
    Drivers --> [*]: a driver's install hook fails / status 1 (INST-67)
    Drivers --> [*]: web skipped / nothing installed, flag ignored (INST-26, INST-54, INST-55), status 0
    Drivers --> Unit: web driver installed (INST-19), launchers linked unless --no-launchers (INST-63, INST-64) · listen on --bind HOST, login off / loopback, login on (INST-29, INST-30, INST-102, INST-109, INST-106)
    Unit --> [*]: systemd runs, no user unit possible, may run as system unit, not registered as one / error (INST-73)
    Unit --> [*]: user unit registered (INST-68) · repointed to this checkout, restarted unless run inside it (INST-70, INST-71) / status 0
    Unit --> [*]: system unit registered / user unit removed (INST-72), status 0
    Unit --> [*]: no user session, not system-capable (INST-74) or systemd not running (INST-75) / not registered, said, status 0
```
