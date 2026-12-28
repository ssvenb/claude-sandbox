# Security requirements of claude-sandbox

What the sandbox must do to keep the host and its credentials safe from the agent, in the same
[EARS](https://alistairmavin.com/ears/) form and with the same stable IDs as the functional
requirements in [REQUIREMENTS.md](REQUIREMENTS.md), from whose areas the ones below the security
model come. How the sandbox is built to meet them is in [ARCHITECTURE.md](ARCHITECTURE.md).

## Security model

- **SEC-01** The sandbox shall place its security boundary between the container and the host; there shall be no boundary inside the container.
- **SEC-02** The sandbox shall treat everything in the container as the agent's: `node` is in the `docker` group, so the agent can be root in the container whenever it wants, and whatever enters the container (a token, a setup key, a file) the agent has.
- **SEC-03** The sandbox shall treat whatever runs in the container as a guardrail that keeps a well-meaning agent on track, never as a defence against one that is not.
- **SEC-21** The sandbox shall let `git push --no-verify` skip the branch guard: it is a guardrail, not a boundary.
- **SEC-25** The sandbox shall treat a role's allowed files (a github-app token's `allowedPaths`) as a guardrail, not a boundary: only the branch guard checks them, which `git push --no-verify` skips (SEC-21), and nothing outside the sandbox enforces them.
- **SEC-31** The sandbox shall treat a role's denied files (a github-app token's `deniedPaths`) as a guardrail, not a boundary, as SEC-25 does its allowed files.
- **SEC-05** The sandbox shall make the managed settings, `/opt/plugins` and `/opt/agents` root-owned and read-only in the container (a guardrail).
- **SEC-06** The sandbox shall rely on the forge's branch protection and on what the token may do, not on the branch guard, to keep a branch safe.
- **SEC-07** The sandbox shall pin the agent version at image build time.
- **SEC-22** The sandbox shall disable the agent's self-update (`DISABLE_AUTOUPDATER=1`, `COPILOT_AUTO_UPDATE=false`).
- **SEC-08** The host shall treat everything that comes out of the container (the files it writes, its output, its requests to the services) as hostile input: the host stores, shows or checks it, and acts on a request only through the service that receives and checks it, never running it or following it as configuration (SEC-11).
- **SEC-09** The host shall never let long-lived keys enter the container: the GitHub App private key, service-account credentials, the proxies' keys, Claude's and Copilot's logins and tokens, the NetBird personal access tokens and setup keys the user made, and the AnyConnect usernames and passwords.
- **SEC-10** The sandbox shall hand the container a credential only as a short-lived one (one that stops working on its own within 24 hours, or after its single use), each in a file of its own in `/run/credentials`, mounted read-only, an AnyConnect service's session cookie, the one deliberate exception to short-lived, aside.
- **SEC-23** The sandbox shall keep every credential other than SEC-10's short-lived ones and an AnyConnect service's session cookie in a process outside every container that runs the agent's code (a service, a run's executor, a plugin's process), which adds it to the container's requests (the [credential proxy](../src/services/credproxy/spec/ARCHITECTURE.md#the-credential-proxy)) or uses it for the container (a plugin's host side minting a NetBird setup key or logging in to an AnyConnect server; a plugin's process acting in a cloud as the user's account).
- **SEC-11** The host shall never run what the container wrote.
- **SEC-12** The host shall list the changes a run made with git inside its container (`docker exec`), never in the run's mirror on the host, whose `.git/config` is the agent's.
- **SEC-26** The host shall produce a changed file's diff with git inside the run's container (`docker exec`), never in the run's mirror on the host.
- **SEC-27** If the page asks for the diff of a path that is not among the run's changed files, then the sandbox shall refuse the request without running git on that path.
- **SEC-15** The credential proxy shall serve a container the routes of its own run alone, by the key its connection was made with (SVC-25, CPX-07), and no container shall be able to answer another in the credential proxy's place (SEC-97), so that no sandbox can put itself between another sandbox and the proxy.
- **SEC-16** The sandbox shall let the agent's container open no tunnel to a demo-only route (one for the containers beside it alone): it shall hand it neither the token of `sibling@<run>` nor a mount or network from which that token can be read.
- **SEC-17** The user who runs the sandboxes shall not be in the `docker` group (which is root on the host); see [the Docker broker](../src/broker/spec/ARCHITECTURE.md#the-docker-broker).
- **SEC-28** The sandbox shall run plugin and agent code on the host (a `plugin.py`, an `agent.py`) only from the plugins and agents of the checkout it runs from, or of the image `claude-sandbox-runs` built from it (STK-38), honouring no environment variable that names another place, as the user: a plugin is trusted as the sandbox itself is, and never anything the container wrote or names (SEC-11).
- **SEC-29** The sandbox shall run a run's `plugin.py` and `agent.py` host hooks in that run's job (SBX-01), one process per run that the run's executor (JOB-02) starts, all the run's plugins and its agent together, so that they share one process with no boundary between them, and no plugin or agent hook of one run shares a process with another run's, with a service daemon or with a driver.
- **SEC-30** The polling service shall neither import nor start plugin code itself: it shall have the stack's executor (JOB-01) run each project's catalog and each action in a job of its own, and each source's calls in that source's job worker (POLL-10), a process apart from the service and from every other worker, and have a worker or job killed at its call's timeout, so that a plugin's call can neither hold the service nor read another plugin's or project's view or tokens from its memory.

## Installation and running › The host services' environment

- **INST-93** The environment file shall be readable by the user's uid alone and writable by nobody (mode 0400) in each container that has it, and lie on the host where root alone can reach it (STK-29).
- **INST-94** If the environment file is a symbolic link, is not owned by the user, or is writable by its group or others, then each driver that has a container, the sweep and the stack's executor (JOB-04) shall each refuse to start, naming the file: whoever can write it chooses what every one of them goes by.
- **INST-95** Each program that takes the environment file shall read it itself, in its container; the compose file shall not name it (`env_file`), and nothing of it but whether debug lines are asked for (SVC-07), and the proxy variables in that of the sign-in's container alone, shall be in a container's definition, its labels or its environment as Docker shows it, since `--env` may name a variable that holds a secret; the README shall say that whoever may look at that container's definition, which takes root or the `docker` group, reads there a password that a proxy's address holds.
- **INST-140** If the value of a variable that `--env` names, which install.sh would put into the environment file (INST-88), contains a line break, then install.sh shall stop with an error message naming that variable and exit status 1, leaving the environment file unchanged: a second line would set another variable for every container that takes the file.

## Installation and running › install-host.sh

- **INST-13** The sandbox shall not require user NAME to be in the `docker` group.
- **INST-14** Where `--remove-from-docker-group` is given, install-host.sh shall, in a run as root that none of INST-10, INST-59, INST-145 and INST-146 has stopped, remove user NAME from the `docker` group.
- **INST-17** install-host.sh shall need nothing from the checkout's environment (only the system's `python3 -I`), so that root can run it from a copy it owns, a release or a pinned ref rather than from a checkout NAME can write.
- **INST-81** install-host.sh shall run no driver's code as root: drivers have no hook of their own in it.

## Installation and running › The migration script

- **SEC-134** The migration script shall do as NAME all that it does in NAME's home and NAME's systemd session, but for reading what it copies (MIG-11), which takes root, and shall open that without following a symbolic link, neither on the way to it nor in it, so that nothing that a process of NAME's puts there meanwhile has it read or write another file of the host; if a directory that it is to copy, one on the way to it or a single project's data directory is itself a symbolic link, then it shall stop with an error message naming that link, and exit status 1, before it ends a session or stops a unit.
- **SEC-135** The migration script shall copy into the stack's volume none of the version before's own keys and tokens (`service.key`, `driver.token`, `executor.token`), no credential of a run (`/run/credentials`), no agent's login and not the environment file; the authentications with their files (MIG-17) it shall copy to the credentials service's place alone, readable by the user alone (SEC-93), and it shall print nothing of any of these but an authentication's name.

## Authentications › The authentication file

An export (CFG-31) is the one way in which the authentications' secrets leave the sandbox as they are.

- **SEC-136** What an export holds (CFG-31) shall leave the sandbox by the Docker broker's `stack.export` alone, on the stack's own socket, which NAME alone can open and which no container has (SEC-123): no service shall have an op that gives it, whoever asks, nothing but `run.sh` on the host shall have a command, a page, a tool or an option for it, and no container, an agent's, a run's, a plugin's process's, a driver's and the stack's executor's among them, shall be able to call it.
- **SEC-137** `run.sh --export FILE` shall make FILE itself, a new file that NAME alone can read and write (mode 0600), in a directory that is NAME's own and that neither its group nor others can write to; if FILE is there already, the directory is another, or FILE is `-` or a device, then run.sh shall refuse, saying why, with exit status 1, before it asks the broker for anything; it shall write nothing of what the export holds anywhere else, its standard output, its standard error and its diagnostics among them, and leave no part of FILE behind where it fails.
- **SEC-138** `run.sh --export`, each time before it writes FILE, and `run.sh --help`, where it names the option, shall say that the file holds the authentications' secrets, that it is to be kept like a key, and that it is not to be given to an LLM nor to lie where one reads.
- **SEC-142** The sandbox shall document, in the web UI's menu General beside the registration and in the README, who can act as the service accounts: whoever has read the credentials service's part of the stack's volume has the signing key and can from any place act as each service account that has let in a subject of the pool, until the key set at Google is replaced (AUTH-45), which neither stopping nor removing the sandbox does; whoever has a run's signed tokens, the host code of the run's plugins and agent among them, as those of the entries the run mints with, until each token's end, and plugin code that runs without a run as those of every entry (SVC-33); and that who forbids keys of service accounts in an organisation is to be asked before the sandbox is registered, since its key is one of the same kind.

## Services › Service daemons

- **SEC-96** No service shall be reachable from another machine: the stack shall publish no service's port but the sandbox service's, and that on `127.0.0.1` alone (STK-10), and the networks its container is on besides (NET-01, NET-02, NET-03) shall lead nowhere outside (RTM-08).

## Services › Callers

- **SEC-99** When root's program makes or keeps the service key (SVC-29), it shall make the driver's token (the token of the identity `driver`) and the stack's executor's (that of `executor`) from it, unless it has that token already.
- **SEC-101** Only root's program and the service daemons shall read the service key (SVC-29): a driver's container and the stack's executor each read their own token (SEC-124), run.sh is given the driver's (SEC-125), and every other caller is handed its token (SVC-32); if other host code names the service key's file or makes a token, then `tests/unit/test_architecture.py` shall fail, naming the file and the line; comments, docstrings and test code are not checked.
- **SEC-124** Root's program shall hand the service key to the containers of the services alone, the driver's token to those of the drivers that reach the services (STK-30) and of the sweep alone, the stack's executor's token to that container alone, the environment file (INST-88) to all of these alone, the secrets that a driver's manifest has handed to a container of its (`handed`: the sign-in's, with the TLS key) to that container alone, which gets none of the others, and to any other container from an image of a driver's own, the web server's, none of all these, each as a file that is mounted read-only and readable by the user's uid alone, never in a container's environment, definition or labels and never in a line of its diagnostics, and shall keep them on the host where root alone can enter.
- **SEC-125** When a process asks the Docker broker for the driver's token (`stack.token`), the broker shall give it only to a process of NAME's uid, as the kernel names the user of that process; run.sh shall ask for it so each time it runs, prove with it to the sandbox service who it is (SEC-97), keep it in its memory alone and show it nowhere, and, where the broker does not give it, stop with an error message naming `./install.sh`, and exit status 1.
- **SEC-103** No service daemon shall take a caller's identity, or allow a caller anything, by the address or the port a request comes from: the key a connection was made with (SEC-97) alone names the caller, whatever network it comes over.
- **SEC-104** If a process that does not hold the caller's key stands between a client and a service (one that took the service's port while the service restarted and passes everything on to the real one, or a container that draws a network's traffic to itself), then it shall learn no token, no key, and nothing of a request or an answer but its length and time, and whatever it changes, adds, leaves out or sends a second time shall end the connection without being taken as a request or an answer.

## Services › Jobs

- **SEC-81** No service daemon, no driver and no process of a run other than its executor's jobs shall import plugin or agent code, call it in its own process or start it: each such call shall run as a job of a job executor (SVC-41, JOB-01), so that a plugin's call can neither hold a service or a driver, nor read another run's or project's state or tokens from its memory, nor act with the driver's token from a driver's environment.
- **SEC-126** No service shall answer a driver with a secret's value, but with `(saved, not shown)` in its place, nor with a signed token (AUTH-39), nor with anything of what an authentication's file or an agent's login holds but whether it is there, its kind, its size and when it was put there, so that no container of a driver ever holds one that the user did not type into the web UI just then.

## Services › The services' containers

- **SEC-110** The containers of the stack, a run's container, a run's executor's container and a plugin's process's container shall run as the user, not as root, with no capability, no way to gain one, and a root filesystem they cannot write to but for `/tmp`.
- **SEC-111** The sandbox shall mount the Docker broker's socket into the sandbox service's container and into no other, the one unix socket that crosses into a container of the sandbox's; no plugin or agent code runs in that container (SEC-81), and what whoever takes it over can have the broker do ends at SEC-105, SEC-106, SEC-108, SEC-118 and SEC-119 ([what it can reach](../src/broker/spec/ARCHITECTURE.md#what-the-sandbox-service-can-reach)).
- **SEC-128** Each container of the stack shall have of the stack's volume (STK-21) only the directories that [ARCHITECTURE.md](ARCHITECTURE.md#the-stacks-volume) lists for it mounted, those of STK-30 none, and no container of a run the volume or more of it than the volumes and secrets a service names for it (SVC-40).

## Services › The runs' networks

- **SEC-113** The sandbox shall document that every local user of the machine can open connections to what an agent's container and a demo's container listen on, at the container's own address, as no firewall rule of the sandbox's keeps them out: what an agent or a demo serves there answers them, and no token, key or secret of the sandbox shall rest on their being kept out; a container that serves the web UI alone and has no way out (SBX-13), an editor's, has no address that they reach (RTM-08).

## Logging

What the sandbox's diagnostics (REQUIREMENTS.md, [Logging](REQUIREMENTS.md#logging)) hold is read
later, by whoever reads the user's journal or a run's log files, and kept with no end date (they are
not rotated): no line of them, at any level, debug included, shall hold a secret or the user's
content.

- **SEC-86** The sandbox shall write no secret's value (a token, a cookie, a setup key, a password, a private key, the value of an `Authorization`, `Proxy-Authorization` or `Cookie` header, a credential file's contents) to its diagnostics (the journal, a terminal's diagnostic lines, `broker.log`, `demo.log`) at any level, debug included, and shall name a credential there by its name and its path alone.
- **SEC-87** When the sandbox writes a URL to its diagnostics, it shall leave out its query string, its fragment and any user name or password in it (`https://host/path`), at any level, debug included.
- **SEC-88** The sandbox shall write to its diagnostics no body of a request or of a response that passes through the credential proxy (its forwarder in the container included) or the upstream proxy, at any level, debug included.
- **SEC-89** The sandbox shall write to its diagnostics no user content (a chat message, a prompt, the agent's answer, an image, a workspace file's contents), at any level, debug included.
- **SEC-90** When the sandbox writes an external command's line or the last lines of its standard error to its diagnostics (LOG-24), it shall replace in them each secret value it handed the command (in an argument, an environment variable or a file) with `***`, and write none of the command's environment.

## Tests in CI

What a pull request that CI merges by itself (CI-24) brings in is plugin code, which runs with a run's authentications (SEC-28),
and the web pages' code with the npm packages it names, which runs in the user's browser with all that the web UI may do, and
the requirements, the security requirements among them, of both, with no person having approved it: the reviewer app's approval is enough. The user decided so.
Any other change is a person's to approve: where `main` requires review from code owners (a setting the
repository's owner makes on GitHub by hand), GitHub merges a pull request that changes a file outside
`plugins/` and `web/` only once the person CI-31 has the repository name has approved it.

- **CI-28** CI shall count a review as the approval CI-24 needs only where it approves the pull request's current head commit, was given after the pull request's base branch was last changed (to another branch), is its author's latest review that approves or requests changes, has not been dismissed, and is by the GitHub App `agent-sandbox-reviewer-app` or by a person with write access to the repository: the repository is public, and anyone can submit an approving review.
- **CI-29** If a pull request's head branch is in another repository (a fork), then CI shall not merge it by CI-24, whoever approved it.
- **CI-30** CI shall take the auto-merge's code and the rule it applies from the default branch, never from the pull request, and shall run nothing the pull request contains in a run that holds a token that can merge.
- **CI-31** The repository shall name in its `CODEOWNERS` file one person with write access to the repository as the code owner of every file outside `plugins/` and `web/`, that `CODEOWNERS` file included, and no code owner of any file under these two, their `spec/` folders among them.
- **CI-38** CI shall give the permission to write packages to no job but those that push an image (CI-32, CI-46, CI-47), in a run started by a push to the repository's default branch or by the weekly build of its head, and such a job shall sign in to the registry with the run's own `GITHUB_TOKEN` and be handed no other secret, so that no run of a pull request, a fork's included, can push an image.
- **CI-51** CI shall give the permission to write the repository's contents, beside the auto-merge's (CI-24), to no job but the one that puts the archive on the release (CI-49), in a run as CI-38 names it; that job shall be handed no other secret than the run's own `GITHUB_TOKEN`, run no code of a plugin, an agent or a test, and change nothing but that release and its tag.
- **CI-39** CI shall hand the build of an image it pushes (CI-32, CI-46) no token or other secret, and no such image shall hold one in any layer, environment variable or label, whether the registry shows it to everybody or to the repository's owner alone.
