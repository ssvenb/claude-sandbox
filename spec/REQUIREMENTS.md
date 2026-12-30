# Requirements of claude-sandbox

What the sandbox must do, as functional requirements in
[EARS](https://alistairmavin.com/ears/) (Easy Approach to Requirements Syntax) form:

| Pattern | Template |
|---------|----------|
| Ubiquitous | The *system* shall *response*. |
| Event-driven | When *trigger*, the *system* shall *response*. |
| State-driven | While *state*, the *system* shall *response*. |
| Optional feature | Where *feature*, the *system* shall *response*. |
| Unwanted behaviour | If *condition*, then the *system* shall *response*. |

Each requirement has a stable ID (`AREA-nn`); a removed one's ID is not reused. How the
sandbox is built to meet them, and the architectural rules (a plugin-agnostic core, independent
plugins), are in [ARCHITECTURE.md](ARCHITECTURE.md); the security requirements are in
[SECURITY.md](SECURITY.md).

## Installation and running

The host has the **host's part** of the sandbox and nothing else of it: `install-host.sh`, `install.sh`, `run.sh` with what they run, the Docker broker with root's
program, the compose file's template, the manifests of the drivers, the services and the plugins that these read, and the list of the images that belong to it. It comes as an
archive on the repository's GitHub release `archive`, with the digests of the images that belong to it. Everything else is in the images. These requirements call the directory that holds install.sh **the checkout**, be it what the archive was unpacked
to or a clone of the repository, from which whoever develops the sandbox runs it (STK-39).

### Host prerequisites

- **INST-08** The sandbox shall need on the host no program but: Docker, Engine 28.0 or later, with its compose plugin, git, jq, curl and python3 (which `install-host.sh` installs, INST-11); uv (which `install.sh` installs for its user, INST-19, and which fetches the Python of SVC-86, for `run.sh`); bash and a POSIX `sh`; GNU coreutils (`readlink`, `dirname`, `id`, `uname`, `mktemp`, `sha256sum`, `cut`, `tr`, `wc`, `tail` among them), `sed`, `grep`, `find`, `tar`, `getent`, `gpasswd` and `hostname`; the system's package manager (`apt-get`, `dnf`, `pacman` or `zypper`) for `install-host.sh`; systemd, with its `systemctl`, to run root's units (INST-158); only where the host has the character device `/dev/kvm`, `setfacl` (package `acl`, which `install-host.sh` installs, INST-11) and udev, with its `udevadm` (INST-166); and, only where a plugin of a run asks for a Docker daemon of the container's own, Docker's Sysbox runtime (INST-09).
- **INST-99** The sandbox shall need no bash on the host to start, resume, attach to or stop a session, or to run the web UI server or to restart a service (STK-08): bash is needed only by the installation (INST-100).
- **INST-100** The host side of the sandbox shall contain no shell script other than the installation's (`install.sh`, `install-host.sh`, a driver's install hook, and `src/orchestration/host/configure-build-cache.sh`), the launcher `run.sh` with the `run.sh` of the driver that it starts, and a driver's `serve.sh`, which starts that driver from a checkout for whoever develops it: everything else that runs on the host is Python.
- **INST-101** A driver's `run.sh` and its `serve.sh` shall run under POSIX `sh` (no bash) and do nothing but start their program in the sandbox's Python environment.
- **INST-09** Where a plugin of a run asks for a Docker daemon of the container's own (the runtime port's feature `nested_containers`, RTM-05, which none has on by default), the sandbox shall need Docker's [Sysbox](https://github.com/nestybox/sysbox) runtime (`sysbox-runc`) on the host, listed among the runtimes of the host's Docker (the run is refused without it).

### install-host.sh

