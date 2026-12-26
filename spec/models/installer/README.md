# The installer's model

[`installer.smt2`](installer.smt2) models one run of `install-host.sh` or `install.sh` (SPEC-09): REQUIREMENTS.md's Installation and running › install-host.sh, › install.sh, › Drivers, › Drivers › Systemd units, › The host services' environment and › Docker's build cache, and SECURITY.md's Installation and running › The host services' environment, › install-host.sh and › install.sh.

The diagrams show the steps in the requirements' order. A stop whose exit status the requirements do not give is labelled "error". Steps the model leaves unordered are drawn in a row.

## install-host.sh

```mermaid
stateDiagram-v2
    [*] --> RootCheck
    RootCheck --> [*]: not root / refused, nothing changed (INST-10)
    RootCheck --> [*]: --user names root / says to name an ordinary user, status 1, nothing changed (INST-10)
    RootCheck --> Rerun: same arguments, host unchanged since a status 0 run (INST-18)
    Rerun --> [*]: changes nothing (INST-18), but starts a Docker that has failed (INST-150)
    RootCheck --> Packages: root, --user an ordinary user, no python3 (INST-59)
    RootCheck --> Checks: root, --user an ordinary user, python3 present
    Packages --> Checks: packages installed (INST-11)
    Checks --> [*]: manifest invalid / error, nothing else changed (INST-59)
    Checks --> Packages2: checks pass, tools missing (INST-11)
    Checks --> Range: checks pass, tools present
    Packages2 --> Range: packages installed (INST-11)
    Range --> [*]: Docker Engine older than 28.0 / status 1, no more changed (INST-146)
    Range --> [*]: range not allowed or over a route of the host narrower than half the address space, not the sandbox's own / status 1, no more changed (INST-145)
    Range --> Sysbox: the runs' address range set (INST-144)
    Sysbox --> DockerGroup: Sysbox missing or only begun (INST-153), no containers but the services': those removed, install, pinned with --sysbox-version, those brought up again (INST-11, INST-12, INST-151) · others running: left as is, said (INST-108)
    DockerGroup --> DockerGroup: a broker of before the services' stack to be replaced, sessions running or not to be told / warned that they end and unpushed work is lost, goes on (INST-155)
    DockerGroup --> DaemonJson: --remove-from-docker-group, NAME in group: removed (INST-14)
    DaemonJson --> [*]: daemon.json unreadable / error, file unchanged (INST-104)
    DaemonJson --> Docker: cache under 40 GB, no containers but the services' - set, those removed, Docker restarted (INST-15, INST-39, INST-49, INST-151)
    DaemonJson --> [*]: cache under 40 GB, others running / unchanged, said (INST-41), status 0
    DaemonJson --> Docker: enough or GC off - unchanged (INST-42), Docker's unit has failed - started (INST-150)
    DaemonJson --> [*]: enough or GC off, Docker runs or somebody stopped it / left as it is (INST-42, INST-150), status 0
    Docker --> [*]: Docker runs, the services' containers brought up again (INST-151), status 0
    Docker --> [*]: Docker runs, the services' containers a run cut short had removed brought up, the broker on this run's code (INST-154), status 0
    Docker --> [*]: Docker did not start / said that it is down (INST-149), status 0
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
    Checks --> [*]: duplicate launcher or flag / error, nothing changed (INST-60)
    Checks --> [*]: unknown argument, --bind beside --sign-in, or --env with a variable not set / status 1, nothing changed (INST-61)
    Checks --> EnvFile: checks pass
    EnvFile --> [*]: a value has a line break / status 1, file unchanged (INST-140)
    EnvFile --> Setup: the stack's environment file worked out, handed over with the stack's options (INST-88)
    Setup --> Drivers: --dev: test tools (INST-27) · --project/--group: project file (INST-28, INST-45), group added (INST-50) · daemon cache low: hint (INST-43)
    Drivers --> [*]: run as root / web driver not installed
    Drivers --> [*]: a driver's install hook fails / status 1 (INST-67)
    Drivers --> [*]: web skipped / nothing installed, no container of its in the stack, an earlier run's launchers left (INST-26, INST-54), flag ignored (INST-55), status 0
    Drivers --> Stack: web driver installed (INST-19), launchers linked unless --no-launchers (INST-63, INST-64), an earlier version's claude-sandbox-web link removed (INST-160)
    Stack --> Stack: user units of an earlier version there / none left, lingering as it was and said to be needed no longer (INST-158, INST-159)
    Stack --> Published: a flag the last run had is left out / said (INST-161) · none left out
    Published --> [*]: --bind HOST / the web UI at HOST, login off (INST-29, INST-30), status 0
    Published --> [*]: --sign-in HOST / the sign-in's port alone (INST-157, INST-102), status 0
    Published --> [*]: neither / the web UI on loopback, login on (INST-109, INST-102), status 0
```
