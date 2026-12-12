# claude-sandbox

A Docker sandbox for running CLI coding agents autonomously.

The core is repo- and agent-agnostic: it builds an image, starts a container, and launches the
selected agent with every permission prompt disabled. Which agent that is, and with which of its
profiles (its token, version), is each project group's (see [agents/](agents)), and on which model and at which reasoning effort, each role's per group (a chat's composer may switch them for its session); everything opinionated — GitHub authentication, cloning a repo, pinning
the agent to a branch, mounting your `~/.claude` — lives in **plugins** that can be switched off
individually. With the defaults, the GitHub App private key never leaves your machine — tokens are
minted and refreshed on the host, and the container only sees the current short-lived installation
token — and each run works on its own
`<prefix>/<yyyymmdd>-<RUN_ID>` branch, the only one its git pushes — a guardrail: everything inside the container is the agent's, and only what crosses to the host is a boundary (see [Security model](SECURITY.md#security-model)).

## Quick start

```bash
sudo ./install-host.sh --user "$USER"   # once, as root: Docker, Sysbox, git, jq, curl, python3, the
                          # build cache, the Docker broker; install.sh needs it run first, and never
                          # runs it (nor sudo) itself: it stops, naming it, where the host lacks it
./install.sh              # once: checks the host, creates the uv environment, installs every driver
                          # under drivers/ as its driver.json declares: builds the web UI, links
                          # `claude-sandbox` and `claude-sandbox-web` into ~/.local/bin, registers
                          # the web UI's and the orchestrator's systemd user services
                          # (./install.sh --help: --skip DRIVER, --bind HOST, ...)
# every project is part of a project group, defined in this machine's settings, beside each agent's
# profiles (what it runs with: its token, version)
echo '{"groups": ["work"], "agents": {"claude": {"profiles": [{"name": "team", "auth": "team-token"}]}}}' \
  > ~/.config/claude-sandbox/settings.json
# a group may have settings of its own, which every project of it shares: which agent runs, with
# which profile (none, on the defaults, unless it names one), who works on the repo (its branch prefix,
# commit author, branch guard), whether the github plugin runs (gh and git in the container, the
# dashboard's pull requests and issues) and the tokens of what runs without a role (the dashboard's)
mkdir -p ~/.config/claude-sandbox/groups
echo '{"agent": "claude", "agentProfile": "team", "plugins": {"git-workspace": {"branchPrefix": "work"},
  "github": {"enabled": true}, "token-auth": {"pollTokens": [{"kind": "github-app", "auth": "coder"}]}}}' \
  > ~/.config/claude-sandbox/groups/work.json
# a role is a briefing and, per project group, the agent's model and reasoning effort there and its
# authentication methods (see "Authentications")
echo '{"coder": {"briefing": "Open a pull request.", "groupSettings": {"work": {"model": "opus", "effort": "high", "plugins": {
  "token-auth": {"tokens": [{"kind": "github-app", "auth": "coder"}]}}}}}}' \
  > ~/.config/claude-sandbox/roles.json
# a project is a file: ~/.config/claude-sandbox/projects/<name>.json, its group, its repo (git-workspace's
# "repo": a git URL) and its settings (the web UI's gear edits the file). It is the
# only place a project and its plugins are configured.
echo '{"group": "work", "plugins": {"git-workspace": {"repo": "https://github.com/me/my-repo"}}}' \
  > ~/.config/claude-sandbox/projects/my-repo.json
claude-sandbox --project my-repo                   # build + fresh run (generates a RUN_ID); the same as <checkout>/run.sh
claude-sandbox --project my-repo --resume a1b2c3   # re-attach to an existing run: its branch and its conversation
claude-sandbox --project my-repo --branch fix/x    # a fresh run on an existing branch (a pull request's), not one of its own
claude-sandbox --group work --role lead            # a project group's run, no repo: an orchestrator (see "Orchestrator")
claude-sandbox --list                              # what runs on this machine, started here or in the web UI
claude-sandbox --attach a1b2c3                     # this terminal on one of them again (by its run's or its session's id)
claude-sandbox --stop a1b2c3                       # stop one, and forget it
```

The host needs Docker (with [Sysbox](https://github.com/nestybox/sysbox) for the `permissions`
plugin's `docker` option), `git`, `jq`, `curl`, [uv](https://docs.astral.sh/uv/) and Node 20.19+.
`sudo ./install-host.sh --user NAME` sets up the machine, first, then `./install.sh` (as NAME) the rest:
every driver under `drivers/` (`--skip DRIVER` leaves one out, `--skip web` the web UI's; `--bind HOST`
has the web UI's service listen on HOST without a login, for as long as the last run was given it). Where NAME has no
systemd user session (the web UI a system service, say), add `--checkout DIR` (NAME's checkout):
it registers as system units run as NAME the units the drivers declare may run as one (the
orchestrator service), which `install.sh` cannot.

`install.sh` also writes `~/.config/claude-sandbox/environment` (yours alone) from the shell you run it
in: its `PATH`, and `SANDBOX_PROJECTS_DIR`, `SANDBOX_AUTH_FILE` and `SANDBOX_DELEGATION_DIR` where
set. The web UI's server, the orchestrator service and the session daemon take those from it
whoever starts them, and refuse to start without it: run `./install.sh` again after changing them.
`run.sh` in a terminal reads no such file: its runs take that terminal's environment.

How it works, how to configure it, its plugins, agents, web UI and security model:
[ARCHITECTURE.md](ARCHITECTURE.md).