- **INST-10** If `install-host.sh` is not run as root, or `--user` names root (a user whose uid is 0), then install-host.sh shall refuse to run, in the second case with an error message saying to name an ordinary user, whom the sandbox's containers run as (SEC-110), and exit status 1.
- **INST-11** When `sudo ./install-host.sh --user NAME` is run, install-host.sh shall install and set up the system-wide tools the sandbox needs, for user NAME, who runs the sandboxes, but what containers running hold back (INST-41, INST-108), up to the first error that stops it.
- **INST-12** Where `--sysbox-version VERSION --sysbox-sha256 HASH` are given (e.g. `--sysbox-version 0.6.7`), install-host.sh shall, in a run as root that none of INST-10, INST-59, INST-145 and INST-146 has stopped, install that pinned Sysbox version, verified against HASH, unless containers are running (INST-108).
- **INST-15** install-host.sh shall restart Docker only right after finding no container running but the services' (STK-01).
- **INST-16** install-host.sh shall touch no home directory.
- **INST-108** If containers other than the services' (STK-01) are running when Sysbox would be installed, then install-host.sh shall leave Sysbox as it is, say so, and go on.
- **INST-153** When install-host.sh is run, in a run as root that none of INST-10, INST-59, INST-145 and INST-146 has stopped, on a host where the package manager has Sysbox's package as begun but not as installed (an installation or a removal of it failed or was cut short at any moment, while the package was being unpacked among them), install-host.sh shall take Sysbox as missing, whether or not its programs are there, and, unless containers hold it back (INST-108), install it as INST-11 and INST-12 say, needing no command of the user's to the package manager first, so that Docker lists the runtime `sysbox-runc` after that run.
- **INST-18** When install-host.sh is run again with the same arguments, on a host unchanged since a run that exited with status 0, install-host.sh shall change nothing, but for starting a Docker that has failed (INST-150).
- **INST-144** install-host.sh shall set the address range from which the Docker broker takes the networks of the sandbox's containers: the one `--network-range CIDR` gives (IPv4, a prefix of /12 to /20), else the one an earlier run set, else `10.213.0.0/16`, in a run as root that none of INST-10, INST-59, INST-145 and INST-146 has stopped.
- **INST-145** If `--network-range` gives no such range, or the range INST-144 is to set overlaps a route of the host other than those that cover half of the IPv4 address space or more (a prefix of /0 or /1: its default route, and `0.0.0.0/1` and `128.0.0.0/1`, which a VPN may set in its place) and those of the sandbox's own networks, then install-host.sh shall stop with an error message naming the range and that route, and exit status 1, before changing anything but the packages it installs.
- **INST-146** If the host's Docker Engine is older than 28.0, then install-host.sh shall stop with an error message naming its version and the one needed, and exit status 1, in a run as root that neither INST-10 nor INST-59 has stopped, before changing anything but the packages it installs.
- **INST-165** When install-host.sh is run on a host that has the character device `/dev/kvm`, in a run as root that none of INST-10, INST-59, INST-104, INST-145 and INST-146 has stopped, install-host.sh shall, with no flag asking for it, set an entry in that device's access control list that lets the agent's user of a sandbox under Sysbox (INST-09) read and write it: for the host user ID that is the start of `sysbox`'s range in `/etc/subuid`, as the file stands once this run is done with Sysbox (INST-11, INST-12), plus NAME's uid, which is the agent's user's in the sandbox (SET-36).
- **INST-166** Where install-host.sh has set the entry of INST-165, the host shall have that entry on `/dev/kvm` at the end of that run, whenever udev has handled an event of the device (KVM sends one each time a virtual machine is created or destroyed, at which udev's own rules reset the list), and after each reboot, by a udev rule that install-host.sh installs, without another run of install-host.sh.
- **INST-167** If the host has the character device `/dev/kvm` and `/etc/subuid`, once the run is done with Sysbox, gives `sysbox` no range or one of no more IDs than NAME's uid, then install-host.sh shall, in a run as root that none of INST-10, INST-59, INST-104, INST-145 and INST-146 has stopped, leave on the host neither an entry of INST-165 nor its udev rule, an earlier run's among them, warn which of the two it is and that `/dev/kvm` cannot be opened in a sandbox under Sysbox, and go on.

### install.sh

- **INST-19** When `./install.sh` is run as NAME without root and without `--help`, install.sh shall install the tools the sandbox needs and every [driver](#drivers) under `drivers/` but those skipped (INST-26), up to the first error that stops it.
- **INST-20** install.sh shall never install anything machine-wide.
- **INST-21** If the host lacks git, jq, curl, docker or python3, then install.sh shall stop with an error message naming them and exit status 1, with `run: sudo DIR/install-host.sh --user NAME`, DIR the checkout's absolute path and NAME the user running install.sh.
- **INST-25** When install.sh is run again with the same arguments, from the same checkout with unchanged content and with the same environment, on a host unchanged since a run that exited with status 0, install.sh shall change nothing that run set up.
- **INST-107** When install.sh is run again as INST-25 says, install.sh shall exit with status 0.
- **INST-26** Where `--skip DRIVER` is given (repeatable; DRIVER a directory name under `drivers/`), install.sh shall install nothing of that driver: no launcher of its, and no container of its in the stack (STK-30).
- **INST-53** If `--skip` names no driver under `drivers/`, then install.sh shall stop with an error message naming the drivers there, before changing anything.
- **INST-54** Where a driver is skipped, install.sh shall leave the launchers that an earlier run installed of it as they were, and the stack shall have no container of that driver's, also after a boot, until a run of install.sh that does not skip it.
- **INST-55** If a flag that a skipped driver declares is given, then install.sh shall ignore the flag and say so.
- **INST-27** Where `--dev` is given, install.sh shall, in a run without `--help` that none of INST-21, INST-53, INST-59, INST-60, INST-61 has stopped, also install the test tools.
- **INST-161** When install.sh is run without a flag (`--skip`, `--env` or one that a driver's manifest declares) with which the last run that brought the stack up was run, install.sh shall go by its own flags alone and print one line for each flag left out, with its value (of `--env`, and of what a driver takes from a secret variable, the names alone), saying that it holds no longer and is to be given again to hold.

### The migration script

The other requirements describe a fresh installation and an update from one version of the stack to the next. An installation of
**the version before** is moved over by one script at the repository's root and by nothing else. That version is the default branch's as it was before the
restructuring: its services and drivers are systemd user units of NAME's, and what they keep, NAME's settings and authentications among it, lies in NAME's home. NAME's update is three commands, in this order:

```bash
sudo ./migrate-to-stack.py --user NAME    # once: ends the sessions, moves what is kept into the stack's volume, removes what was there
sudo ./install-host.sh --user NAME        # these two are a fresh installation then
./install.sh
```

Its **old units** are `claude-sandbox-agent.service`, `-credentials`, `-credproxy`, `-plugin-data`, `-poll`, `-sandbox`, `-web`, `-orchestrator`, `-sweep-runs`
and `claude-sandbox-sweep-runs.timer`. The script, this section and SECURITY.md's of the same name are deleted once the migration is done (MIG-16). What
goes where, and the rule for migrations to come: [ARCHITECTURE.md](ARCHITECTURE.md#migrations).

- **MIG-01** The repository shall hold at its root one migration script, `migrate-to-stack.py`, whose head names the version it migrates from and the one it migrates to, and no other code that moves an installation of the version before over, or goes by anything that version left on a host, but for the refusals of MIG-02 and MIG-03.
- **MIG-02** If root's copy of the Docker broker (`/usr/local/lib/claude-sandbox`) holds a `broker.py` but neither a `stack.py` nor `.unfinished`, the mark that a run of this version's install-host.sh sets before the first file it writes there and that stays where the run is cut short, then install-host.sh shall stop with an error message naming `sudo DIR/migrate-to-stack.py --user NAME`, DIR the checkout's absolute path, and exit status 1, before it changes anything.
- **MIG-03** If `claude-sandbox-sandbox.service` is among NAME's systemd user units, then install.sh shall, in a run without `--help`, stop with an error message naming `sudo DIR/migrate-to-stack.py --user NAME`, DIR the checkout's absolute path, and exit status 1, before it changes anything.
- **MIG-04** When `sudo ./migrate-to-stack.py --user NAME` is run, the migration script shall move NAME's installation over in that one run, asking nothing and needing nothing but the system's `python3 -I`, systemd and Docker, and nothing else of the checkout, so that root can run it from a copy of its own.
- **MIG-05** If the migration script is not run as root, `--user` names no user of the host or root, or the Docker broker of the version before is another user's than NAME's, then the migration script shall stop with an error message naming what is wrong (in the last case, that user), and exit status 1, before it changes anything.
- **MIG-06** If `claude-sandbox-sandbox.service` is there and the stack's volume (STK-21) holds anything that is not of an unfinished run of the migration script, then the migration script shall stop with an error message naming the volume and the command that removes it, and exit status 1, before it changes anything.
- **MIG-07** If the file system on which Docker keeps its volumes has less free space than what MIG-11 and MIG-17 copy takes, then the migration script shall stop with an error message naming both sizes, and exit status 1, before it changes anything.
- **MIG-20** If something of the version before is there and the host's Docker Engine is older than 28.0 or does not say its version, then the migration script shall stop with an error message naming the version found and the one needed, and exit status 1, before it changes anything.
- **MIG-08** Before the migration script ends the first session or stops the first unit, it shall print one line saying how many sessions it ends and that what their agents have not pushed from `/workspace` is lost, or, where the sandbox service of the version before does not say which sessions run, that it cannot tell how many.
- **MIG-09** When the migration script ends the sessions, it shall first stop the old units of the drivers and of the sweep, so that none starts a session meanwhile, then have the sandbox service of the version before stop every session that runs as a driver's stop does, all at once, so that each run's `on_exit` hooks run while the other services still answer them, and go on once every session has ended and that service keeps no run as open or ending, or 120 s after it asked, whichever comes first.
- **MIG-10** When the sessions have ended or the 120 s of MIG-09 have passed, or if the sandbox service of the version before does not answer, the migration script shall remove each container of a run that is left (those with the label `claude-sandbox.owner` and NAME's uid), then stop the services' old units and end every process that the version before had started beside them and that still runs (the sessions' holders, `holder.py`, and the jobs'), and copy nothing before all of these are gone.
- **MIG-11** When nothing of the version before runs any more, the migration script shall make the stack's volume, where there is none, as root's program makes it (STK-21), and copy into it, each to the place where the containers of the stack find it, the sessions with their conversations, the runs' records, the agents' home copies, the plugins' data and the projects' data, each file and directory with its content, owner, mode and times and each link as a link, and what the stack reads in another form than the version before wrote it in that form, so that after `./install.sh` every session that was there is listed and can be resumed with its conversation, and each project's `/data` holds what it held; `~/.agent-workspaces`, the mirrors of runs that are over, it shall not copy.
- **MIG-12** If the copy of MIG-11 fails, or a signal ends the migration script before it is complete, then the migration script shall start again the old units it had stopped, leave them, the Docker broker of the version before and everything in NAME's home as they were, and exit with status 1 and an error message saying why and that the version before runs on without the sessions that were ended.
- **MIG-13** When the copy of MIG-11 is complete, and not before, the migration script shall disable and remove all the old units with their drop-ins, those of the drivers and of the sweep too, stop and remove the Docker broker of the version before (its units and root's copy of it), and remove `~/.local/bin/claude-sandbox-web` where it links to a checkout's `drivers/web/serve.sh`, the version before's service key and tokens in `~/.local/state/claude-sandbox` (`service.key`, `driver.token` and `executor.token`), and the environment file `~/.config/claude-sandbox/environment`, and nothing else of NAME's home, and shall remove `claude-sandbox-sandbox.service` after all of these, so that MIG-03 holds until everything else is done.
- **MIG-14** When the migration script is run again, it shall, after a run that was cut short at any moment, copy anew from nothing where `claude-sandbox-sandbox.service` is still there, and do whatever else that run left undone, so that the host is as after one whole run; and on a host with nothing of the version before it shall change nothing, say so and exit with status 0.
- **MIG-15** When the migration script is through, it shall print each session it ended with its id, project and title and that it can be resumed with its conversation; what it removed; what it left, that is `~/.local/state/claude-sandbox`, `~/.agent-workspaces` and `~/.local/share/claude-sandbox` with their size and the command that removes them (one `sudo rm -rf` with the three paths); where lingering is on for NAME, that the sandbox needs it no longer and that `sudo loginctl disable-linger NAME` switches it off; the `--bind HOST` that the web UI's old unit had, as a flag to give `./install.sh`; and the two commands that come next; and exit with status 0.
- **MIG-16** The migration shall count as **done** once stage 6 is on the default branch and, on each machine that ran the version before, `sudo ./migrate-to-stack.py --user NAME` says that nothing of that version is left (MIG-14), the web UI lists the projects and the sessions of before, and the user has said so; one single change shall then delete from the repository the migration script, its tests, the refusals of MIG-02 and MIG-03, this section and SECURITY.md's of the same name, and what the README and ARCHITECTURE.md say of this one migration, and leave the rule for migrations to come; until then no other part of the product and no other test shall import the script or need it to be there.
- **MIG-17** With the copy of MIG-11, and as a part of it (MIG-12, MIG-14), the migration script shall put into the stack's volume, each where the service that keeps it finds it, what the version before took from its settings directory (the one that `SANDBOX_SETTINGS_DIR` names in `~/.config/claude-sandbox/environment`, else `~/.config/claude-sandbox`), that is this machine's settings, the roles, the project groups, the projects and the authentications with their files, but for a `credentialFile` that AUTH-43 would have refused, and nothing of gcloud's directory, leaving out each authentication whose `credentialFile` is not JSON, and going on without it, and each key of the settings that this version does not have (`homeMount` and `homeDir` of an agent, `dir` of ca-certs, `servers` of a role's `mcp`), so that after `./install.sh` the web UI lists the same projects, project groups and roles, and the same authentications but for those left out.
- **MIG-18** If a file that MIG-17 is to import is a symbolic link or lies behind one (the settings directory itself, one in it or one on the way to it, from NAME's home or, outside that, from the root), which the migration script shall not follow, cannot be read, is not a JSON object where it is to be one (but for a `credentialFile`, MIG-17), holds more than 640 KiB, or is a project's or an authentication's file under a name that this version does not take (CFG-21, AUTH-47), then the migration script shall stop with an error message naming the file and why (of a symbolic link, that it is one), and exit status 1, before it ends a session or stops a unit.
- **MIG-19** When the migration script is through, it shall also print, after what MIG-15 names: each key that it left out (MIG-17) with where it stood; each authentication that it left out, and that its credential file is not JSON; that each agent whose login the runs used is to be signed in to again on the dashboard, since the script imports no agent's login; each `gcp-service-account` that has no credential any more, since it went by the host's application default credentials or its `credentialFile` was left out (MIG-17), with what that rested on, and that the sandbox is to be registered with Google or a credential file uploaded for it, both in the web UI's menu General (AUTH-41); each that names no `serviceAccount`, which it now needs (AUTH-16); and that nothing reads the settings directory of before any more, with the command that removes it.

### Drivers

A driver (`drivers/<name>`, see [ARCHITECTURE.md](../src/interfaces/driver/spec/ARCHITECTURE.md#the-driver-interface)) declares in its manifest,
`driver.json`, what it wants installed: its launchers and its flags of install.sh; an install hook of its own does
what cannot be declared. A driver that keeps running (the web UI's server, say) is a container of the
stack (STK-30), which root's compose file names.

- **INST-57** install.sh and install-host.sh shall install of a driver only what its manifest (`drivers/<name>/driver.json`) declares, its containers in the stack among it (CMP-14, STK-30), and, for install.sh, what its install hook does.
- **INST-58** Where a directory under `drivers/` has no manifest, install.sh and install-host.sh shall install nothing of it.
- **INST-59** If a driver's manifest is not valid JSON or does not match the manifest's schema, then install.sh and install-host.sh shall stop with an error message naming the file, before changing anything; where the host has no python3, install-host.sh shall, in a run as root that INST-10 has not stopped, install its packages first and check the manifests right after, before changing anything else.
- **INST-60** If two drivers declare the same launcher or flag, or a driver declares a flag that is one of install.sh's own, then install.sh shall stop with an error message naming both, before changing anything.
- **INST-61** If an argument is neither one of install.sh's own nor a flag a driver declares, if two flags are given of which a driver's manifest says that they exclude each other (`excludes`), or if `--env NAME` names a variable that install.sh's own environment does not set, then install.sh shall stop with an error message and exit status 1, before changing anything.
- **INST-62** When `./install.sh --help` is run, install.sh shall list every flag the drivers declare, each with its driver's name and the help its manifest gives.
- **INST-103** When `./install.sh --help` is run, install.sh shall change nothing.
- **INST-63** When install.sh installs a driver and `--no-launchers` is not given, install.sh shall link each launcher the driver declares into `~/.local/bin` under the launcher's name, pointing at the launcher's command in this checkout.
- **INST-64** Where `--no-launchers` is given, install.sh shall link no launcher.
- **INST-65** Where a driver has an install hook, install.sh shall run the hook as NAME after the Python environment is set up and before it links the driver's launchers.
- **INST-66** install.sh shall hand a driver's install hook the checkout's path, whether `--yes` and `--dev` were given, and the values of the flags that driver declares, and no other driver's flags.
- **INST-67** If a driver's install hook exits with a status other than 0, then install.sh shall stop with an error message naming the driver, and exit status 1.

#### Systemd units

- **INST-158** The sandbox shall have no systemd unit on the host but root's: the Docker broker's with its sockets, and the stack's (STK-03); it shall need neither a systemd user session of NAME's nor lingering.

### The host services' environment

The drivers' containers, the sweep's and the stack's executor all
run with one environment beside their image's: the **environment file**, which install.sh hands the Docker broker and
root's program keeps as a secret of the stack (STK-29). It is not in the user's home. A run that the web UI or the
orchestrator starts takes this environment. The services of layer 3 have the compose file's (SVC-07).

- **INST-88** When install.sh runs without `--help` and none of INST-21, INST-53, INST-59, INST-60, INST-61, INST-140 has stopped it, install.sh shall hand the Docker broker, with the request to bring the stack up (STK-08), the environment file: `SANDBOX_HOST_NAME` with the host's name; where install.sh's own environment sets it to `debug` (LOG-12), `CLAUDE_SANDBOX_LOG`; and each variable that `--env NAME` (repeatable) names, as install.sh's own environment has it; one `NAME=VALUE` line each, each character as it is.
- **INST-89** When install.sh hands over the environment file, the stack shall keep no line of the one before.
- **INST-90** When a driver, the sweep or the stack's executor (JOB-04) starts in its container, it shall take the variables of the environment file over those of its image, but for `PATH`, `HOME`, the services' addresses (SVC-71) and the variables that name certificates (STK-16), which stay the image's and the compose file's.
- **INST-91** If the environment file is missing in its container, then each driver that has a container, the sweep and the stack's executor (JOB-04) shall each refuse to start, naming the file and `./install.sh`.
- **INST-92** run.sh shall not read the environment file: a run started in a terminal takes its shell's environment.

See [SECURITY.md](SECURITY.md) for how the file is written and read (INST-93..INST-95).

### Docker's build cache

- **INST-39** When `/etc/docker/daemon.json` (missing, empty or whitespace only: no settings) keeps less than 40 GB of build cache and no containers but the services' (STK-01) are running, install-host.sh shall, in a run as root that none of INST-10, INST-59, INST-145 and INST-146 has stopped, set the BuildKit garbage collector to keep 40 GB:

```json
{ "builder": { "gc": { "enabled": true, "defaultKeepStorage": "40GB" } } }
```

- **INST-40** When install-host.sh changes `/etc/docker/daemon.json`, install-host.sh shall keep whatever else the file says.
- **INST-48** When install-host.sh changes `/etc/docker/daemon.json`, install-host.sh shall save the old file as `daemon.json.bak`, replacing an existing `daemon.json.bak`.
- **INST-49** When install-host.sh changes `/etc/docker/daemon.json`, install-host.sh shall restart Docker, however often Docker was started right before (as Sysbox's package does).
- **INST-149** If Docker does not start when install-host.sh restarts it (INST-49), then install-host.sh shall warn that the build cache is set and that Docker is down, and go on.
- **INST-150** When install-host.sh is run, in a run as root that none of INST-10, INST-59, INST-145 and INST-146 has stopped, while systemd says that Docker's unit has failed (as INST-149 may leave it) and `/etc/docker/daemon.json` keeps 40 GB or more of build cache or has the garbage collector disabled, install-host.sh shall start Docker; where the file is so and Docker is down because somebody stopped it, it shall leave Docker as it is.
- **INST-151** When install-host.sh is to install Sysbox or to restart Docker while the services' containers (STK-01) are the only ones running, install-host.sh shall remove them first (stopped ones are not enough: Sysbox's package does not install beside a container, running or not) and, once Docker runs again, whether or not what it did succeeded, bring them up as the unit of STK-03 does, so that a host whose services always run can still be changed.
- **INST-154** When install-host.sh is run, in a run as root that none of INST-10, INST-59, INST-145 and INST-146 has stopped, after a run that was cut short at any moment (killed, say), install-host.sh shall, once Docker runs, bring up the services' containers that the earlier run had removed and not brought up again (INST-151), whether or not there is anything left to install or to restart Docker for, and leave the Docker broker running with the code and the unit of this run, restarting it where the one that runs was started with others.
- **INST-104** If `/etc/docker/daemon.json` holds more than whitespace and is not valid JSON or not a JSON object, then install-host.sh shall stop with an error message naming the file, before changing it.
- **INST-41** If containers other than the services' (STK-01) are running when the build cache would be configured, then install-host.sh shall leave `/etc/docker/daemon.json` unchanged and say so.
- **INST-42** While `/etc/docker/daemon.json` keeps 40 GB or more of build cache, or has the garbage collector disabled, install-host.sh shall leave the file unchanged.
- **INST-43** install.sh shall only check the build cache setting and, if it is not set, name the command that sets it (`sudo ./install-host.sh --user NAME`).

## Configuration

### Project file

- **CFG-30** When NAME runs `run.sh --import FILE`, run.sh shall hand what FILE holds to the Docker broker (`stack.import`, STK-08), and the sandbox shall put this machine's settings, the roles, each project group, project and authentication and each authentication's file that FILE holds in the place of the one of that name, leave each that FILE does not name as it is, and tell the services as of a save (USR-05); run.sh shall then print one line for each it put there, without its content, and exit with status 0.
- **CFG-31** When NAME runs `run.sh --export FILE`, run.sh shall write into FILE (SEC-137) one JSON object that holds all that CFG-30 takes, as it is kept, the secrets of the authentications and the content of their files among it, and no agent's login, neither the signing key, the issuer nor the registered provider (AUTH-37, AUTH-38), of which each machine has its own and nothing of a session or a run, so that an import of FILE on a machine without settings gives the same settings and authentications; it shall then print FILE's path and exit with status 0.
- **CFG-32** If FILE of `run.sh --import FILE` gives its group or other users any permission, is not one JSON object of the form that CFG-31 writes, holds more than 16 MiB, holds what a save of the same in the web UI would refuse (a value that its declaration does not allow, CFG-18, CFG-19, CFG-26, AUTH-43), or holds `(saved, not shown)` for a secret of which none is saved under that name, then the sandbox shall change nothing, and run.sh shall name each thing at fault, no secret's value among them, and exit with status 1.
- **CFG-33** Neither run.sh nor install.sh shall have an option that shows or saves a single setting: from the command line the settings are changed by an import alone (CFG-30).

## Services

Layer 3 of the sandbox ([ARCHITECTURE.md](ARCHITECTURE.md#layers)) is its services: the sandbox
service (the sessions, which these requirements call the session daemon, and every run's host
stage), the agent service, the credentials service, the plugin data service, the credential proxy,
the delegation service and the polling service. Each is one daemon per user in a container of its own,
built on one common base, the **service interface**: its server half, which every service daemon is built
on; its client half, the **service client** of layer 4, the one way any process above layer 3 reaches a
service; and the wire between them. A service is found by its name, at an address (SVC-71), and reached
over TCP, so that nothing between it and its callers assumes one machine. The services reach the host's containers and images through the
**runtime port** alone (layer 2, [Runtime port](#runtime-port)); the Docker broker (layer 1), its
backend, is no service of layer 3. They keep their state through the **storage port** alone (layer 2,
[Storage port](#storage-port)).

A **caller** is whoever sends a service a request: the **driver** (the driver interface, layer 5, in
run.sh's run or a driver's container of the stack), a plugin's or an agent's code for a run
(its hooks, its credentials' mints, its token provider, a process it starts, a page command or server of
the run), a plugin's or an agent's code without a run (a polling job, an agent's sign-in),
a job executor, a session's holder, a run's agent container or a container beside it. A **job** is a process that plugin or agent
code runs in for a service; a long-lived
one, a source's **job worker** in the polling service (POLL-10), runs many calls of that source in turn. Where a
requirement hands something to **the run's container**, or calls it `container@<run>`, it means the container the agent runs
in, `sandbox-<RUN_ID>`; the one of SBX-32, in which the run's process runs, is meant where it is named beside the run's executor's. A
**job executor** (JOB-01) is the program that starts the jobs: it connects to the services and takes their
jobs from them, so that neither a service nor a driver starts plugin or agent code. A run is
**open** on a service from the driver's `open_run` until its `close_run`, or until no connection of the
run's process has held it open for a while (SVC-34); no service knows a run by a process ID. A run is **kept** (its record marked deleted) when its last session is deleted while an item
that is not done (an open pull request) is listed on its branch, or while a run it started is still
kept (SVC-54..SVC-56); it is **deleted for good** once its last session is deleted and nothing keeps
it, or, for a kept run, once the sweep finds nothing keeping it any more (SVC-57..SVC-59).

How the services came to be, stages 4 and 5 of the restructuring among it, is in the history of this file.

### Stage 6 of the restructuring, in three steps

Three pull requests, all three built: 6.1, then 6.2, and after it 6.3. Each has acceptance tests of its own; an ID in several steps is in each for what that step brought.
How the steps are built, the move's table and what was to be shown first: [ARCHITECTURE.md](ARCHITECTURE.md#stage-6).

| Step | What | Requirements it adds or changes | Removed | Needs | To update to it |
|---|---|---|---|---|---|
| 6.1 | **Components on their own**: requirements, security requirements, models, architecture and README of each lie with it; nobody names another, by a check that is through with it when the step is merged | CMP-01..CMP-10, CMP-12..CMP-14; SPEC-02, SPEC-06, SPEC-07, SPEC-12, SPEC-48, SPEC-50; GW-12; SEC-146; split from others so that each names its own component alone: STK-42..STK-44, SEC-143..SEC-145, TOK-75, VM-128, UPX-42, VPN-08, AGT-97..AGT-102; and some 220 more in their wording alone | CMP-11 (never built), CMP-15..CMP-19 (on the making of this step alone), PLG-63, SPEC-09, SPEC-26..SPEC-39, SPEC-41..SPEC-47 | stage 5 | `install-host.sh`, `./install.sh` (the compose file's drivers come from their manifests) |
| 6.2 | **What the user has entered is the sandbox's**: settings and projects kept by the sandbox service, authentications by the credentials service, logins by the agent service, all entered in the web UI; one command imports, one exports; Copilot has a sign-in too; for Google the sandbox is its own identity provider, registered there once by the user, with an uploaded credential file beside it and nothing of the host; nothing of the home is opened or mounted, and the user's executor gives way to the stack's; the migration script imports what there was | CFG-01, CFG-03, CFG-19..CFG-22, CFG-29..CFG-33; AUTH-01, AUTH-03, AUTH-04, AUTH-07, AUTH-16, AUTH-20, AUTH-24, AUTH-27, AUTH-28, AUTH-37..AUTH-47; SET-03, SET-04, SET-09, SET-10, SET-31, SET-36, SET-43, SET-44, SET-52, SET-55, SET-70; USR-01..USR-05, USR-09, USR-12..USR-14, USR-16, USR-19, USR-23; AGS-08..AGS-10, AGS-13, AGS-16, AGS-17; AGT-06, AGT-10..AGT-13, AGT-15, AGT-16, AGT-18, AGT-19, AGT-21, AGT-22, AGT-25, AGT-31..AGT-33, AGT-38, AGT-39, AGT-43, AGT-44, AGT-46, AGT-47, AGT-50, AGT-84..AGT-86, AGT-90..AGT-96; WEB-06, WEB-47..WEB-49, WEB-62, WEB-71..WEB-73, WEB-132, WEB-188, WEB-232, WEB-250, WEB-344; CA-02, CA-04, CA-05; CPX-03; DEV-66; INST-88, INST-140, INST-161, INST-162; JOB-01, JOB-03, JOB-05, JOB-06; POLL-03, POLL-25, POLL-48; SBX-17, SBX-38; STK-08, STK-14, STK-28, STK-30, STK-37; SVC-25, SVC-27, SVC-33, SVC-41, SVC-43, SVC-50; TOK-28, TOK-67, TOK-75, VM-128, UPX-42, UPX-08, UPX-13, UPX-14, UPX-23, VM-59, VM-89; WEB-103, WEB-105..WEB-107, WEB-173; SEC-09, SEC-48, SEC-108, SEC-109, SEC-122, SEC-123, SEC-126, SEC-129, SEC-135..SEC-138, SEC-140..SEC-142, SEC-146, SEC-147; MIG-07, MIG-16..MIG-19. In AGS-11, AGS-12, CPX-09, INST-90, INST-91, INST-94, JOB-04, NET-09, POLL-05, POLL-21, POLL-27, POLL-31, POLL-36, SBX-57, SEC-30, SEC-99..SEC-101, SEC-124, STK-03, STK-06, STK-29, SVC-44, UPX-07, USR-25, WEB-55, WEB-185 "the stack's executor" alone is new; in INST-27, INST-29, INST-30, INST-102, INST-109, INST-157 INST-51 has gone | AGS-03, AGS-14, AGS-15; AGT-27..AGT-30, AGT-40..AGT-42, AGT-51; AUTH-02, AUTH-05; CFG-11, CFG-25; DEV-72; INST-28, INST-45, INST-50, INST-51; POLL-22, POLL-46, POLL-47; SEC-13, SEC-24, SEC-47; SET-07, SET-08, SET-11, SET-12, SET-29, SET-68; USR-07, USR-08, USR-11, USR-17, USR-20..USR-22, USR-24, USR-26; and, never built, AUTH-30..AUTH-36, NET-12, SEC-139 | 6.1 | `install-host.sh`, `./install.sh`; from the default branch's version the migration script first |
| 6.3 | **Images and logs**: three images by trust boundary and the web server's, pulled by digest; the host's part as an archive; the runs' containers log through Docker | STK-02, STK-05..STK-07, STK-11, STK-13, STK-15, STK-16, STK-21, STK-28, STK-30, STK-33, STK-34, STK-38..STK-43; INST-37, INST-134, INST-135, INST-163; LOG-20; SBX-32, SBX-38, SBX-51, SBX-60; SEC-28, SEC-122, SEC-124; SVC-52; USR-16; WEB-335 | | 6.2 | `install-host.sh`, `./install.sh`, both out of the new archive |

The compose file's template is at version 11 (STK-09): 6.2 took 10 and 6.3 took 11. Neither step carries a session over.

### The client half

- **SVC-68** If code under `src/`, `drivers/`, `plugins/` or `agents/` breaks a rule of [ARCHITECTURE.md](ARCHITECTURE.md#rules) on what a layer may use (a layer uses one that is neither its own nor the one below it, such as the driver interface a service; a service uses another service or a layer above it; a driver uses anything but the driver interface, except that `run.sh` starts, and never imports, the one program of the runtime port's by which it asks the Docker broker (SVC-88); a plugin or an agent uses more than its interface and what that may use), then `tests/unit/test_architecture.py` shall fail, naming the file and what it uses.
- **SVC-82** If an op of a service declares an argument that is a process ID, or code under `src/services/`, `src/interfaces/`, `drivers/`, `plugins/` or `agents/` that runs on the host hands its own or another process's ID to another process (in a request, a record, an entry, a file, an argument or a variable), looks a process up under `/proc` by an ID it was given or found there, or sends a signal to a process that neither it nor a process it started itself has started, then `tests/unit/test_architecture.py` shall fail, naming the file and the line; a supervisor (the process that adopts whatever a job, or one call within a job, leaves behind, SVC-42) may look up under `/proc` and signal its own descendants, in the modules [ARCHITECTURE.md](../src/interfaces/driver/spec/ARCHITECTURE.md#jobs-and-their-executors) names as supervisors' alone; comments, docstrings and test code are not checked.
- **SVC-83** If a driver, or a module of the driver interface that a driver's or a run's process imports, directly or through another, loads a `plugin.py` or an `agent.py`, or starts a program of a plugin's or an agent's or a command its manifest or its `register(api)` names, or if a service does, then `tests/unit/test_architecture.py` shall fail, naming the file and the line; comments, docstrings and test code are not checked.
- **SVC-84** If host code outside the service interface (`src/services/interface`), the manifests and install.sh names a service's port, reads `CLAUDE_SANDBOX_SERVICES` or opens a connection to a service itself, or names a `daemon.sock`, then `tests/unit/test_architecture.py` shall fail, naming the file and the line; comments, docstrings and test code are not checked.
- **SVC-88** If host code outside the runtime port's Docker adapter, by which the program that run.sh starts for its token, an export or an import asks on the stack's own socket too (SEC-123, SEC-125, SEC-136), and the broker names a path of the host as a mount's source, makes, binds or connects to a unix socket that has a path or a name (a pair of sockets between a process and its own child has none), or starts `systemd-run`, or a plugin's or an agent's host code starts a process that is to outlive the call that started it (one the function that starts it does not wait for) other than by `run.start_process` (SBX-38), then `tests/unit/test_architecture.py` shall fail, naming the file and the line; comments, docstrings and test code are not checked.

### The services' containers

The services run as containers, one for each, all started from one compose file that root alone may
write, and so do the drivers that keep running, the sweep and the stack's executor. A user who is not in the
`docker` group restarts and updates them through the Docker broker, which acts on that file and on the few **options** of
STK-28 and nothing else. `run.sh` alone is a process of the host: a thin client of the sandbox service. **Root's program** is
the broker with its `stack.py`. What the sandbox keeps is in one Docker volume, and its keys in a directory of root's.

These requirements go on calling the places in that volume by the paths that the stack's containers have them at, below their own home directory (STK-40), `~/.local/state/claude-sandbox`,
`~/.agent-workspaces` and `~/.local/share/claude-sandbox`. Nothing is
kept at these places on the host any more (STK-21).

**Known limit: one user of a machine.** Since part 4.3a two users of one machine can no longer each run the sandbox. The services' ports
are the manifests' (SVC-73, STK-10), and there is one Docker broker, one compose file, one compose project, one block of addresses for the
services for a machine, all of them the user's for whom `install-host.sh` was last run (STK-18). Stage 5 leaves
the limit as it is: the user decided that a second user of a machine is not part of it.

- **STK-01** Each service of layer 3 shall run as one container of the compose project `claude-sandbox`, started from the compose file `/etc/claude-sandbox/compose.yml`, and no service as a systemd user unit.
- **STK-02** When install-host.sh has set up the Docker broker, install-host.sh shall write the compose file from the template it was started with, with NAME's uid and gid and the address range of the runs' networks (INST-144), owned by root and writable by root alone, naming for each service and each container of STK-30 its image, its command, its networks, its published port, its environment and what it mounts, but for what the options of STK-28 say, and no other container.
- **STK-03** install-host.sh shall install and enable the system unit `claude-sandbox-stack.service`, which starts every container of the stack once Docker runs, with the options of STK-28 as last given, so that the services, the drivers' containers, the sweep and the stack's executor run after a boot without a login of NAME. (PoC: lab/035-root-unit-compose)
- **STK-04** When a container of the stack ends without having been stopped by a command, the runtime shall start it again within 5 s where it had run for 10 s or longer, and otherwise after a wait that grows with each such end, to 60 s at most.
- **STK-05** When install.sh runs from what the archive of the host's part was unpacked to, without `--help`, and none of INST-21, INST-53, INST-59, INST-60, INST-61, INST-140 has stopped it, unless systemd does not run (SVC-05), it shall hand root's program, as one of the stack's options (STK-28), the digest that the archive's list gives for each image of STK-38 and for each that is a driver's own (STK-30), and root's program shall fetch by its digest each that the machine does not have, before `stack.up` changes anything; if one cannot be fetched, then `stack.up` shall answer with the kind `failed`, naming the image and why, and install.sh shall stop with that message and exit status 1, the stack going on as it was; at a boot and at a restart root's program shall fetch nothing.
- **STK-06** When the images are handed over or built (STK-05, STK-39), install.sh shall have the Docker broker bring the stack up (STK-08), making anew each container of the stack whose image, definition, log level (SVC-07) or options (STK-28) have changed, or for which a secret, a directory or a file it has mounted is another than when it was made (also where the attempt that first found so failed), and each that has ended and that was on a network that is gone, with which it could not start again, and no other, and wait until every container of the stack says that it is ready (`stack.status`: a service once it answers a `ping`, a driver and the stack's executor once they are connected to each service they use, the web server and the sign-in once each answers at its port); if one does not within 60 s, then install.sh shall stop with an error message naming each such container and the commands of SVC-08, and exit status 1.
- **STK-07** Each container of the stack, each run's container, its executor's and each plugin's process's shall run the code of its own image alone (STK-30, STK-38), and nothing shall mount a checkout into one: another version shall take effect for them with the next `./install.sh`, and for a run with its next start after it.
- **STK-09** If there is no Docker broker for NAME, no compose file, or one whose template's version (`stack.status`) is not the checkout's, then install.sh shall stop with an error message naming `sudo DIR/install-host.sh --user NAME`, and exit status 1, before it ends a session or changes the stack.
- **STK-10** The stack shall publish on the host no port but these: the sandbox service's, at the port its manifest declares (SVC-73) and on `127.0.0.1` alone, for run.sh; and those of one container of the one driver whose manifest has it **published** (`published`), at the address and the ports that this driver's flags of install.sh say.
- **STK-11** The diagnostics of each container of the stack (LOG-10) shall go to the host's journal under the identifier `claude-sandbox-<name>`, `<name>` a service's (SVC-71) or one of STK-30, and those of the containers that the sandbox service starts for a run (SBX-32, SBX-38) to Docker's own log of that container and not to the journal, of which at least the last 10 MiB shall be kept while the container is there, each line naming its run or session (LOG-29).
- **STK-13** When install.sh has brought the stack up on another image than before, install.sh shall remove each earlier one of the images of STK-38 and of the web server's that is the user's and that no container uses.
- **STK-14** If the compose file's template gives a container the host's network, PID or IPC namespace, `privileged`, a capability, a device, Docker's socket, a mount other than those [ARCHITECTURE.md](ARCHITECTURE.md#the-stack) lists for it, or a published port other than STK-10's, puts a driver's container on another network than its manifest gives it, gives any container but the sandbox service's the broker's socket, or any at all a directory or a file of the user's home, then `tests/unit/test_architecture.py` shall fail, naming the container and the key.
- **STK-15** If the host's Docker Engine, as the Docker broker answers it, is older than 28.0, then install.sh shall stop with an error message naming its version and the one needed, and exit status 1, before it fetches or builds an image or changes the stack.
- **STK-16** install.sh shall hand root's program, as one of the stack's options (STK-28), the certificate authorities that the host's system store holds as it runs, and every program in a container of the stack, in a run's container, in its executor's and in a plugin's process's shall check the servers it connects to against these alone, or against Debian's of its image where the host has no store, whatever the environment of a run names.
- **STK-45** Where the host's system store holds a certificate in DER, as `update-ca-certificates` leaves one that was added to the host in that form, install.sh shall hand over (STK-16) and lay into the build's context (STK-39) that certificate as PEM, and all else as the store holds it.
- **STK-17** If a port that the stack publishes (STK-10) is taken at its address by another program as the stack is brought up, then `stack.up` shall answer with the kind `failed`, naming the port and whose it is, and install.sh shall stop with that message and exit status 1, leaving what listens there as it is.
- **STK-21** The sandbox shall keep its state, the runs' mirrors, the projects' data and the plugins' volumes in one Docker volume, `claude-sandbox-<uid>` with NAME's uid, which root's program makes where it is missing, and nothing of them in the user's home: the containers of the stack shall see in it, below their own home directory `/home/sandbox` (STK-40), the directories `~/.local/state/claude-sandbox`, `~/.agent-workspaces` and `~/.local/share/claude-sandbox`, each container only what [ARCHITECTURE.md](ARCHITECTURE.md#the-stacks-volume) lists for it.
- **STK-22** The stack's volume shall be there with all it holds after a restart of Docker or of the machine and after each run of install.sh and of install-host.sh, also one that installs Sysbox, restarts Docker (INST-151) or is run for another NAME (STK-18), and nothing of the sandbox's shall remove it.
- **STK-27** If root's unit is to bring the stack up (STK-03) before `./install.sh` has handed root's program the stack's options for the first time (STK-28; after install-host.sh, say), then root's program shall start no container, and end with an error message in the journal that names `./install.sh`.
- **STK-28** When install.sh brings the stack up, it shall hand root's program as the stack's options which drivers are skipped (INST-26), where and how the driver that is published is reached (STK-10), the images (STK-05), the host's certificates (STK-16, STK-37), the environment file (INST-88) and the flags it was run with (INST-161), and root's program shall keep them, where root alone can read them, in place of those it had, and go by them until it is handed others, also after a boot.
- **STK-29** Root's program shall make the stack's service key where there is none and from it the driver's token and the stack's executor's (SEC-99), and keep these, the environment file (INST-88) and what secrets a driver's container is handed (SEC-124) in a directory of root's outside every home, `/var/lib/claude-sandbox/<uid>`, from which it hands each container of the stack those of SEC-124.
- **STK-30** Each container that a driver's manifest declares (CMP-14), the sweep and the stack's executor (JOB-03) shall run as one container of the stack, a driver's under the name that its manifest gives it, the other two as `sweep` and `jobs`: from the image that STK-38 gives it, reaching the services by their names on the network the services are on (SVC-71), or, where its driver's manifest names one, from an image **of the driver's own**, reaching no service.
- **STK-31** If the address at which the web UI is published is not there when the stack is brought up at a boot (a VPN's, say, that comes up later), then root's program shall bring up every other container of the stack, and the Docker broker shall look for the address at least once every 60 s and, once it is there, have the web server's container started, bringing up nothing else of the stack meanwhile.
- **STK-33** No image that the archive's list names (STK-05) shall hold an agent's program (what an agent's `install.sh` installs: each is in its agent's session images alone, which are built on the user's machine), or, beside the sandbox's own code, anything but what its licence lets anybody pass on: Debian's packages of its section `main` and the Python packages of `uv.lock`, and in an image of a driver's own (STK-30) what that driver's requirements name.
- **STK-37** When install.sh brings the stack up, it shall hand root's program, as one of the stack's options (STK-28), the certificates that were added to the host by hand: each file in the host's `/usr/local/share/ca-certificates` and the directories in it, with its name, at most 512 KiB together, which leaves 128 KiB of a run's plan (USR-06) for everything else in it, and which root's program shall keep and hand the stack's executor's container alone, for the plans of the runs that ask for them (USR-03); a file changed there shall count from the next `./install.sh` on; if they hold more, then install.sh shall stop before it hands root's program anything, with an error message naming their size and the limit, and exit status 1, the stack and its options staying as they were.
- **STK-38** The sandbox's own code shall be in three images, one for each trust boundary, each of which holds only the code that the commands of its containers use, directly or through what that imports, and only the Python and Debian packages which that code needs, and shall name the commit it was built from (LOG-20):

| Image | The containers it is for | Holds beside that code |
|---|---|---|
| `claude-sandbox-services` | the seven services (STK-01) | as data that none of its programs loads or runs: what a session's image is built from (INST-134), the plugins' and agents' files among it |
| `claude-sandbox-runs` | a run's own container and its executor's (SBX-32), the plugins' processes (SBX-38), the stack's executor (`jobs`, JOB-03) | the plugins and the agents, and the Debian packages that their manifests name in `hostPackages` |
| `claude-sandbox-drivers` | each driver's container that has no image of its driver's own, and `sweep` (STK-30) | the plugins' and agents' manifests with the files that these name in `keysFrom`, and nothing else of theirs |

- **STK-39** When install.sh is run from a clone of the repository, which has no list of digests, it shall build the images of STK-38 and the web server's itself, through the runtime port and by the recipes and from the inputs from which the images that the archive's list names (STK-05) are built, each unless the one of its name on the machine was built from the same inputs, and have the stack run these; each step of such a build that fetches something shall check the servers against the certificate authorities of the host's system store too (STK-16), which lie in the build's context, are mounted into that step alone, are in no layer and not in the finished image, and do not count among the inputs that are compared; if a build fails, then install.sh shall stop with the build's last lines and exit status 1, before it ends a session or changes the stack.
- **STK-40** Each image of STK-38 shall have a user `sandbox` of uid and gid 1000 with the home directory `/home/sandbox` and hold nothing of any host or user, and each container from it shall run with NAME's uid and gid whatever these are, find for that uid a user `sandbox` with that home directory in its `/etc/passwd`, and have the certificate authorities of STK-16, all handed to it as it starts, so that one image serves every user.
- **STK-41** If an image of STK-38 holds a file of the sandbox's code that none of its commands uses and that the table of STK-38 does not name, lacks one that they use, or has a Python package that its code does not import, directly or through another package, then the unit tests across components shall fail, naming the image and the file or package.

### A run's plan and what the user has entered

- **USR-01** No container of the sandbox shall have a directory or a file of the user's home, or one that a setting names, mounted, and no code of the sandbox's shall open one, but for `run.sh`'s export and import (CFG-30, CFG-31), what install.sh reads of the files its flags name and of the host's certificates (STK-16, STK-37) and the migration script; if other code does, then `tests/unit/test_architecture.py` shall fail, naming the file and the line.
- **USR-25** If a variable of USR-15 that `--env` names (INST-88) holds an address on the host's loopback, then install.sh shall stop with the error message of USR-15 and exit status 1, before it ends a session or changes the stack, since the jobs without a run, which the stack's executor runs in its container, do not reach it either.

### The runs' networks

- **NET-05** While two runs run, no container of one shall be able to open a connection to a port of a container of the other, whatever address it uses and whichever user started the runs. (PoC: lab/026-cross-network-netadmin)
- **NET-09** The sandbox shall have the name `host.docker.internal` lead to the host in the credential proxy's container, in the stack's executor's, in the container of an agent's sign-in (SBX-57), in that of the web UI's sign-in, in each run's executor's container and in each container of a plugin's process (SBX-38), so that a route, a mint or a proxy that the environment file names reaches a service of the host that listens on another address than loopback (CPX-10, USR-14, USR-15).

### Files belong to their service

- **SVC-50** Each service alone shall write the files it keeps (its directory, SVC-10), and plugins and agents shall write no file on the host themselves: the credentials a run's container gets go through the credentials service, the web UI's items and a plugin's own state (its known hosts, pid files, logs, caches) through the plugin data service, the agent's home copies and login through the agent service, and a volume a plugin's container works in (an editor's data, say) through the sandbox service (SBX-37); a file that a plugin's or an agent's code writes under `/tmp` of the container it runs in is not one on the host.
- **SVC-51** If code on the host writes a file in a place SVC-50 gives another owner (opening a file to write, replacing, removing or renaming one, making a directory or a link, changing a mode or owner), then `tests/unit/test_architecture.py` shall fail, naming the file and the line; the check covers a plugin's or agent's own host code (`plugin.py`, `agent.py`, their `host/` modules and the programs they ship and start) as well as every file-writing command that code starts (`mkdir`, `rm`, `ln`, `chmod`, `chown`, `mv`, `cp`, `touch`, `tee`, `install` and the like, through `subprocess`, `os.system`, `os.exec*` or a shell), and a service's modules; a file written under `/tmp` by a plugin's own process (SBX-38) is not checked.
- **SVC-52** If a file that the command of a container in the compose file's template (STK-02), the command of a container that a driver's manifest declares without an image of the driver's own (CMP-14, STK-30), or the command a service manifest declares (SVC-02), names is missing from the tree or is not executable there, then `tests/acceptance/test_unit_commands.py` shall fail, naming the container or the manifest and the file.

## Runtime port

- **RTM-06** If host code outside layer 3 uses the runtime port, or host code outside the port's Docker adapter and layer 1 uses the broker, names one of the broker's operations that the port has under no such name (`sandbox.create`, say) or starts the `docker` command, then `tests/unit/test_architecture.py` shall fail, naming the file and the line; `install.sh`, `install-host.sh` and what they run, the program of the port's that `run.sh` starts (SVC-68), comments, docstrings and test code are not checked.

## Storage port

- **STO-14** If host code outside layer 3 uses the storage port, host code outside the port uses its backend, a service opens another namespace than its own, a service's module reads, lists, writes, renames or removes a file under `$HOME/.local/state/claude-sandbox` that is not one of its working files (STO-01), or code of a driver, the driver interface, a plugin or an agent names a place there, then `tests/unit/test_architecture.py` shall fail, naming the file and the line; `install.sh` and what it runs, comments, docstrings and test code are not checked.

## Plugins

### Enabling plugins

- **PLG-05** The sandbox shall enable by its settings (PLG-04) each plugin whose manifest says so (`"enabledBy": "settings"`), and every other plugin by its switch (PLG-02).

## Logging

The sandbox's host processes (the web UI server, the service daemons and their jobs, a run's
process, install.sh and the plugins' and agents' host code) write on two channels: **user output**,
for the person who watches what they started (a run's or install.sh's terminal), and
**diagnostics**, for whoever looks into a problem later (the journal of a systemd unit, a terminal
or a log file). A **component** is the service, plugin, agent or tool a line comes from, named in
lower case as the user knows it (`polling service`, `credential proxy`, a plugin's by its name,
`install.sh`). Neither channel has structured (JSON) lines, ships its lines elsewhere or rotates its
files. What a line must never hold is in [SECURITY.md](SECURITY.md#logging) (SEC-86..SEC-90).

### User output

- **LOG-01** The sandbox's Python code that runs on the host (under `src/`, `drivers/`, `plugins/` and `agents/`, the installer included) shall write its user output only through the user output functions of `common.host` (`say`, `step`, `ok`, `warn` and `Die`), and define no function of its own that writes user output (no module's own `say`, `warn`, `log` or `die`).
- **LOG-02** When the sandbox's host code warns the user (`warn`), it shall write the one line `⚠️  COMPONENT: MESSAGE` (the emoji, then two spaces) to its standard error and go on, COMPONENT naming the component that warns.
- **LOG-03** If the sandbox's host code refuses what it was asked (`Die`) in a process that the refusal ends, then it shall write `❌ COMPONENT: MESSAGE` to its standard error and exit with status 1, COMPONENT naming the component that refuses and MESSAGE saying what the user can do about it (the setting, file or command to change).
- **LOG-04** While a run starts, the sandbox shall write one line of user output as each of these stages begins: building the run's image, minting its credentials, starting its container, and starting each sibling container or VM a plugin starts for it; where a stage keeps a log of its own (the credentials service's journal for the run's refreshes, a log file of a plugin's, LOG-15), that line shall name where to find it.
- **LOG-05** If a run goes on with something left out or failed that its user would otherwise find out only later (a plugin left out, a certificate skipped, a logout from a server that failed, a VM or demo that did not start, retries given up, LOG-28), then the sandbox shall warn the run's user (LOG-02), saying what was left out or failed and what happens next.
- **LOG-06** The sandbox shall write no stack trace, and no exception's class name in place of a reason (a bare `KeyError`), to user output: such detail goes to the diagnostics at debug (LOG-12).

### Diagnostics

- **LOG-08** The sandbox's Python code that runs on the host shall write its diagnostics only through the diagnostics logger of `common.host` (`get_logger(COMPONENT)`), each line at one of the levels error, warning, info and debug, and write no diagnostic line with `print` or a logger of its own.
- **LOG-09** When a host process writes a diagnostic line while its standard error is the journal's stream (`JOURNAL_STREAM` names the device and inode of its standard error), the process shall write it as `<N>COMPONENT: MESSAGE`, with no timestamp, N being 3 for error, 4 for warning, 6 for info and 7 for debug, so that `journalctl -p warning` shows its error and warning lines alone.
- **LOG-10** When a host process writes a diagnostic line while its standard error is not the journal's stream (`JOURNAL_STREAM` unset or naming another file: a terminal, a pipe), the process shall write it as `TIMESTAMP LEVEL COMPONENT: MESSAGE`, TIMESTAMP being the local time in ISO 8601 to the second with its UTC offset (`2026-12-19T14:03:07+01:00`) and LEVEL one of `ERROR`, `WARNING`, `INFO` and `DEBUG`.
- **LOG-11** If a diagnostic message holds several lines (the last lines of a command's standard error, LOG-24), then the process shall write each of its lines with the same prefix (LOG-09, LOG-10), so that no line of it reaches the journal or a log file without its level and component.
- **LOG-12** The sandbox shall write diagnostic lines at error, warning and info whatever its environment says, and lines at debug only where its environment sets `CLAUDE_SANDBOX_LOG=debug`; any other value of `CLAUDE_SANDBOX_LOG` leaves debug off.
- **LOG-13** When a host process starts a job (SVC-41) or a run's container, it shall hand the job or the container its own `CLAUDE_SANDBOX_LOG`, where it has one, so that debug on in a service daemon or a run is debug on in its jobs and in the run's container-side helpers.
- **LOG-14** The run container's helpers that the host starts or mounts (the credential proxy's forwarder, a server that a plugin starts there) shall write their diagnostic lines in LOG-10's format, with LOG-12's levels, and in no other (no bare `HH:MM:SS` stamp).
- **LOG-15** The sandbox shall write each line of its log files (those of a plugin's own process and of a container beside the sandbox) in LOG-10's format, at debug only as LOG-12 says, through the plugin data service's append (DATA-03, DATA-10).
- **LOG-16** A job of the service interface (SVC-41) shall write to its standard error no diagnostic line at info or debug, so that the first line of its standard error stays the reason its call failed (SVC-46) and a mint's standard error stays what the run shows as its warning or error.

### When to log

- **LOG-17** If a service daemon or the web UI server cannot start (it cannot listen on its address, SVC-74, its environment file is missing or refused, INST-91, INST-94), then it shall log one error line naming why before it exits with a status other than 0.
- **LOG-18** If a run's start is abandoned (its container does not start, its first mint fails, a plugin's process exits during its start), then the sandbox service shall log one error line naming the run's id and why, besides the error message the run's user sees.
- **LOG-19** If a host component goes on degraded, then it shall log one warning line saying what was left out or failed and what happens next: a plugin left out of a project's catalog (PLG-17), a certificate skipped, a logout from a server that failed, a retried operation given up (LOG-28), the sandbox service refusing a run's request on a container that is not the run's.
- **LOG-20** When a service daemon starts serving, it shall log one info line naming its version (the commit that the image it runs from was built from, STK-38) and its address (SVC-71), and when it stops, one info line saying that it stops and why (a signal, an update).
- **LOG-21** When a service opens, closes or takes back (SVC-37) a run, the service shall log one info line naming the run's id and what it did.
- **LOG-22** When the credentials service mints or refreshes a run's credential, it shall log one info line naming the run's id, the credential's name and when it will be minted again (its refresh deadline), never its value (SEC-86).
- **LOG-24** If an external command the sandbox ran fails and the sandbox logs it, then the line shall name the command, its exit status and the last 5 lines of its standard error (SEC-90).
- **LOG-25** If a long-lived process the sandbox started (a job worker, POLL-10; a plugin's process, SBX-38; a sibling container's process) exits with a status other than 0, then the component that started it shall log one info line naming the process, its exit status and the last 5 lines of its standard error (LOG-24).
- **LOG-26** When a run's start, a run's image build or a VM's creation ends, the line logged for its end shall give how long it took, in seconds.
- **LOG-27** If an operation over several items (certificates, plugins, files, runs) fails for some of them, then the sandbox shall log one line for the operation naming how many of how many failed and which (`a-plugin: 2 of 14 certificates skipped: a.pem, b.pem`), not one line per item.
- **LOG-28** While the sandbox retries an operation a set number of times, it shall log each failed attempt at debug alone, and, if its last attempt fails, one warning line naming the operation, how many attempts failed and what happens next.
- **LOG-29** Each error and warning line of the diagnostics shall name, after its component, what it concerns (the run's id, the project, the plugin, the session or the server), why, and what happens next.
- **LOG-30** While requests, polls and connections succeed or end as expected (a client that disconnects, a probe that finds nothing, an attempt that will be retried), the sandbox shall log them at debug at most, so that a service that answers 1000 requests writes no more lines above debug than one that answers one.
- **LOG-31** If a service refuses a request and answers its caller with the reason (an MCP tool's error, an HTTP status 4xx, a service interface answer of the kind `refused` or `bad_request`), then the service shall log the refusal at debug at most, LOG-19's refusal on a container that is not the run's aside.
- **LOG-32** When the sandbox handles a failure, it shall log it once, where it decides what happens next, and log nothing where the failure is only passed on (raised again or returned), so that each failure shows on one line (LOG-11 aside) of the journal or the log file.
- **LOG-33** If the sandbox ignores a failure and goes on, then it shall log a debug line naming what failed and why, unless what failed is writing the diagnostics itself.

### Repeated failures

A repeated operation is one the sandbox makes again until it succeeds or on a schedule, with no last
attempt: a project's catalog (POLL-26, POLL-30), a source's poll, a credential's refresh, a reconnection.

- **LOG-34** If a repeated operation fails, then the sandbox shall log one warning line naming the operation, what it concerns and why, unless its previous attempt failed for the same reason (the same message): an attempt that fails the same way logs nothing above debug.
- **LOG-35** If a repeated operation fails for a reason other than its previous attempt's, then the sandbox shall log the new reason on a warning line as LOG-34 says.
- **LOG-36** When a repeated operation succeeds after one or more failed attempts, the sandbox shall log one info line naming the operation and how long it failed, in seconds from its first failed attempt.
- **LOG-37** The sandbox shall apply LOG-34..LOG-36 to every repeated operation, the refresh of a run's credentials included.

### Shell scripts

- **LOG-39** When a shell script of the sandbox's (install.sh and install-host.sh included) warns, it shall write `⚠️  COMPONENT: MESSAGE` to its standard error and go on; when it dies, it shall write `❌ COMPONENT: MESSAGE` to its standard error and exit with status 1, COMPONENT being the script's name or the component it speaks for.

A **container shell script** is a shell script that runs in a run's container or a sibling container:
the core's container side (each `container/` directory under `src/`), and a plugin's or an
agent's `root-init.sh`, `agent-init.sh`, `launch.sh` and the scripts of its `container/` and `bin/`
directories. A plugin's or an agent's `install.sh` runs in the image build, before the core's
container side is in the image, and is none. A **stage script** is a plugin's or an agent's
`root-init.sh` or `agent-init.sh`.

- **LOG-40** The sandbox shall define the container side's `warn` and `die` once, in the shell helper `src/common/container/output.sh`, which the image puts at `$SANDBOX_LIB/common/container/output.sh` (`SANDBOX_LIB` being `/usr/local/lib/sandbox` by default), its `warn` writing and going on and its `die` writing and exiting with status 1 as LOG-39 says.
- **LOG-41** The plugin interface's container library (`src/interfaces/plugin/container/plugins.sh`) and the agent interface's (`src/interfaces/agent/container/agents.sh`) shall each load the container helper (LOG-40) before any line of their own runs, so that each script they run or that loads them has its `warn` and `die`.
- **LOG-42** Each container shell script that runs on its own, not loaded by a stage (a plugin's tool, a program of its `bin/`, say), and that warns or dies shall load the container helper from `${SANDBOX_LIB:-/usr/local/lib/sandbox}`, directly or through `plugins.sh` or `agents.sh`, and never from a copy or a path of its own.
- **LOG-43** No container shell script but the container helper (LOG-40) shall define a function named `warn` or `die`, or write a line starting with `⚠️` or `❌` other than through `warn` and `die`.
- **LOG-44** If a stage script calls `die`, then the container's boot shall end there: no later stage script runs, of that plugin or agent or of any other, the agent does not start, and the container's main process exits with status 1.

## Components

The repository is made of components, each of which stands on its own: what is said of it lies with it, it can be tested by itself, and nothing that it is not built
on names it. The root describes the framework alone. Which section of the documents lies where, and how they were moved: [ARCHITECTURE.md](ARCHITECTURE.md#the-move).

- **CMP-01** The components of the repository shall be each directory under `plugins/`, `agents/` and `drivers/`; the pages' folder, `web/`; each service under `src/services/` and their base, `src/services/interface`; each of the interfaces `src/interfaces/service`, `src/interfaces/plugin`, `src/interfaces/agent` and `src/interfaces/driver`; `src/orchestration`, `src/storage`, `src/broker` and `src/common`; `.github`, which holds the repository's CI/CD; and `examples`, the example settings, project groups, projects and roles; whatever lies in none of them is the **root's**.
- **CMP-02** Each component shall have beside its `tests/` a folder `spec/` with the requirements that concern it alone in `REQUIREMENTS.md` and `SECURITY.md`, their formal models in `models/`, and what is to be said of how it is built in `ARCHITECTURE.md`, each of these where it has any (a component that has none of these has no `spec/`), and what a user has to know of it in a `README.md` of its own, but for `.github`, which shall have none: GitHub would show `.github/README.md` on the repository's front page in place of the root's, which has instead what a user has to know of it.
- **CMP-03** The root's `spec/` shall hold only requirements that concern more than one component, each heading of its `REQUIREMENTS.md` and `SECURITY.md` that directly holds one being on a list, `spec/models/shared.txt`, with the reason, one entry for each as in the exempt list (`(shared "FILE: Heading › Subheading" "reason")`); if one is not, or an entry names a heading that is not there or gives no reason, then the model check shall fail, naming it.
- **CMP-04** If two requirements in the repository have the same ID, or one has a higher number than `spec/models/ids.txt` gives as the highest ever used in its area (a line for each area with that ID, `AA-07`, and lines that begin with `;` for whoever reads it), or its area has no line there, then the model check shall fail, naming the ID; when it is run as `check.py --next AREA`, it shall print the ID after that highest one.
- **CMP-05** When the model check is run as `check.py --where ID…`, it shall print for each ID the file and the line that hold its requirement, and exit with status 1 where one has none.
- **CMP-06** If a relative link in a Markdown file outside `lab/` and `research/` leads to no file of the repository, or its anchor to no heading and no `<a id>` of that file, then `tests/unit/test_links.py` shall fail, naming the file, the line and the link.
- **CMP-07** If a file of the root or of a component names a plugin, an agent, a driver, the pages' folder, `web/`, `.github/` or `examples/` that is neither that component itself nor one that it is built on (CMP-22), then `tests/unit/test_mentions.py` shall fail, naming the file, the line and the component named; it shall read every tracked file, comments, documents, models, tests and `.github/` among them, but `lab/`, `research/`, lock files and the README's release notes, look for the names of no other component, so that whoever is built on one of a lower layer may name it, and a plugin, an agent and a driver the services, let nothing pass but the exceptions of CMP-10, and have no list of what is still to be cleared.
- **CMP-08** The check of CMP-07 shall take the names of a plugin, an agent or a driver from the repository alone, so that a new one is covered without a change of the check: its directory's name; from its manifest its title, launchers, variables and those of its flags and of the keys of its settings that are compound, that is, have a capital letter, `_` or `-` after their first character, a flag's two dashes left aside (`someKey` and `--some-flag` are, `image` and a flag that is one plain word are not); and the IDs of the requirements in its `spec/`; and of the pages' folder, of `.github/` and of `examples/` the IDs of the requirements in their `spec/`.
- **CMP-09** The check of CMP-07 shall take as naming a component its path (`plugins/<name>`; of the pages' folder a path with something below it; of `.github/` and of `examples/` none, since the one's place is GitHub's to say and to the other a user is sent), the ID of one of its requirements (as it is written there, `AA-01`: `AA_01`, as a test's function name has it, names none), its section of the settings (`plugins.<name>`, `.plugins["<name>"]`, `.agents["<name>"]`) and each of its names as a whole word, but one that its manifest says is an ordinary word too (`"ordinaryWord": true`: a plugin's that is called as a forge, a drawing tool or a kind of network is) only in quotes or backticks or next to the word `plugin`, `agent` or `driver`, and in quotes or backticks not in the files of a component whose own manifest has that word as the key of a setting or of one of a setting's fields; the project's own name, `claude-sandbox`, and a name made of it that no manifest declares name none, nor does `claude-agent`, the name of the session images of every agent (INST-33), with whatever tag follows it.
- **CMP-10** The check of CMP-07 shall let pass these alone, each by the file and the names in it, and shall fail for one of them that nothing needs any more:

| Who names whom | Why it cannot be otherwise |
|---|---|
| one line of `src/interfaces/driver/host/kernel.json`, and the default of `AGENT` in the `Dockerfile`: `claude` | the agent of a group that names none (SET-48); the image builds by hand with every build arg at its default (INST-37) |
| `src/services/delegation`: `drivers/orchestrator` and `plugins/orchestrator`; `drivers/orchestrator`: `plugins/orchestrator` | one thing in three layers: the plugin's tools ask, the service passes on, the driver does. That the plugin names the driver is no exception: it is built on it (CMP-22) |
| `drivers/web`: `web/` | it hands out the pages of that folder where it is started from a checkout (WEB-343), and its container's web server is built with them (STK-34) |
| `tests/real/` | the tests of the real plugins, agents and drivers together (CMP-20): what two of them break together no component's own tests find |
| a model of the root's (SPEC-07) with its `README.md`: the headings and the IDs of the requirements that it holds against each other, and nothing else; `spec/models/ids.txt`: the highest ID of each area (CMP-04) | it asks whether requirements of several components contradict each other, which no component's own model can; an ID is never used again, so one list has them all |
| this table, and the check itself where it has it | it says whom it lets name whom |
| until they go: `migrate-to-stack.py` with its tests and what the documents say of it (MIG-16), and the sections of these documents on stage 6 | the script knows the version before; the sections say what is moved from where |

- **CMP-12** The unit tests of each component shall pass in a copy of the repository from which every plugin, agent and driver has been removed that is neither the component itself nor one that it is built on (CMP-22), and no test of a component shall import from the tests of another; what unit tests share lies in `tests/support/` and `tests/stubs/`, a stand-in plugin, agent and driver among it, and what acceptance tests share in the root's `tests/acceptance/`; the tests that need real plugins, agents or drivers together, and are of no component that is built on all of these, lie in `tests/real/`, the acceptance tests among them in `tests/real/acceptance/`.
- **CMP-13** `spec/`, `tests/` and `README.md`, the root's and every component's, shall be in no image and among no inputs by which an image is built anew (INST-134).
- **CMP-14** What the installers and the compose file have to know of the components they shall read from the repository's tree and the manifests as they run, and hold no list of plugins, agents or drivers of their own: install-host.sh shall make a driver's containers in the compose file from the `containers` of the driver's manifest (each its image of STK-38 or its own, its command and its networks), and STK-14 shall hold the file that comes of it to the same rules.
- **CMP-20** The repository shall keep each component's tests in its `tests/` folder, split into `unit/`, `integration/` and `acceptance/` (the tests that check a requirement through the interface it names), and the tests across components, which are the root's, in its own `tests/` in the same way, those that run real plugins, agents or drivers together in `tests/real/`; the model check's tests lie in `spec/tests/` and keep no such split.
- **CMP-21** The repository shall keep the image's tests in `tests/e2e/` and the pages' tests in a browser in `tests/e2e/` of the pages' folder, as integration tests, each with its acceptance tests in an `acceptance/` folder there.
- **CMP-22** A component shall count as built on another where ARCHITECTURE.md's rules, as `tests/unit/test_architecture.py` has them, let it use that one, directly or through others: on `src/common` every other; on `src/broker` and `src/storage` `src/orchestration` and what is built on that; on `src/orchestration` each service and what is built on that, but not `src/services/interface`, which is the services' base and none of them and uses nothing of a lower layer; on `src/services/interface` each service and `src/interfaces/service`; on a service `src/interfaces/service`; on `src/interfaces/service` the plugin and the agent interface, on these `src/interfaces/driver`, and on the plugin interface each plugin, on the agent interface each agent; on `src/interfaces/driver` each driver; on a driver the plugin whose manifest says that it is built on it (`builtOn`), and the pages' folder, `web/`, on the driver whose manifest says that it hands out the pages (`pages`); on every other plugin and driver, on an agent and on the pages' folder none of these; `examples/`, whose files set plugins, agents and drivers up together, on every component but `.github/`; `.github/`, which runs and builds them all, on every other component, `examples/` among them; and no other component on `examples/`, and none on `.github/`.

## The requirements' formal model

A formal model, in SMT-LIB, sits beside the text for selected areas: each requirement it covers is a
clause, a condition over situation variables implying values of outcomes, and a re-run is modelled as
the previous run's facts plus this run's. It is an abstract representation of what the requirements
say, not a test of the system, and the markdown stays the source of truth. The model check
(`spec/check.py`) holds a model to the text and asks an SMT solver about it. How it is built, and how an area
is added: [FORMAL_MODEL.md](FORMAL_MODEL.md).

### A requirement's text and hash

- **SPEC-01** The model check shall take as a requirement's text the words after its ID on its bullet line, followed by the content of a fenced code block that comes right after the bullet with only blank lines between; lines indented under the bullet (a note) shall not be part of it.
- **SPEC-02** The model check shall normalize a requirement's text to Unicode NFC, with each run of whitespace (line breaks included) replaced by one space and none at either end, and a link's target left out (`[text](target)` counts as `[text]`), so that a requirement keeps its hash when a document moves, and nothing else changed: its other markup (backticks, emphasis) stays as written, so a change of that alone changes the hash.
- **SPEC-03** The model check shall take as a requirement's hash the first 12 lowercase hexadecimal digits of the SHA-256 of its normalized text, encoded in UTF-8.
- **SPEC-04** The model check shall read a reference to a requirement as `ID@HASH`, its ID and its hash joined by `@` (`INST-25@3f9a1c2b7d10`): the form a later link to a requirement, a test's among them, takes too.
- **SPEC-05** If a reference in a model is not of the form `ID@HASH`, then the model check shall fail, naming the file and the line.

### Models and their sections

- **SPEC-06** The model check shall check each area's model, the root's and every component's (CMP-02), written in SMT-LIB 2, with the version of the Z3 solver the repository pins, over every situation the model's variables and constraints allow.
- **SPEC-07** The model check shall take as a model's modelled sections the headings the model names, each by its file and its heading path, the file being one of the `spec/` folder that the model lies in (`SECURITY.md: Installation and running › install.sh`), one of a component that this one is built on (CMP-22), by its path (`drivers/<name>/spec/SECURITY.md: Web UI › Network exposure`), or, in a model of the root's, one of any component; if a component's model names another, then the model check shall fail, naming it.
- **SPEC-08** If a model names a heading its file does not have, then the model check shall fail, naming the heading.
- **SPEC-48** If a heading of a `REQUIREMENTS.md` or `SECURITY.md`, the root's or a component's, that directly holds at least one requirement is named by no model of the repository and is not on the exempt list of the same `spec/` folder (`models/exempt.txt`), then the model check shall fail, naming each such heading.
- **SPEC-49** If an entry of the exempt list names a heading its file does not have, names a heading a model names, names a heading (file and heading path) that another entry already names, or gives no reason, then the model check shall fail, naming the entry.
- **SPEC-50** When the model check is given a component's path (`check.py plugins/<name>`), it shall check that component's `spec/` alone, needing of the rest of the repository nothing but the requirements that the component's models refer to and what other models name of its headings, and without one the root's and every component's, there being no way to check the root's alone, as many models at once as the machine has processors.
- **SPEC-23** If the solver has not answered a query within 60 seconds, then the model check shall stop it and fail, naming the query's requirement IDs.
- **SPEC-24** If the solver answers a query with unknown, then the model check shall fail, naming the query's requirement IDs and the solver's reason.
- **SPEC-25** If the model check runs longer than 10 minutes, then the model check shall stop and fail.

### Model and text in step

- **SPEC-12** If a reference in a model names an ID that no requirement in the repository has, then the model check shall fail, naming the reference.
- **SPEC-13** If a reference's hash is not the hash of its requirement's current text, then the model check shall fail, naming the ID, the reference's hash and the current one.
- **SPEC-14** If a requirement in a modelled section has neither a clause in the model nor a mark that leaves it out of the model, then the model check shall fail, naming the ID.
- **SPEC-15** If a mark that leaves a requirement out of the model gives no reason (such as "a standalone fact, cannot conflict"), then the model check shall fail, naming the ID.
- **SPEC-16** If a requirement has both a clause in the model and a mark that leaves it out of it, then the model check shall fail, naming the ID.

### What the model check finds

- **SPEC-17** If some situation the model allows satisfies the conditions of two clauses that demand different values of one outcome, then the model check shall fail, naming both requirement IDs, the outcome and the two values, and giving one such situation.
- **SPEC-18** If no situation the model allows satisfies a clause's condition, then the model check shall fail, naming the requirement ID.
- **SPEC-19** If some situation the model allows satisfies the condition under which the model declares an outcome must be decided, and no clause that demands a value of that outcome applies in it, then the model check shall fail, naming the outcome and giving one such situation.
- **SPEC-20** If no situation the model allows satisfies a clause's condition without some other clause that applies also demanding each of its values, then the model check shall fail, naming the requirement ID and the IDs of the other clauses the solver needed to show it.
- **SPEC-21** Where a model waives a gap or a redundancy with a reason, the model check shall list the waiver in its output and not fail on it.
- **SPEC-22** If a waiver in a model gives no reason, then the model check shall fail, naming the waiver.
