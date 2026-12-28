# claude-sandbox

A Docker sandbox for running CLI coding agents autonomously.

The core is repo- and agent-agnostic: it builds an image, starts a container, and launches the
selected agent with every permission prompt disabled. Everything opinionated lies beside it, each part in a folder of its own with a README that says what it does and how it is set up:

- [agents/](agents): the agents there are. Which one runs, and with which of its profiles (its token, version), is each project group's to say; on which model and at which reasoning effort, each role's per group.
- [plugins/](plugins): what a run has besides, each switched on or off by itself: authentication, cloning a repo, a branch of the run's own, private networks, a project's tools and its server.
- [drivers/](drivers): the ways to start and follow runs: a command and a web UI among them.

With the defaults no private key leaves your machine: tokens are minted and refreshed on the host, and the container only sees the current short-lived one.
Everything inside the container is the agent's, and only what crosses to the host is a boundary (see [Security model](spec/SECURITY.md#security-model)).

## Quick start

```bash
curl -fLO https://github.com/ssvenb/claude-sandbox/releases/download/archive/claude-sandbox.tar.gz   # the host's part, and which images belong to it
tar -xzf claude-sandbox.tar.gz && cd claude-sandbox-*/
sudo ./install-host.sh --user "$(id -un)"   # once, as root: Docker, Sysbox and root's part of the sandbox
./install.sh                                # once: checks the host, creates the uv environment, links the drivers' commands into
                                            # ~/.local/bin, has the sandbox's images fetched and brings its containers up
                                            # (./install.sh --help: its flags, and each driver's)
```

An update is the same with the newest archive, and `install-host.sh` only where `install.sh` asks for it. The folder has to stay: the commands lead into it.
Whoever works on the sandbox, or has an ARM machine, runs both out of a clone of this repository: there `install.sh` builds the images itself.

Then set it up, by hand as here or in the web UI:

1. **A project group** in `~/.config/claude-sandbox/settings.json`, and what its projects share in `groups/<group>.json` beside it: which agent, with which profile, who works on the repo.
2. **A role** in `roles.json`: a briefing and, per project group, the model, the reasoning effort and the plugins it brings.
3. **A project**, a file `projects/<name>.json`: its group, its repo and the plugins it switches on.

[examples/](examples) has one of each to copy; what a group, a role and a project may say is in [src/interfaces/driver](src/interfaces/driver/README.md), and what a plugin's or an agent's section
holds in its own README. A run is started with a driver's command or in the web UI ([drivers/](drivers)).

## What the host needs, and what is installed

