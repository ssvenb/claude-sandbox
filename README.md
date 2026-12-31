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
curl -fLO https://github.com/ssvenb/claude-sandbox/releases/latest/download/claude-sandbox.tar.gz   # the host's part of the newest version
tar -xzf claude-sandbox.tar.gz && cd claude-sandbox-*/
sudo ./install-host.sh --user "$(id -un)"   # once, as root: Docker, Sysbox and root's part of the sandbox
./install.sh                                # once: checks the host, creates the uv environment, links the drivers' commands into
                                            # ~/.local/bin, has the sandbox's images fetched and brings its containers up
                                            # (./install.sh --help: its flags, and each driver's)
```

The folder has to stay: the commands lead into it. Whoever works on the sandbox, or has an ARM machine, runs both out of a clone of this repository: there `install.sh` builds the images itself, and `git pull` and `./install.sh` are the update.

### Updates

A version is `<major>.<minor>.<bugfix>`. GitHub mails you the new ones if you watch this repository's releases; nothing on the machine says so, and nothing is updated by itself.

- **A bugfix**, Debian's security updates among them, is this one command, and the runs that are open go on. It brings the newest one of your minor version alone: one that is not the newest any more gets none.

  ```bash
  sudo docker compose -f /etc/claude-sandbox/compose.yml up -d
  ```

- **A new minor or major version** is the newest archive, fetched and unpacked as above, and its `sudo ./install-host.sh --user NAME`; its `./install.sh` too, with your flags, if you use `run.sh`.

**Where a container does not come up**, the command says why; give it again once that is mended. If the web UI's address was not there (a VPN's, after a boot), the web UI alone is down, and the command starts it once the address is.
Where Docker still cannot start one of the containers: `sudo docker rm -f <container>`, and then the command. Nothing is lost with a container.

**Where the command was killed** while it made containers anew, or `install-host.sh` or the migration script while it ran, some containers may be left under another name, `<id>_claude-sandbox-<name>-1`. The next run of the command takes them for right,
the sandbox does not: it says of them that they do not run, and may start no run. Nothing removes them by itself. `sudo docker ps --all --filter name=_claude-sandbox-` shows them; `sudo docker rm -f <container>` removes each; then give the command again.

Old images stay: `docker image prune` removes those that a bugfix replaced, `docker image prune -a --filter label=claude-sandbox.host-image` those of older minor versions too.

**Whoever can write to the registry of the images** (`ghcr.io/ssvenb`) has their own code in the sandbox's containers with your next update, and with it all that these hold: the service key, the authentications with their secrets, the agents' logins.
Not root on this machine, for what a container may do is in root's file. To hold the machine to exact images, write a second file, root's own, with each image's version and digest,
and give it at each run of the command. `install-host.sh` does not name it, and has the newest bugfix brought up; `./install.sh` does not either.

```yaml
# /etc/claude-sandbox-images.yml: each service that `docker compose -f /etc/claude-sandbox/compose.yml config --services` names, with its image's version and digest
services:
  sandbox: {image: "ghcr.io/ssvenb/claude-sandbox-services:0.1.0@sha256:…"}
  jobs: {image: "ghcr.io/ssvenb/claude-sandbox-runs:0.1.0@sha256:…"}
