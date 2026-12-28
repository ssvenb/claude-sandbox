# claude-sandbox

A Docker sandbox for running CLI coding agents autonomously.

The core is repo- and agent-agnostic: it builds an image, starts a container, and launches the
selected agent with every permission prompt disabled. Which agent that is, and with which of its
profiles (its token, version), is each project group's (see [agents/](agents)), and on which model and at which reasoning effort, each role's per group (a chat's composer may switch them for its session); everything opinionated — GitHub authentication, cloning a repo, pinning
the agent to a branch, mounting your `~/.claude` — lives in **plugins** that can be switched off
individually. With the defaults, the GitHub App private key never leaves your machine — tokens are
minted and refreshed on the host, and the container only sees the current short-lived installation
token — and each run works on its own
`<prefix>/<yyyymmdd>-<RUN_ID>` branch, the only one its git pushes — a guardrail: everything inside the container is the agent's, and only what crosses to the host is a boundary (see [Security model](spec/SECURITY.md#security-model)).

## Quick start

```bash
./install.sh              # once: checks the host, creates the uv environment, links `claude-sandbox`
                          # into ~/.local/bin, builds the image of the sandbox's services and the web
                          # server's, with the web pages in it, and brings all of it up in containers:
                          # then the web UI is at http://127.0.0.1:8787
                          # (./install.sh --help: --skip DRIVER, --bind HOST, --sign-in HOST, ...)
# every project is part of a project group, defined in this machine's settings, beside each agent's
# profiles (what it runs with: its token, version)
echo '{"groups": ["work"], "agents": {"claude": {"profiles": [{"name": "team", "auth": "team-token"}]}}}' \
  > ~/.config/claude-sandbox/settings.json
# a group may have settings of its own, which every project of it shares: which agent runs, with
# which profile (none, on the defaults, unless it names one), who works on the repo (its branch prefix,
# commit author, branch guard), whether the github plugin runs (gh and git in the container, the
# dashboard's pull requests and issues) and the tokens of what runs without a role (the dashboard's)
mkdir -p ~/.config/claude-sandbox/groups
echo '{"agent": "claude", "agentProfile": "team", "branchPrefix": "work", "plugins": {
  "github": {"enabled": true}, "token-auth": {"hostTokens": [{"kind": "github-app", "auth": "coder"}]}}}' \
  > ~/.config/claude-sandbox/groups/work.json
# a role is a briefing and, per project group, the agent's model and reasoning effort there, its
# authentication methods (see "Authentications") and whether it orchestrates the group ("orchestrates":
# true, with the orchestrator plugin switched on for its tools)
echo '{"coder": {"briefing": "Open a pull request.", "groupSettings": {"work": {"model": "claude-opus-5-5", "effort": "high", "plugins": {
  "token-auth": {"tokens": [{"kind": "github-app", "auth": "coder"}]}}}}}}' \
  > ~/.config/claude-sandbox/roles.json
# a project is a file: ~/.config/claude-sandbox/projects/<name>.json, its group, its repo ("repo": a
# git URL, which git-workspace, switched on, clones) and its settings (the web UI's gear edits the file).
# It is the only place a project and its plugins are configured.
echo '{"group": "work", "repo": "https://github.com/me/my-repo", "plugins": {"git-workspace": {"enabled": true}}}' \
  > ~/.config/claude-sandbox/projects/my-repo.json
claude-sandbox --project my-repo                   # build + fresh run (generates a RUN_ID); the same as <checkout>/run.sh
claude-sandbox --project my-repo --resume a1b2c3   # re-attach to an existing run: its branch and its conversation
claude-sandbox --project my-repo --branch fix/x    # a fresh run on an existing branch (a pull request's), not one of its own
claude-sandbox --group work --role lead            # a project group's run, no repo: an orchestrator (see "Orchestrator")
claude-sandbox --list                              # what runs on this machine, started here or in the web UI
claude-sandbox --attach a1b2c3                     # this terminal on one of them again (by its run's or its session's id)
claude-sandbox --stop a1b2c3                       # stop one, and forget it
```

The host needs Docker Engine 28.0 or later with its compose plugin (and [Sysbox](https://github.com/nestybox/sysbox) for the `permissions`
plugin's `docker` option), systemd, `git`, `jq`, `curl` and [uv](https://docs.astral.sh/uv/).
`sudo ./install-host.sh --user NAME` sets up the machine for NAME, an ordinary user, `./install.sh` (as NAME) the rest:
every driver under `drivers/` (`--skip DRIVER` leaves one out, `--skip web` the web UI's). `install.sh` never runs `install-host.sh`: it names what is missing,
with the command. The containers' networks get their addresses from `10.213.0.0/16`; where a route of the
host lies in it, `install-host.sh` says so and stops: give it another range with `--network-range CIDR`. 
The sandbox's services run in containers of their own, of one image that `install.sh` builds from this checkout: a change of
the checkout takes effect for them with the next `./install.sh`. What they are is root's to say, in `/etc/claude-sandbox/compose.yml`,
which `install-host.sh` writes; where an update changes that, `install.sh` says so and stops until `install-host.sh` was run again. They
come up at boot without a login (`systemctl status claude-sandbox-stack.service`), and each one's lines are in the
journal: `sudo journalctl -t claude-sandbox-<name>`, `<name>` one of `sandbox` (it holds the sessions), `agent`, `credentials`, `plugin-data`, `credproxy`,
`delegation` and `poll`; so do the web UI's, `web-server` (it hands out the pages and passes everything else on), `web` and, with `--sign-in`, `sign-in`; `orchestrator`, which does what an
orchestrator's tools ask; `user-executor`, the one container that sees some of your home (below), and `sweep`, which once an hour deletes for good the runs that
nothing keeps any more (`claude-sandbox --sweep-runs` has it do so at once). A run's own processes, the `claude-sandbox` command itself and what executes its plugins' and its agent's code, run in two containers
of that image too, `claude-sandbox-run-<session>` and `claude-sandbox-executor-<session>`: their lines are under `sudo journalctl -t claude-sandbox-run`. The
journal takes a limited number of lines of all containers together (`RateLimitBurst` in `RateLimitIntervalSec` of `/etc/systemd/journald.conf`, by default
10000 in 30 s, more on a disk with much free space) and drops what is beyond: a run that prints more at once loses lines there, never in its session.

**Where the web UI is, and who can reach it.** `./install.sh` publishes it in one of three ways, and each run goes by its own flags alone: a flag of the last run that it was not given again holds no longer, and it says so.
The web UI's settings show, under General, the commands that update the sandbox, with the flags it was last installed with.

- Without a flag the web UI is at `http://127.0.0.1:8787` (`--port N` for another port): every local user of this machine can open it, without a login, and nobody else.
- With `--bind HOST`, a name or an address of this machine's such as a VPN's, it is there and not on loopback, without a login: whoever reaches HOST can start sandboxes as you, the agents' and the demos' containers on this machine among them.
  It takes the ports 17840 to 17871 of that address too, one for each demo while it is live. Where the address comes up only after a boot, the web UI follows it within a minute.
- With `--sign-in HOST` it is behind a Google sign-in, for the accounts of one email domain: whoever reaches this machine gets as far as the sign-in, at its port (4180) of every address, and no further: nothing else of the web UI is published, not to this machine's own processes either.
- The sandbox service's port, `127.0.0.1:17810`, which `claude-sandbox` itself uses, every local user can connect to; without the key it answers nothing. `claude-sandbox` asks root's part for that key each time it runs, which gives it to your processes alone. No other service has a port on this machine.
- Docker publishes a port past the rules of this machine's own firewall (`ufw`, say): only the address a port is published at keeps anybody out. No firewall rule of the sandbox's keeps a local user out, and none of its keys or tokens rests on one.

**Behind a Google sign-in.** It needs an OAuth client of the type *Web application* (Google Cloud Console, Google Auth Platform → Clients) with the redirect URI `https://HOST/oauth2/callback`; with a consent screen of the type *Internal* Google
itself keeps out every account outside your Workspace. Each session's demo is at `https://<RUN_ID>-<port>.HOST/`, behind the same sign-in, so `*.HOST` has to lead here too, by DNS and in the certificate.

```bash
export OAUTH2_PROXY_CLIENT_ID=... OAUTH2_PROXY_CLIENT_SECRET=... OAUTH2_PROXY_COOKIE_SECRET=$(openssl rand -hex 16)
./install.sh --sign-in box.example.com --sign-in-domain example.com --tls-cert box.crt --tls-key box.key   # [--sign-in-port 4180] [--sign-in-flag=--cookie-expire=12h]
```

The sign-in's cookie is for HTTPS alone: without `--tls-cert` and `--tls-key` a TLS proxy of yours has to stand in front. A renewed certificate takes effect with the next `./install.sh`. The client's values and the key are handed to root's
program and lie where root alone reads them. If Google is reached through a proxy, name it with `--env HTTPS_PROXY`: the sign-in's container has the proxy variables in its definition, so whoever may look at that,
which takes root or the `docker` group, reads there a password that the proxy's address holds.

**What the sandbox sees of your home.** One container, the user's executor, and it sees only what `./install.sh` mounted: the settings directory and Claude's config directory
(`~/.claude`, or the one your settings name), to read and write, for your login is refreshed there; and to read alone, where they are there, Copilot's, `~/.claude.json`, the ca-certs plugin's directory, gcloud's,
and the directories of the files that a federated Google credential names. `./install.sh` works these out from your settings, and prints each. So:

- After changing a setting that names a path (`homeDir`, the certificates' `dir`), run `./install.sh` again: until then a run that needs it is refused, and says so.
- What no setting names it mounts, to read alone, with `--mount DIR` (repeatable): the directory of a project's file that `PROJECT_CONFIG_FILE` names, or what a link in one of the others leads to.
- `~/.claude.json`, with your MCP servers, lies directly in the home, which is never mounted. It is mounted by itself, as it was when the container was last started:
  an MCP server you add on this machine is known with the next `./install.sh` or restart of the machine.

**The sandbox's environment.** `./install.sh --env NAME` (repeatable) hands the sandbox the variable NAME as your shell has it: a proxy (`HTTPS_PROXY`), `GOOGLE_APPLICATION_CREDENTIALS`, what a route or
a proxy's setting names as `${VAR}`. With it goes `SANDBOX_SETTINGS_DIR` (the directory of the sandbox's settings, projects and authentications; default `~/.config/claude-sandbox`) where set. The web UI's
runs are started with that environment; a run you start in a terminal takes that terminal's. One that names another `SANDBOX_SETTINGS_DIR` is refused, with a message that names both. A proxy that listens on this machine's
loopback is refused: no container reaches it. Neither `--env` nor `--mount` is remembered: give them with each `./install.sh`. The variables are in no
container's definition, for `--env` may name one that holds a secret; but for a proxy's in the sign-in's (above).

**Signing in to an agent.** The web UI's **Sign in to Claude** runs Claude Code in a container made from the agent's own image, with nothing of yours in it, and writes the login into `~/.claude`. Where there is no
image yet the sign-in builds it first, for a few minutes, and shows what the build prints. Behind a proxy that opens TLS, that build does not have the ca-certs plugin's certificates: sign in with your own
Claude Code on this machine then, or start a first session with a `claude-token`.

What the sandbox keeps (the sessions with their conversations, the runs' records, the copies of `/workspace`, the projects' data at `/data`) is in one Docker volume,
`claude-sandbox-<NAME's uid>`, which outlives every update and restart; nothing of the sandbox's removes it, and a backup of the home does not have it. On the host root alone gets at it:
nobody else can put a file into a project's `/data` (the `data-mounts` plugin) or take one out. As root, `docker volume inspect -f '{{.Mountpoint}}' claude-sandbox-<uid>` says where it lies.

Every local user of this machine can open connections to what an agent's container and a demo's container
listen on, at the container's own address: no firewall rule of the sandbox's keeps them out. What an agent or a demo serves there
answers them, without a sign-in. A VS Code container has no address that they reach: the web UI alone does. So let a project's server show nothing there that another user
of the machine must not see. No token, key or secret of the sandbox rests on their being kept out.

How it works, how to configure it, its plugins, agents, web UI and security model:
[ARCHITECTURE.md](spec/ARCHITECTURE.md).

## The auto-merge's settings on GitHub

CI merges a pull request into `main` by itself once it is approved, its CI is green and it changes only
files under `plugins/` ([CI-24 to CI-27](spec/REQUIREMENTS.md#tests-in-ci),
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

## Release notes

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