Docker Engine 28.0 or later with its compose plugin (and [Sysbox](https://github.com/nestybox/sysbox) for a sandbox with a Docker daemon of its own), systemd, `git`, `jq`, `curl` and
[uv](https://docs.astral.sh/uv/). `sudo ./install-host.sh --user NAME` sets up the machine for NAME, an ordinary user, `./install.sh` (as NAME) the rest:
every driver under `drivers/` (`--skip DRIVER` leaves one out). `install.sh` never runs `install-host.sh`: it names what is missing,
with the command. The containers' networks get their addresses from `10.213.0.0/16`; where a route of the
host lies in it, `install-host.sh` says so and stops: give it another range with `--network-range CIDR`.

The sandbox runs in containers, from three images, one for each trust boundary: `claude-sandbox-services`, `claude-sandbox-runs` (what runs the plugins' and the agents' code) and `claude-sandbox-drivers`. Those of
the archive are fetched from `ghcr.io/ssvenb` by their digests, and built anew each week with Debian's updates; a clone's are built on the machine. Either way another version takes effect with the next
`./install.sh`. What the containers are is root's to say, in `/etc/claude-sandbox/compose.yml`,
which `install-host.sh` writes from the template and the drivers' manifests; where an update changes that, `install.sh` says so and stops until `install-host.sh` was run again. They
come up at boot without a login (`systemctl status claude-sandbox-stack.service`), and each one's lines are in the
journal: `sudo journalctl -t claude-sandbox-<name>`, `<name>` the container's: a service's ([src/services](src/services)), a driver's (its README), `user-executor`, the one container that sees some of
your home (below), and `sweep`, which once an hour deletes for good the runs that nothing keeps any more. A run's own processes run in containers
of their own, `claude-sandbox-run-<session>`, `claude-sandbox-executor-<session>` (what executes its plugins' and its agent's code) and one for each process that a plugin leaves running: what these print is in Docker's own log of each
(`docker logs`), and the end of it is kept with the session: `run.sh --log <id>`.

The certificate authorities that the containers go by are those of this machine's system store as `./install.sh` last found it.

Each `./install.sh` goes by its own flags alone: a flag of the last run that it was not given again holds no longer, and it says so.

**What the sandbox sees of your home.** One container, the user's executor, and it sees only what `./install.sh` mounted: the settings directory, to read and write; of what the agents' and the plugins' manifests name
(an agent's config directory, say, which its README names) that which your settings use; and to read alone, where they are there, gcloud's directory and the directories of the files that a federated Google credential names.
`./install.sh` works these out from your settings, and prints each. So:

- After changing a setting that names a path, run `./install.sh` again: until then a run that needs it is refused, and says so.
- What no setting names it mounts, to read alone, with `--mount DIR` (repeatable): the directory of a project's file that `PROJECT_CONFIG_FILE` names, or what a link in one of the others leads to.
- A file that lies directly in the home, which is never mounted, is mounted by itself, as it was when the container was last started:
  a change of it is known with the next `./install.sh` or restart of the machine.

**The sandbox's environment.** `./install.sh --env NAME` (repeatable) hands the sandbox the variable NAME as your shell has it: a proxy (`HTTPS_PROXY`), `GOOGLE_APPLICATION_CREDENTIALS`, what a
setting names as `${VAR}`. With it goes `SANDBOX_SETTINGS_DIR` (the directory of the sandbox's settings, projects and authentications; default `~/.config/claude-sandbox`) where set. The web UI's
runs are started with that environment; a run you start in a terminal takes that terminal's. One that names another `SANDBOX_SETTINGS_DIR` is refused, with a message that names both. A proxy that listens on this machine's
loopback is refused: no container reaches it. Neither `--env` nor `--mount` is remembered: give them with each `./install.sh`. The variables are in no
container's definition, for `--env` may name one that holds a secret; but for a proxy's in the definition of a sign-in that you asked for.

**What the sandbox keeps** (the sessions with their conversations, the runs' records, the copies of `/workspace`, the projects' data) is in one Docker volume,
`claude-sandbox-<NAME's uid>`, which outlives every update and restart; nothing of the sandbox's removes it, and a backup of the home does not have it. On the host root alone gets at it.
As root, `docker volume inspect -f '{{.Mountpoint}}' claude-sandbox-<uid>` says where it lies.

## Who can connect to what

- The sandbox service's port, `127.0.0.1:17810`, which the drivers' commands use, every local user can connect to; without the key it answers nothing. A command asks root's part for that key each time it runs, which
  gives it to your processes alone. No other service has a port on this machine. Where the web UI is, and who reaches it, is its driver's to say.
- Docker publishes a port past the rules of this machine's own firewall (`ufw`, say): only the address a port is published at keeps anybody out. No firewall rule of the sandbox's keeps a local user out, and none of its keys or tokens rests on one.
- Every local user of this machine can open connections to what an agent's container and a demo's container
  listen on, at the container's own address: no firewall rule of the sandbox's keeps them out. What an agent or a demo serves there
  answers them, without a sign-in. So let a project's server show nothing there that another user
  of the machine must not see. No token, key or secret of the sandbox rests on their being kept out.

How it works, and its security model: [ARCHITECTURE.md](spec/ARCHITECTURE.md), [SECURITY.md](spec/SECURITY.md) and what it must do, [REQUIREMENTS.md](spec/REQUIREMENTS.md); each component's own beside it, in its `spec/`.

## The auto-merge's settings on GitHub

CI merges a pull request into `main` by itself once it is approved, its CI is green and it changes only
files under `plugins/` and `web/` ([CI-24 to CI-27](spec/REQUIREMENTS.md#tests-in-ci),
[CI-28 to CI-30](spec/SECURITY.md#tests-in-ci)). Any other change needs the approval of the code owner
that [CODEOWNERS](.github/CODEOWNERS) names ([CI-31](spec/SECURITY.md#tests-in-ci)). The merge uses the
reviewer app, `agent-sandbox-reviewer-app`. The repository's owner sets up by hand:

Before the workflow is on `main`:

- **An environment `auto-merge`** (Settings > Environments), limited to the branch `main`, without
  required reviewers. Where it is missing, GitHub creates it at the first merge, open to every branch.
- **That environment's secrets** `AUTO_MERGE_APP_ID` (the reviewer app's ID) and
  `AUTO_MERGE_APP_PRIVATE_KEY`, not the repository's: any branch's workflow could read those. The key is
  an extra private key of the app, used for nothing else, so that it can be revoked on its own.

Once `CODEOWNERS` is on `main`, in this order:

1. **`main`'s protection**: turn on "Require review from Code Owners", and "Dismiss stale pull request
   approvals when new commits are pushed", so that no approval outlives a later push.
2. **Contents: write for the reviewer app** instead of read, the new permission accepted on its
   installation: only then does its approval count towards the review `main` requires, and can it merge.
   Before step 1, its approval alone would satisfy that review on every pull request.

Until the secrets exist and the app may write, nothing is merged: the log of the `auto-merge` run names a
missing secret, and without the write permission its `Merge` job fails.

The images' packages (`claude-sandbox-services`, `-runs`, `-drivers` and those of the drivers' own) are private when CI has first pushed them: the owner makes each public, once, on its page under
Packages (Package settings > Change visibility). Until then no archive is put on the release, and CI's job for it fails, naming the image ([CI-50](spec/REQUIREMENTS.md#tests-in-ci)).

## Release notes

- **The images come from a registry, and the host's part as an archive**: no clone is needed any more to install or update (see [Quick start](#quick-start)). Run `sudo ./install-host.sh --user NAME` and
  `./install.sh` out of the new archive, or in your clone as before. There are three images in place of `claude-sandbox-host`, which nothing removes: `docker image rm claude-sandbox-host`. The runs' own containers log with
  Docker, no longer in the journal: `run.sh --log <id>`.
- **Each component says itself what it is**: a plugin's, an agent's and a driver's README has what stood here about it. The stack's containers of the drivers come from the drivers' manifests now: run
  `sudo ./install-host.sh --user NAME` and `./install.sh` after updating.
- **The keys by which the sandbox's services know their callers are root's**, no longer files in your home, and one service alone has a port on this machine, `127.0.0.1:17810`: run
  `sudo ./install-host.sh --user NAME` and `./install.sh` after updating. The sandbox needs no lingering any more: `sudo loginctl disable-linger NAME` switches it off, where nothing else of yours needs it.
- **The web UI, its Google sign-in and the orchestrator driver run in containers**: run `sudo ./install-host.sh --user NAME` and `./install.sh` after updating. There is no `claude-sandbox-web` command, no systemd user unit and no Node on this
  machine any more. `serve-oauth.py` is gone: `./install.sh --sign-in HOST` has its place (its `--host`; `--port`, `--domain` and what came after `--` are `--sign-in-port`, `--sign-in-domain` and `--sign-in-flag`).
  With `--bind HOST` a demo has one of the ports 17840 to 17871, no longer any free one.
- **What the sandbox keeps is in one Docker volume**, no longer in your home. A file for a project's `/data` can no longer be put into `~/.local/share/claude-sandbox/data` by hand:
  from the host, root alone gets at a project's data. The copy of a run's `/workspace` is no longer in `~/.agent-workspaces` either: the web UI's VS Code button shows it.
- **Demos are reached through the web UI alone**: run `./install.sh` after updating. No port of a demo's container is published on this machine
  any more. Opened at `localhost`, the web UI links a demo at `http://<RUN_ID>-<port>.localhost:<the web UI's port>/`; behind the sign-in
  as before. Behind a proxy of your own, a demo is `<RUN_ID>-<port>.` before the web UI's name, which the proxy has to pass on.
- **The sandbox's services, and the runs' own processes, run in containers**. An installation of before is moved over once, by a script at the
  repository's root, and then set up like a fresh one: after updating the checkout, run
  `sudo ./migrate-to-stack.py --user NAME`, `sudo ./install-host.sh --user NAME` and `./install.sh`, in this order. The two installers stop, and name the script, until it was run.
  - **The script ends the running sessions**, says how many and which, and stops them in order, their exit hooks included. Each can be resumed; what is only in its
    `/workspace` is lost: **push your work first**. It then copies the sessions, the runs' records, the agents' home copies and the plugins' and projects' data into the
    Docker volume (it checks first that there is room), removes the systemd user units, the command `claude-sandbox-web`, the services' key and tokens and the Docker broker of
    before, and says with which `--bind HOST` to run `./install.sh` where the web UI had one. Where the copy fails, the version before runs on.
  - **What was in the home stays there** (`~/.local/state/claude-sandbox`, `~/.agent-workspaces`, `~/.local/share/claude-sandbox`), and nothing reads it any more:
    the script names the command that removes it. It follows no link in there: a directory of these, or one project's data in there, that you moved elsewhere and linked has to be in its place again first.
    Where `XDG_DATA_HOME` was set, move `claude-sandbox/data` from there to `~/.local/share` first.
  - The credential proxy's container does not reach the host's loopback: a route (`upstream-proxy`) or a `tokenUrl` at `localhost` or `127.0.0.1`
    stops the run. Have that service listen on an address of Docker's bridge too, and name it as `host.docker.internal`.
  - The proxy checks upstreams against the certificates of the host's system store as `./install.sh` last found it, whatever `SSL_CERT_FILE` says in the shell a run is started in.
  - A run's plugins and agent reach the run's own containers alone. `install-host.sh --user root` is refused.
  - The job executor and the hourly sweep are containers too. **A variable of your systemd user session (`environment.d`) reaches the sandbox no more**: name it with
    `./install.sh --env NAME`. Of your home the sandbox sees what `./install.sh` prints: see above for `--mount DIR`.
- **The services answer over TCP on loopback, and plugin and agent code runs under a job executor**: run
  `./install.sh` after updating (it writes the tokens and registers `claude-sandbox-jobs.service`), and
  **stop your running sessions first** (`claude-sandbox --list`, then `--stop <id>`): the new session daemon takes
  back none started before the update. The services take the ports 17810 to 17816 of `127.0.0.1`.
- **The repo, the branch prefix and who orchestrates are the sandbox's own settings now** (#438), and
  nothing reads or migrates the old keys: **edit your files by hand**. In each project's file, move
  `.plugins["git-workspace"].repo` to a top-level `"repo"` and switch git-workspace on there
  (`"plugins": {"git-workspace": {"enabled": true}}`: it no longer runs because a setting of it is
  set); in each group's file, move `.plugins["git-workspace"].branchPrefix` to a top-level
  `"branchPrefix"` (one left behind is refused); in `roles.json`, give each role that orchestrates a
  group `"orchestrates": true` in that group's part (`groupSettings.<group>`), beside its orchestrator
  plugin's switch. A run's own branch is now named once when it is created and kept with it: a run
  created before this update cannot be resumed.
- **The netbird plugin is now the vpn plugin**, with a NetBird and a Cisco AnyConnect service. A
  project's `.plugins["netbird"]` is no longer read, nor migrated: **move its settings by hand** into
  a service of `.plugins["vpn"].services`, e.g.
  `{"plugins": {"vpn": {"services": [{"type": "netbird", "auth": "mesh", "groups": ["sandboxes"]}]}}}`
  (`auth`, `groups`, `keyExpiry` and `hostname` as before). An AnyConnect service
  (`{"type": "anyconnect", "auth": "thm", "server": "vpn.thm.de", "routes": [...], "domains": [...]}`,
  its `auth` an `anyconnect-password` with your username and password) logs in on the host, which
  needs `openconnect`, and routes only the server's split-include networks and your `routes` through
  the VPN. **Its session cookie enters the container**: the agent can reuse it, inside the container
  or out of it, for as long as the server keeps the session valid, which may be beyond the run (where
  the host could not log it out) and beyond 24 hours. List an AnyConnect service only for a VPN you
  would let the agent use in your name.
- **The session daemon is under `HOME` alone** (#381): its socket and the folders of the sessions it
  holds are now always in `$HOME/.local/state/claude-sandbox/sessions`, whatever `XDG_STATE_HOME`
  says, so every process with your `HOME` (run.sh, the web UI, the orchestrator service, a run's
  host stages) reaches the same one. The polling service, the agents' homes and the build lock still
  follow `XDG_STATE_HOME`. Nothing is moved over: **if you set `XDG_STATE_HOME`, stop your running
  sessions (`claude-sandbox --list`, then `--stop <id>`) before you update**, since the new session
  daemon no longer sees the sessions kept under `$XDG_STATE_HOME/claude-sandbox/sessions`.
