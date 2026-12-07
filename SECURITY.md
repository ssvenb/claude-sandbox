# Security requirements of claude-sandbox

What the sandbox must do to keep the host and its credentials safe from the agent, in the same
[EARS](https://alistairmavin.com/ears/) form and with the same stable IDs as the functional
requirements in [REQUIREMENTS.md](REQUIREMENTS.md), from whose areas the ones below the security
model come. How the sandbox is built to meet them is in [ARCHITECTURE.md](ARCHITECTURE.md).

## Security model

- **SEC-01** The sandbox shall place its security boundary between the container and the host; there shall be no boundary inside the container.
- **SEC-02** The sandbox shall treat everything in the container as the agent's: `node` is in the `docker` group, so the agent can be root in the container whenever it wants, and whatever enters the container (a token, a setup key, a file) the agent has.
- **SEC-03** The sandbox shall treat whatever runs in the container as a guardrail that keeps a well-meaning agent on track, never as a defence against one that is not.
- **SEC-04** Where git-workspace's branch guard (`branchGuard`) is on, the sandbox shall install a `pre-push` hook that rejects pushes of other branches; it shall be on by default, and `--no-verify` skips it (a guardrail).
- **SEC-05** The sandbox shall make the managed settings, `/opt/plugins` and `/opt/agents` root-owned and read-only in the container (a guardrail).
- **SEC-06** The sandbox shall rely on the forge's branch protection and on what the token may do, not on the branch guard, to keep a branch safe.
- **SEC-07** The sandbox shall pin the agent version at image build time and disable the agent's self-update (`DISABLE_AUTOUPDATER=1`, `COPILOT_AUTO_UPDATE=false`).
- **SEC-08** The host shall treat everything that comes out of the container as hostile, so that nothing the container does may reach the host.
- **SEC-09** The host shall never let long-lived keys enter the container: the GitHub App private key, service-account credentials, the proxies' keys, Claude's and Copilot's logins and tokens, and the user's MCP servers' OAuth tokens.
- **SEC-10** The sandbox shall give the container only short-lived tokens, in `/run/credentials`, mounted read-only; the [credential proxy](ARCHITECTURE.md#the-credential-proxy) shall add the rest on the host.
- **SEC-11** The host shall never run what the container wrote.
- **SEC-12** The host shall list the changes a run made with git inside its container (`docker exec`), never in the run's mirror on the host, whose `.git/config` is the agent's.
- **SEC-13** Where `CLAUDE_HOME_MOUNT` is on, the sandbox shall mount a per-run copy of `~/.claude` without its credentials, and take nothing back from it.
- **SEC-14** The host shall check what it connects to each time.
- **SEC-15** The sandbox shall mount the credential proxy's sockets read-only, so that no sandbox can put itself between another sandbox and the proxy.
- **SEC-16** The sandbox shall keep the socket of a demo-only route in a directory no sandbox mounts.
- **SEC-17** The user who runs the sandboxes shall not be in the `docker` group (which is root on the host); see [the Docker broker](ARCHITECTURE.md#the-docker-broker).
- **SEC-18** Where `data-mounts` is switched on, the sandbox shall hand the container the project's own directory under `~/.local/share/claude-sandbox/data` and nothing else, read-only if the user says so.
- **SEC-19** While `data-mounts` is not switched on, the sandbox shall mount no data directory.
- **SEC-20** The sandbox shall document that `data-mounts` gives the agent exactly that part of the host by design, and that it should be switched on only for what the user would let the agent run on their machine.

## Installation and running › install-host.sh

- **INST-13** The sandbox shall not require user NAME to be in the `docker` group.
- **INST-14** Where `--remove-from-docker-group` is given, install-host.sh shall remove user NAME from the `docker` group.
- **INST-17** install-host.sh shall need nothing from the checkout's environment (only the system's `python3 -I`), so that root can run it from a copy it owns, a release or a pinned ref rather than from a checkout NAME can write.

## Authentications › The authentication file

- **AUTH-05** If the authentication file is not readable by the user alone (`chmod 600`), then the sandbox shall not use it.

## Authentications › Authentication types

- **AUTH-13** The web UI shall show secret fields masked and never send them back to the page.

## Settings › Sandbox and agent settings

- **SET-07** While `.agents["claude"].homeMount` is `true` (default), the claude agent shall mount a per-run copy of `~/.claude` without its credentials, and the user's login shall run Claude Code through the credential proxy; where it is `false`, it shall leave it out.
- **SET-11** While `.agents["copilot"].homeMount` is `true` (default), the copilot agent shall mount a per-run copy of `~/.copilot` without its login, and the login shall run Copilot through the credential proxy; where it is `false`, it shall leave it out.

## Web UI › Network exposure

- **WEB-12** The web UI server shall have no login of its own and shall listen on loopback only by default.
- **WEB-13** If `--bind` is given an address off loopback without `--insecure-no-login`, then the web UI server shall refuse to start.
- **WEB-14** Where `--insecure-no-login` is given, the web UI server shall accept a `--bind` address off loopback, letting anyone who can reach it start sandboxes as the user (intended for a network only the user reaches, such as a VPN).

## Web UI › Demo servers behind sign-in

- **WEB-22** When a request arrives for a demo's subdomain, the web UI server shall relay it to that demo after removing the sign-in's cookies, so the demo cannot sign in as the user with them.

## Web UI › VS Code

- **WEB-114** VS Code shall open the checkout in restricted mode without asking to trust it, with the user settings that say so written on the host and mounted read-only, so nothing in VS Code can switch workspace trust off.

## Web UI › Development server

- **WEB-119** The development server shall listen on loopback only and have no login (reach it from elsewhere through an SSH tunnel).

## Agents › copilot

- **AGT-41** The copilot agent shall copy `config.json` into the per-run home without the tokens a plain-text login keeps there (`copilotTokens`, `copilot_tokens`, and MCP servers' `authTokens`).
- **AGT-49** The copilot agent shall ensure a `gho_` login, though good for every repo of the user's, reaches only Copilot's part of GitHub's API.

## Plugins › token-auth

- **TOK-18** The token-auth plugin shall deliver one file per token in a host directory only the user can reach, mounted read-only at `/run/credentials` in the container.

## Plugins › upstream-proxy

- **UPX-07** The host proxy shall keep the credential, reading it from the authentications file on every request; the agent's SDK gets only a placeholder and the loopback address.

## Plugins › permissions

- **PERM-10** The permissions plugin's grants shall be treated as conveniences, not a security boundary, since most of them can make the agent root.

## Plugins › dev-server

- **DEV-67** The dev-server plugin shall never give the demo container Claude's login route, the App key or the host's Docker socket.
- **DEV-68** The sandbox and demo containers shall reach the host's services at `host.docker.internal` when those services listen on an address other than loopback; the host's `localhost` shall not be reachable from them.

## Plugins › orchestrator

- **ORC-56** The orchestrator's tools shall reach the host only over a socket mounted read-only at `/run/delegation`, which is the run's capability and which nothing else has.

## Plugins › gcp-vm

- **VM-59** The broker shall act as the `gcp-service-account` authentication named by `auth` (minted as your application default credentials, as token-auth's are); the agent shall hold no Google identity that could create a VM, and the broker's quota check shall not be skippable.
- **VM-73** The broker shall make two SSH keys per run: its own, which never leaves the host, and the agent's, which is fetched into the sandbox at `~/.ssh/gcp-vm`.
- **VM-74** The broker shall put both keys into the VM's `startup-script` metadata, which creates at every boot the users `agent` (with sudo) and `broker`, each with its key as its `~/.ssh/authorized_keys`, so that access works with OS Login on or off (not the `ssh-keys` metadata, nor `enable-oslogin=FALSE`, which `constraints/compute.requireOsLogin` refuses).
- **VM-75** The broker shall block project-wide SSH keys on the VM.

## Plugins › virtualization

- **VIRT-04** Where `docker` is on, no limit set inside the container (sudo, the branch guard, a role's briefing's rules) shall be relied upon, since the docker group is root in the container; only the run's tokens and grants limit the agent.