```

```bash
sudo docker compose -f /etc/claude-sandbox/compose.yml -f /etc/claude-sandbox-images.yml up -d
```

**From the version before 0.1.0** (which had a systemd unit for its containers) run, once, out of the new archive's folder or the updated clone, `sudo ./migrate-to-0.1.py --user NAME`. It runs `install-host.sh` itself; open runs go on. It is safe to run again, also if it was cut short between two of its steps;
killed while it made containers anew, it ends with an error until those under another name are removed, as above.
In a clone run `./install.sh` after it.

Then set it up in the web UI, whose address its driver's README says:

1. **The agent's sign-in**, which the dashboard asks for, or a token of it (*General* › *Authentications*), which a profile of the agent names (*Agents*).
2. **A project group** (*Projects*): what its projects share, which agent, with which profile, who works on the repo.
3. **A role** (*Roles*): a briefing and, per project group, the model, the reasoning effort and the plugins it brings.
4. **A project** (*Projects*): its group, its repo and the plugins it switches on.

The sandbox keeps all of it itself: it reads nothing of your home. Each sheet shows its settings as JSON too, and [examples/](examples) has one of each to copy; what a group, a role and a project may say is in
[src/interfaces/driver](src/interfaces/driver/README.md), and what a plugin's or an agent's section holds in its own README. A run is started with a driver's command or in the web UI ([drivers/](drivers)).

## What the host needs, and what is installed

Docker Engine 28.0 or later with its compose plugin (and [Sysbox](https://github.com/nestybox/sysbox) for a sandbox with a Docker daemon of its own), systemd, `git`, `jq`, `curl` and
[uv](https://docs.astral.sh/uv/). `sudo ./install-host.sh --user NAME` sets up the machine for NAME, an ordinary user, `./install.sh` (as NAME) the rest:
every driver under `drivers/` (`--skip DRIVER` leaves one out). `install.sh` never runs `install-host.sh`: it names what is missing,
with the command. The containers' networks get their addresses from `10.213.0.0/16`; where a route of the
host lies in it, `install-host.sh` says so and stops: give it another range with `--network-range CIDR`.

The sandbox runs in containers, from three images, one for each trust boundary: `claude-sandbox-services`, `claude-sandbox-runs` (what runs the plugins' and the agents' code) and `claude-sandbox-drivers`. Those of
a release are fetched from `ghcr.io/ssvenb`, and built anew each week with Debian's updates; a clone's are built on the machine. What the containers are is root's to say, in `/etc/claude-sandbox/compose.yml`,
which is written from the template, the drivers' manifests and what `./install.sh` was given; where a `git pull` changes the first two, a clone's `install.sh` says so and stops until `install-host.sh` was run again. Docker starts them
at boot, without a login and with nothing fetched (`sudo docker compose -f /etc/claude-sandbox/compose.yml ps --all`), and each one's lines are in the
journal: `sudo journalctl -t claude-sandbox-<name>`, `<name>` the container's: a service's ([src/services](src/services)), a driver's (its README), `jobs`, which executes the plugins' and the agents' code that runs
without a run (a project's view, a sign-in), and `sweep`, which once an hour deletes for good the runs that nothing keeps any more. A run's own processes run in containers
of their own, `claude-sandbox-run-<session>`, `claude-sandbox-executor-<session>` (what executes its plugins' and its agent's code) and one for each process that a plugin leaves running: what these print is in Docker's own log of each
(`docker logs`), and the end of it is kept with the session: `run.sh --log <id>`.

The certificate authorities that the containers go by are those of this machine's system store as `./install.sh` last found it.

Each `./install.sh` goes by its own flags alone: a flag of the last run that it was not given again holds no longer, and it says so.

**What you have entered**, the settings, the projects, the roles, the authentications with their files and the agents' logins, is in the volume below, and changed in the web UI alone. To carry it to another machine, or to keep a copy, run
`./run.sh --export FILE`, and there `./run.sh --import FILE`. **FILE holds the secrets of your authentications: keep it like a key, and give it to no LLM.** No login of an agent is in it, nor the sandbox's own identity at Google, which each machine has of its own.

**Google Cloud.** A service account is acted for by the sandbox's own identity, which you register once with Google; no key and no login of yours is needed. *General* › *Google* shows the commands to run there.
Who can act by that identity:

- **Whoever has read the credentials service's part of the sandbox's Docker volume** has the signing key, and can act from anywhere as each service account that let in a subject of the pool, until the key set at Google is replaced
  (*General* › *Google* › *New signing key*). Neither stopping nor removing the sandbox ends that.
- **The plugins' and the agent's code on a run's host side** has the signed tokens of the authentications that the run mints with, each until its end, an hour after it was signed at the latest. The agent's own container has none.
- **A plugin's code that runs without a run** (a project's view, say) can have the signed tokens of every authentication.
- **In an organisation that forbids keys of service accounts**, ask who decides that before you register the sandbox: its signing key is one of the same kind.

**Certificates.** `./install.sh` hands the sandbox what you added to `/usr/local/share/ca-certificates` on this machine, 512 KiB together at most, for every run once the plugin for them is switched on in the settings (*General*). Run it again after a change there.

**The sandbox's environment.** `./install.sh --env NAME` (repeatable) hands the sandbox the variable NAME as your shell has it: a proxy (`HTTPS_PROXY`), what a setting names as `${VAR}`. The web UI's
runs are started with that environment; a run you start in a terminal takes that terminal's. A proxy that listens on this machine's
loopback is refused: no container reaches it. `--env` is not remembered: give it with each `./install.sh`. The variables are in no
container's definition, for `--env` may name one that holds a secret; but for a proxy's in the definition of a sign-in that you asked for: whoever may look at that,
which takes root or the `docker` group, reads there a password that the proxy's address holds.

**What the sandbox keeps** (what you have entered, the sessions with their conversations, the runs' records, the copies of `/workspace`, the projects' data) is in one Docker volume,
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
files under `plugins/` and `web/`: the reviewer app's approval is enough, or that of a person with write access.
A pull request from a fork it never merges. Any other change needs the approval of the code owner
that [CODEOWNERS](.github/CODEOWNERS) names. The rules in full are in CI's own
[requirements](.github/spec/REQUIREMENTS.md#tests-in-ci) and [security requirements](.github/spec/SECURITY.md#tests-in-ci). The merge uses the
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
Packages (Package settings > Change visibility). Until then CI makes no release, and its job for it fails, naming the image.

## Release notes

- **The sandbox runs in containers now, and keeps all it has in one Docker volume**: its services, the web UI with its Google sign-in, the orchestrator driver and each run's own processes.
  It needs **Docker Engine 28.0 or later**. In the updated clone, run in this order:

  ```bash
  sudo ./install-host.sh --user NAME
  ./install.sh
  ```

  - **Give `./install.sh` the flags you want each time**: it remembers none. `serve-oauth.py` is gone: `./install.sh --sign-in HOST` has its place (its `--host`; `--port`, `--domain` and what
    came after `--` are `--sign-in-port`, `--sign-in-domain` and `--sign-in-flag`).
- **Nothing of your home is read any more**: what you enter in the web UI is all there is. `--project` and `--group` of `./install.sh` are gone, and `SANDBOX_SETTINGS_DIR` with them; `run.sh --export FILE` and `--import FILE` carry the settings to another machine.
  - **Google**: a login of gcloud's and a credential that takes its token from this machine (a file, a certificate, a program) are taken no more. Register the sandbox in *General* › *Google*, or upload a key.
  - **The agents' own configuration** (`~/.claude` with its MCP servers, `~/.copilot`) no longer reaches a run. claude.ai's connectors still do, where a role names them.
  - **A variable of your systemd user session (`environment.d`) reaches the sandbox no more**: name it with `./install.sh --env NAME`.
  - **A project's data (`/data`) lies in the sandbox's Docker volume**, no longer in `~/.local/share/claude-sandbox/data`: from the host, root alone can put a file there or take one out. The copy of a run's `/workspace` is no longer in `~/.agent-workspaces`: the web UI's
    VS Code button shows it.
- **This machine's loopback is out of the containers' reach**: a route (`upstream-proxy`) or a `tokenUrl` at `localhost` or `127.0.0.1` stops the run. Have that service listen on an address of Docker's bridge too, and name it as `host.docker.internal`.
  Servers are checked against the certificates of the host's system store as `./install.sh` last found it, whatever `SSL_CERT_FILE` says.
- **Demos are reached through the web UI alone**: no port of a demo's container is published on this machine any more. Opened at `localhost`, the web UI links a demo at `http://<RUN_ID>-<port>.localhost:<the web UI's port>/`; behind the
  sign-in as before; with `--bind HOST` at one of the ports 17840 to 17871. Behind a proxy of your own, a demo is `<RUN_ID>-<port>.` before the web UI's name, which the proxy has to pass on.
- **An update is made in a terminal**, no longer by a button of the web UI, and needs no clone: the host's part comes as an archive, the images from a registry (see [Updates](#updates)). In a clone, `./install.sh` builds them itself.
- **Where the logs are**: the containers' in the journal, `sudo journalctl -t claude-sandbox-<name>`; those of a run's own containers with the session, `run.sh --log <id>`.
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
