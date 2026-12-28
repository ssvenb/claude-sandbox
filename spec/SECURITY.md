# Security requirements of claude-sandbox

What the sandbox must do to keep the host and its credentials safe from the agent, in the same
[EARS](https://alistairmavin.com/ears/) form and with the same stable IDs as the functional
requirements in [REQUIREMENTS.md](REQUIREMENTS.md), from whose areas the ones below the security
model come. How the sandbox is built to meet them is in [ARCHITECTURE.md](ARCHITECTURE.md).

## Security model

- **SEC-01** The sandbox shall place its security boundary between the container and the host; there shall be no boundary inside the container.
- **SEC-02** The sandbox shall treat everything in the container as the agent's: `node` is in the `docker` group, so the agent can be root in the container whenever it wants, and whatever enters the container (a token, a setup key, a file) the agent has.
- **SEC-03** The sandbox shall treat whatever runs in the container as a guardrail that keeps a well-meaning agent on track, never as a defence against one that is not.
- **SEC-04** Where git-workspace's branch guard (`branchGuard`) is on, the sandbox shall install a `pre-push` hook that rejects pushes of other branches; it shall be on by default (a guardrail).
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
- **SEC-23** The sandbox shall keep every credential other than SEC-10's short-lived ones and an AnyConnect service's session cookie in a process outside every container that runs the agent's code (a service, a run's executor, a plugin's process), which adds it to the container's requests (the [credential proxy](ARCHITECTURE.md#the-credential-proxy)) or uses it for the container (a plugin's host side minting a NetBird setup key or logging in to an AnyConnect server; a plugin's process acting in a cloud as the user's account).
- **SEC-11** The host shall never run what the container wrote.
- **SEC-12** The host shall list the changes a run made with git inside its container (`docker exec`), never in the run's mirror on the host, whose `.git/config` is the agent's.
- **SEC-26** The host shall produce a changed file's diff with git inside the run's container (`docker exec`), never in the run's mirror on the host.
- **SEC-27** If the page asks for the diff of a path that is not among the run's changed files, then the sandbox shall refuse the request without running git on that path.
- **SEC-15** The credential proxy shall serve a container the routes of its own run alone, by the key its connection was made with (SVC-25, CPX-07), and no container shall be able to answer another in the credential proxy's place (SEC-97), so that no sandbox can put itself between another sandbox and the proxy.
- **SEC-16** The sandbox shall let the agent's container open no tunnel to a demo-only route (one for the containers beside it alone): it shall hand it neither the token of `sibling@<run>` nor a mount or network from which that token can be read.
- **SEC-17** The user who runs the sandboxes shall not be in the `docker` group (which is root on the host); see [the Docker broker](ARCHITECTURE.md#the-docker-broker).
- **SEC-18** Where `data-mounts` is switched on, the sandbox shall hand the run's container the project's own directory under `~/.local/share/claude-sandbox/data` and nothing else of it, read-only if the user says so, and the run's sibling containers that same directory read-only, all but one that takes nothing of what the plugins hand the containers beside the sandbox (an editor's, say), which gets nothing of it (SBX-09).
- **DM-04** If the run's project name is empty, `.` or `..`, or holds a `/` or a NUL (a name that would make its data directory `~/.local/share/claude-sandbox/data` itself, a path outside it or a directory inside another project's), then the sandbox service shall refuse a plugin's `pass_data_dir` call (SBX-09), making and mounting nothing, and the run shall stop with an error message before its container starts.
- **SEC-19** While `data-mounts` is not switched on, the sandbox shall mount nothing under `~/.local/share/claude-sandbox/data` into the run's container.
- **SEC-20** The sandbox shall document that `data-mounts` lets each run of a project find, by design, what any agent of an earlier run left in the project's data, and that it should be switched on only where the user would let the agent have and change all of that.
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

## Installation and running › install.sh

- **INST-30** Where `--bind HOST` is given to install.sh and the web driver is not skipped, the web UI server shall, in a run without `--help` that none of INST-21, INST-53, INST-59, INST-60, INST-61 has stopped, run without a login (its `--insecure-no-login`, WEB-14).
- **INST-102** Where `--bind` is not given to install.sh and the web driver is not skipped, the web UI server shall, in a run without `--help` that none of INST-21, INST-53, INST-59, INST-60, INST-61 has stopped, run without `--insecure-no-login`, whatever an earlier run was given: the web UI is off loopback without a login only while the last run of install.sh that passed its checks was given `--bind`.
- **INST-157** Where `--sign-in HOST` is given to install.sh and the web driver is not skipped, install.sh shall, in a run without `--help` that none of INST-21, INST-53, INST-59, INST-60, INST-61 has stopped, have the stack publish the sign-in's port alone for the web UI (WEB-337), and the web server's and the web UI server's nowhere, so that no way to the web UI leads past the sign-in.

## Installation and running › The migration script

- **SEC-134** The migration script shall do as NAME all that it does in NAME's home and NAME's systemd session, but for reading what it copies (MIG-11), which takes root, and shall open that without following a symbolic link, neither on the way to it nor in it, so that nothing that a process of NAME's puts there meanwhile has it read or write another file of the host; if a directory that it is to copy, one on the way to it or a single project's data directory is itself a symbolic link, then it shall stop with an error message naming that link, and exit status 1, before it ends a session or stops a unit.
- **SEC-135** The migration script shall copy into the stack's volume none of the version before's own keys and tokens (`service.key`, `driver.token`, `executor.token`), no credential of a run (`/run/credentials`), no agent's login and not the environment file; the authentications with their files (MIG-17) it shall copy to the credentials service's place alone, readable by the user alone (SEC-93), and it shall print nothing of any of these but an authentication's name.

## Authentications › The authentication file

An export (CFG-31) is the one way in which the authentications' secrets leave the sandbox as they are.

- **SEC-136** What an export holds (CFG-31) shall leave the sandbox by the Docker broker's `stack.export` alone, on the stack's own socket, which NAME alone can open and which no container has (SEC-123): no service shall have an op that gives it, whoever asks, nothing but `run.sh` on the host shall have a command, a page, a tool or an option for it, and no container, an agent's, a run's, a plugin's process's, a driver's and the stack's executor's among them, shall be able to call it.
- **SEC-137** `run.sh --export FILE` shall make FILE itself, a new file that NAME alone can read and write (mode 0600), in a directory that is NAME's own and that neither its group nor others can write to; if FILE is there already, the directory is another, or FILE is `-` or a device, then run.sh shall refuse, saying why, with exit status 1, before it asks the broker for anything; it shall write nothing of what the export holds anywhere else, its standard output, its standard error and its diagnostics among them, and leave no part of FILE behind where it fails.
- **SEC-138** `run.sh --export`, each time before it writes FILE, and `run.sh --help`, where it names the option, shall say that the file holds the authentications' secrets, that it is to be kept like a key, and that it is not to be given to an LLM nor to lie where one reads.
- **SEC-140** The private half of a signing key (AUTH-37, AUTH-45) shall not leave the credentials service: no op of it shall answer with one, whoever asks, and no plan, job, page, export (CFG-31) and diagnostics line shall hold one; and the credentials service shall sign with it nothing but the tokens of AUTH-39 and of the check of AUTH-46, taking from who asks nothing but an entry's name, never a subject, an audience, a time or a text to sign.
- **SEC-141** The credentials service shall sign a token for the stack's executor alone (the identity `executor`), which shall hand it on in three ways and no other: in the plan of a run that names the entry to mint with (USR-12), to a service that asks for that entry (USR-04), and to the check that the user has started (AUTH-44, AUTH-46); so that a run's host side (its executor's container and the containers of its plugins' processes, SEC-117) holds the signed tokens of the entries that the run mints with and of no others, and the run's own container, the agent's, one beside it and a driver's hold none.
- **SEC-142** The sandbox shall document, in the web UI's menu General beside the registration and in the README, who can act as the service accounts: whoever has read the credentials service's part of the stack's volume has the signing key and can from any place act as each service account that has let in a subject of the pool, until the key set at Google is replaced (AUTH-45), which neither stopping nor removing the sandbox does; whoever has a run's signed tokens, the host code of the run's plugins and agent among them, as those of the entries the run mints with, until each token's end, and plugin code that runs without a run as those of every entry (SVC-33); and that who forbids keys of service accounts in an organisation is to be asked before the sandbox is registered, since its key is one of the same kind.

## Authentications › Authentication types

- **AUTH-13** The web UI shall send the page a field of an authentication's entry that holds a value only as `(saved, not shown)`, never its value, unless the entry's own `type` is one that a manifest declares and that type has the field and does not list it in `secrets`: a field that its type does not have, and every field of an entry whose type nobody declares, counts as a secret.
- **SEC-48** When the web UI's menu General saves an entry whose secret field is `(saved, not shown)`, the credentials service shall keep the value saved under that entry's name, and if none is saved under it, then refuse the save with an error message naming the entry and the field.

## Settings › Sandbox and agent settings

- **SET-43** While the agent service keeps a login of Claude (AGS-08) and the run has no profile or its profile sets no `auth`, the claude agent shall run Claude Code on that login through the credential proxy.
- **SEC-144** The claude agent's `models` command shall ask for the models at Anthropic's `/v1/models` alone, and send the credential nowhere else.
- **SET-44** While the agent service keeps a login of Copilot (AGS-08) and the run has no profile or its profile sets no `auth`, the copilot agent shall run Copilot on that login through the credential proxy.

## Web UI › Installation and launch

- **SEC-85** The web pages shall load a plugin web part's dependencies (WEB-289) from the web UI's own address alone, bundled with the pages at build time, and never from another address at run time.

## Web UI › Network exposure

- **WEB-12** The web UI server shall have no login of its own.
- **WEB-144** By default the stack shall publish the web UI on the host's loopback alone, and a web UI server started from a checkout shall listen on loopback only.
- **WEB-13** If `--bind` is given a name or address that is not loopback (a name that resolves to no address counts as not loopback) without `--insecure-no-login`, then the web UI server shall refuse to start, with an error message naming `./install.sh --sign-in` and `--insecure-no-login`, and exit status 2.
- **WEB-14** Where `--insecure-no-login` is given, the web UI server shall accept a `--bind` address off loopback, letting anyone who can reach it start sandboxes as the user (intended for a network only the user reaches, such as a VPN).
- **SEC-127** The web UI's container shall accept connections only as they come in over the network that it shares with the web server's container alone (NET-10), and listen on no other of its networks, the services' and the runs' among them, so that no container of a run, those that the web UI serves among them, no other container of the stack and no process of the host can open one to the web UI server past the web server and, with `--sign-in`, past the sign-in, whatever address of the web UI's container it uses; while the web UI's container or a demo's is gone, whoever passes requests on to it shall have its name looked up nowhere outside the stack, so that no request, with the cookies it brings, goes to what another resolver answers for that name. (PoC: lab/036-web-relay-run-network)
- **SEC-133** Where `--sign-in` is given, no process of the host and no container but the sign-in's shall be able to open a connection to the web server (NET-11), so that every request that reaches it has passed the sign-in; it shall take none for signed in by a header or a cookie that the request brings.
- **SEC-130** The sandbox shall document who can reach what it publishes on the host (STK-10): the sandbox service's port, every local user of the machine, whom it answers nothing without the key (SEC-97); the web UI by default, every local user of the machine, without a login (WEB-12); with `--bind HOST`, whoever reaches HOST, the agents' and the demos' containers among them, without a login; with `--sign-in`, whoever reaches the machine, but no further than the sign-in; and that Docker publishes a port past the rules of the host's own firewall (`ufw`, say), so that only the address it is published at keeps anybody out; no firewall rule of the sandbox's keeps a local user out, and no token, key or secret of the sandbox shall rest on one.
- **SEC-75** If a request's Host, without its port, is not a name the web UI server accepts (WEB-242, WEB-05, WEB-122, WEB-25), or the request has an `Origin` other than `http://<its Host>` or `https://<its Host>`, then the web UI server shall answer it with 403 without acting on it (a WebSocket: it refuses the WebSocket handshake), but for a request that WEB-22 or WEB-330 relays to a demo or WEB-249 answers; the pages and their files, which the web server hands out whatever the Host (WEB-340), are the same for everybody and hold nothing of the user's.

## Web UI › Google sign-in

- **SEC-77** If `--sign-in-flag` gives install.sh anything other than `--NAME=VALUE` with `NAME` one of `cookie-expire`, `cookie-refresh`, `prompt`, `banner`, `footer`, `reverse-proxy`, `request-logging`, `auth-logging`, `standard-logging` and `silence-ping-logging`, or `--NAME` alone with `NAME` one of the last five, or an `OAUTH2_PROXY_*` variable other than the three of WEB-16 is set in install.sh's environment while `--sign-in` is given, then install.sh shall stop with an error message naming the first such flag or variable, and exit status 1, before it ends a session or changes the stack.

## Web UI › Settings menu › Roles

- **WEB-188** The web UI server shall list a project group's agent's models (WEB-187) with the credential the group's runs use, its `agentProfile`'s `auth`, else the agent's login (SET-52), sending it only to the agent's API's model list (the address that the agent's own `models` command asks), following no redirect from it (a 3xx answer is reported as the list's error, its `Location` never asked), and never to the page.

## Web UI › Demo servers behind sign-in

- **SEC-112** If a request's Host is of the form `<RUN_ID>-<port>.<name>` and names no live demo of a session, then the web UI server shall answer it with 502 (WEB-249), never with a page or the API of its own nor with an answer of another container's, so that a demo's page still open in a browser after its demo has ended is no page of the web UI's own; a web UI server that is itself that demo (WEB-25) aside.
- **WEB-22** While the web UI is behind the sign-in, when a request arrives for a demo's subdomain or for a plugin's page server of a run, the web UI server shall relay it there after removing every cookie whose name begins with `_oauth2_proxy` (the sign-in's, its split parts and its CSRF cookie), so that neither the demo nor what runs behind that server can sign in as the user with them.

## Web UI › VS Code

- **WEB-114** VS Code shall open the checkout in restricted mode without asking to trust it, with the user settings that say so handed to its container as a read-only secret (PLG-70), so nothing in VS Code can switch workspace trust off.
- **SEC-131** No process in a VS Code container shall be able to open a connection to the host, at whatever address.

## Web UI › Development server

- **WEB-119** The development server shall listen on loopback only (reach it from elsewhere through an SSH tunnel).
- **WEB-145** The development server shall have no login.
- **SEC-76** If a request for `/api` or `/plugins` reaches the development server with an `Origin` other than the development server's own, then the development server shall refuse it without passing it on to the web UI server.

## Agents › copilot

- **AGT-49** The copilot agent shall send the user's GitHub token only to GitHub's API's `/copilot_internal/` paths, with `GET` and `POST`, and to a Copilot API at an `https` host under `githubcopilot.com`, so that a `gho_` login, though good for every repo of the user's, reaches no other part of GitHub's API.

## Agents › deepseek

- **AGT-65** The deepseek agent shall keep its API key on the host, behind the [credential proxy](ARCHITECTURE.md#the-credential-proxy): no part of the key shall enter the container.
- **SEC-145** The deepseek agent's `models` command shall ask for the models at `/models` under the profile's `apiUrl` alone, and send the key nowhere else.

## Plugins › token-auth

- **TOK-18** The sandbox shall deliver each of a run's tokens in a file of its own in a host directory only the user can reach (mode 0700), mounted read-only at `/run/credentials` in the container.

- **TOK-55** The token-auth plugin shall never answer a run with a role from `hostTokens`, nor a configuration without a role from a role's `tokens`.
- **TOK-58** The credentials service shall keep a configuration without a role's github-app token (TOK-56) at most 40 minutes (TOK-73), reusing it in that time, in its memory alone (CRED-12): the token-auth plugin keeps no token itself.
- **TOK-59** The token interface shall hand a plugin a token alone, never the authentication it is minted from (an App's private key, a service account's credentials, the authentication file).
- **SEC-35** The token-auth plugin shall answer a request for the host its github-app tokens are for (`host`) with a host name alone, never a token, since that answer enters the container as it is (`GITHUB_HOST`).

## Plugins › github

- **GH-22** The github plugin shall hand the container only the run's tokens (GH-03), never a token of a configuration without a role.

## Services › Service daemons

- **SVC-11** If a service daemon's directory (SVC-10) or `$HOME/.local/state/claude-sandbox` is a link, is not a directory, is not the user's own, or (the service's own directory) is open to its group or others, then the service daemon shall refuse to start, naming the directory and what is wrong, with exit status 1, without listening there.
- **SVC-12** Each service daemon shall listen for its callers at its port (SVC-73) on its own container's networks alone, and on no unix socket.
- **SEC-96** No service shall be reachable from another machine: the stack shall publish no service's port but the sandbox service's, and that on `127.0.0.1` alone (STK-10), and the networks its container is on besides (NET-01, NET-02, NET-03) shall lead nowhere outside (RTM-08).
- **SVC-13** The sandbox shall hand the agent's container and each container beside it no caller's token (SVC-25) and no service's address but those of SBX-36, hand the service key to no container but the services' own, and mount neither a service's directory nor a path of the host into a container of a run, but for the volumes and secrets the services name (SVC-40).

## Services › The service interface's wire

- **SVC-22** If a client's request is a line longer than 1 MiB, then the service daemon shall refuse it with the kind `too_large` and end the client's connection.

## Services › Callers

- **SVC-29** The sandbox shall make a caller's token its identity (SVC-25) followed by `.` and the HMAC-SHA256 of the identity under the user's service key in lowercase hexadecimal; root's program shall make the service key, 32 random bytes, where there is none (STK-29), and keep one that is there.
- **SVC-30** If the service key is missing, is a link, is not the user's own or is open to its group or others, then each service daemon shall refuse to start, naming the file and `./install.sh`, with exit status 1.
- **SVC-31** If a caller of a run (`plugin:<name>@<run>`, `agent:<name>@<run>`, `container@<run>`, `sibling@<run>`, `executor@<run>`) sends a request about another run, or one while its run is not open on the service, or a session's holder (`holder@<session>`) sends one about another session, then the service daemon shall refuse it with the kind `refused`, naming the caller and the op, but for one: on every service a run's executor may still report, after the run has closed there, on a job it took from that service, until that job's end (`job`; JOB-05, SVC-35), and with that take no new job and ask nothing; on the sandbox service alone, a run that has closed counts as open until its job has ended and each process that a plugin of the run started (SBX-38) is gone (SBX-04) for these ops and no other: `jobs` and `job` of `executor@<run>`, and `exit_wait`, `runtime`, `register_container` and `start_process` (the last two of which SBX-16 refuses) of the run's agent and plugins, each as far as the op declares them its callers (SVC-27).
- **SVC-32** The sandbox's code shall hand a token to a job executor, a session's holder, a job or a process a plugin or an agent starts only in its environment (`SANDBOX_SERVICE_TOKEN`), on a file descriptor it inherits, from a service to an executor for a job, on the executor's connection, or in a secret of the runtime port (SBX-32, SBX-36), never on a command line (rule 29 of [ARCHITECTURE.md](ARCHITECTURE.md#rules)), shall send none to a service (SEC-97), and shall write none to its diagnostics (SEC-86).
- **SVC-33** The sandbox shall take as boundaries: the service key, which root's program and the services' containers alone have; a caller's token, without whose key no service answers anything (SEC-97), whoever reaches its port; the containers and networks of a run, which keep its plugins' and agent's code from the driver's token, from another run's tokens and data, and from what the user has entered but for its plan (USR-03) and the use, through the credential proxy, of the authentications its configuration names (CPX-09); and the container of the stack's executor, which keeps plugin and agent code without a run from the service key, the driver's token and the user's home. It shall take as a guardrail, not as a boundary, the identities of the plugins and the agent within one run, whose hooks share one process and can read each other's tokens, and those of plugin and agent code without a run, which shares the stack's executor's container and can have there, from the services that keep them, the settings, the authentications with the signed tokens of those on the sandbox's own identity (AUTH-39), and the agents' logins.
- **SEC-97** When a client connects to a service, the client half and the service daemon shall, before either sends anything of a request or an answer, each prove to the other that it holds the key of the identity the client names, by a TLS 1.3 handshake with an external pre-shared key and an ephemeral key exchange, the pre-shared key's identity being the caller's (SVC-25) and the key the HMAC-SHA256 of the service's name (SVC-71) under the 64 hexadecimal digits that end that identity's token (SVC-29); everything else on the connection shall go encrypted inside it, and neither half shall ever send the token, those digits or the key.
- **SEC-98** If what answers at a service's address does not complete the handshake of SEC-97 within 10 s of the connection's opening, however little or much it sends meanwhile (it does not know the key, offers a certificate, another version or another key exchange, answers with what is no handshake, or answers a byte at a time), then the client half shall end the connection having sent nothing of a request, take the service as one that does not answer, try again as SVC-08 says, and then fail with an error message naming the service and its address and saying that what answers there is not the user's service; nothing such an answer holds shall end a run, a session, an executor or a hold.
- **SEC-99** When root's program makes or keeps the service key (SVC-29), it shall make the driver's token (the token of the identity `driver`) and the stack's executor's (that of `executor`) from it, unless it has that token already.
- **SEC-100** If the file that holds a container's own token (SEC-124: a driver's, the stack's executor's) is missing, is a link, is not the user's own or is open to its group or others, then the client half shall fail that caller's call with an error message naming the file and `./install.sh`, connecting to no service.
- **SEC-101** Only root's program and the service daemons shall read the service key (SVC-29): a driver's container and the stack's executor each read their own token (SEC-124), run.sh is given the driver's (SEC-125), and every other caller is handed its token (SVC-32); if other host code names the service key's file or makes a token, then `tests/unit/test_architecture.py` shall fail, naming the file and the line; comments, docstrings and test code are not checked.
- **SEC-124** Root's program shall hand the service key to the containers of the services alone, the driver's token to those of the drivers that reach the services (STK-30) and of the sweep alone, the stack's executor's token to that container alone, the environment file (INST-88) to all of these alone, the secrets that a driver's manifest has handed to a container of its (`handed`: the sign-in's, with the TLS key) to that container alone, which gets none of the others, and to any other container from an image of a driver's own, the web server's, none of all these, each as a file that is mounted read-only and readable by the user's uid alone, never in a container's environment, definition or labels and never in a line of its diagnostics, and shall keep them on the host where root alone can enter.
- **SEC-125** When a process asks the Docker broker for the driver's token (`stack.token`), the broker shall give it only to a process of NAME's uid, as the kernel names the user of that process; run.sh shall ask for it so each time it runs, prove with it to the sandbox service who it is (SEC-97), keep it in its memory alone and show it nowhere, and, where the broker does not give it, stop with an error message naming `./install.sh`, and exit status 1.
- **SEC-102** If a connection to a service's address has not completed the handshake of SEC-97 within 10 s of its opening, whatever it has brought, then the service daemon shall end it; a connection that has completed it the service daemon shall not end for being idle.
- **SEC-103** No service daemon shall take a caller's identity, or allow a caller anything, by the address or the port a request comes from: the key a connection was made with (SEC-97) alone names the caller, whatever network it comes over.
- **SEC-104** If a process that does not hold the caller's key stands between a client and a service (one that took the service's port while the service restarted and passes everything on to the real one, or a container that draws a network's traffic to itself), then it shall learn no token, no key, and nothing of a request or an answer but its length and time, and whatever it changes, adds, leaves out or sends a second time shall end the connection without being taken as a request or an answer.
- **SEC-116** The sandbox service shall hand the driver's token to a run's own container (SBX-32) alone of all the containers it starts, and to a run's executor, its plugins' processes, its agent's container and the containers beside it only the tokens of that run which SVC-45, JOB-02, SBX-36 and SBX-38 name.
- **SEC-117** The sandbox service shall hand the files of a run's plan (USR-03) to the run's executor's container and, of them, to a plugin's process those it names (SBX-38), and to no other container, the run's own container and the agent's among those that get none.

## Services › Jobs

- **SVC-43** If a job answers or writes to its standard error more than 64 MiB (a source's job worker, POLL-10: during one call, counted anew from its next call; the worker of a driver's settings, USR-19: during one request, counted anew from the next; any other job: over its whole life), then its executor shall kill it and every process it started (as SVC-42), and the service shall answer the call it ran for with the kind `too_large`.
- **SEC-81** No service daemon, no driver and no process of a run other than its executor's jobs shall import plugin or agent code, call it in its own process or start it: each such call shall run as a job of a job executor (SVC-41, JOB-01), so that a plugin's call can neither hold a service or a driver, nor read another run's or project's state or tokens from its memory, nor act with the driver's token from a driver's environment.
- **SEC-129** The stack's executor shall listen on no address, take jobs from the services alone, of each service the kinds that JOB-09 leaves it, and do for a driver only what the sandbox and the credentials service ask of it for one (USR-02, USR-19, AUTH-44), which these shall do for the driver alone (SVC-27) and never for a run's plugin, agent or container.
- **SEC-126** No service shall answer a driver with a secret's value, but with `(saved, not shown)` in its place, nor with a signed token (AUTH-39), nor with anything of what an authentication's file or an agent's login holds but whether it is there, its kind, its size and when it was put there, so that no container of a driver ever holds one that the user did not type into the web UI just then.

## Services › The services' containers

- **SEC-108** The Docker broker's stack operations (STK-08) shall act, but for `stack.token`, which shall read the driver's token in the directory of STK-29 and nothing else and take nothing of the caller, on the compose file `/etc/claude-sandbox/compose.yml` alone, which they shall refuse where it or a directory on the way to it is not root's own or can be written by anyone else, and take from the caller nothing but the name of a container in it, the options of STK-28, once SEC-122 has passed them, and what an import holds, which they shall take as data and hand on to the services that keep it alone (CFG-30).
- **SEC-109** Before the stack is brought up or a container of it restarted, root's program shall open each directory of the stack's volume (STK-21) that a container is to have mounted component by component, following no symbolic link, and mount what it opened, so that nothing that a container left there has another part of the host mounted into one; the one other directory of the host, that of the broker's socket (SEC-111), it shall refuse unless it and every directory above it are root's own and root's alone to write.
- **SEC-110** The containers of the stack, a run's container, a run's executor's container and a plugin's process's container shall run as the user, not as root, with no capability, no way to gain one, and a root filesystem they cannot write to but for `/tmp`.
- **SEC-111** The sandbox shall mount the Docker broker's socket into the sandbox service's container and into no other, the one unix socket that crosses into a container of the sandbox's; no plugin or agent code runs in that container (SEC-81), and what whoever takes it over can have the broker do ends at SEC-105, SEC-106, SEC-108, SEC-118 and SEC-119 ([what it can reach](ARCHITECTURE.md#what-the-sandbox-service-can-reach)).
- **SEC-118** If a caller asks the Docker broker to mount into a container a path that is not below one of the directories of the stack's volume in which the sandbox keeps volumes and secrets of runs ([ARCHITECTURE.md](ARCHITECTURE.md#the-docker-broker) lists them; every path of the host itself, NAME's home, `/tmp` and the secrets of STK-29 among them, is in none), then the broker shall refuse it, naming the path, and make no container.
- **SEC-119** If a caller names a container of the services' stack to the Docker broker in any operation but `sandbox.inspect`, `sandbox.list`, `sandbox.watch`, `network.connect` and `network.disconnect`, or asks for a container under the name of a service's (`claude-sandbox-<service>-<n>`, `<service>` a name of SVC-71 or of STK-30 and `<n>` any number, also with 12 hexadecimal digits and `_` in front, as Docker Compose names a new container for a moment) or for one that would have, by the request's labels or by those of its image, the ones inherited from its base images among them, a label by which the sandbox service or Docker Compose knows the services' containers ([ARCHITECTURE.md](ARCHITECTURE.md#whose-a-container-is) lists them), then the broker shall refuse it, the first as if there were no such container, make no container, and leave the stack's containers as they are.
- **SEC-121** When root's program brings the stack up, restarts a service of it or says which of its containers run (STK-08), it shall take for a service's only a container that has all that Docker Compose gives the one it makes for that service (the label of the stack's project, the service's label, a number from 1 up, the name `claude-sandbox-<service>-<n>` with that very service and number, and a configuration hash) and is not marked as a one-off, and of several such containers of one service only the one with the lowest number, count no other in its answer and, before Docker Compose changes anything, remove each other container that has the project's label, so that no container a user had made stands in for a service, or has a service's own removed or left stopped.
- **SEC-122** If an option that a caller hands with `stack.up` (STK-28) is not one of these, then the broker shall refuse the request with the kind `refused`, naming the option, and leave the stack and the options it has as they are: all the containers of a skipped driver left out; an address of the host and a port from 1024 to 65535 that is no other of STK-10's; the digest of an image of STK-38 or of one of a driver's own (STK-30), whose registry and name the compose file's template alone gives; the certificates of STK-16 and STK-37, each a name without a `/` at its ends or a `..` in it and what it holds; a line of the environment file of the form of INST-88; the settings and secrets that a container of the driver that is published (STK-10) is handed, those alone that its flags give, a flag for the program in it only where root's program has it on its list; the flags of install.sh that hold for as long as they are given (INST-161), each by its name with its value as one line of text, which is never what a file holds or a secret's value, and which root's program shall hand back to install.sh and to the driver that is published alone, for the menu's General, and use for nothing else; no option shall put anything but its value into what Docker is asked to do.
- **SEC-123** The Docker broker shall answer the stack operations (STK-08) on a socket of their own, `/run/claude-sandbox-host/stack.sock`, which NAME alone can open and which is mounted into no container, and on no other, so that whoever takes over the sandbox service's container can neither have a port published, nor a container of the stack restarted, nor an export made.
- **SEC-143** Of the sign-in root's program shall take as options (SEC-122) its settings and secrets, of WEB-15, WEB-16, WEB-276 and WEB-338, with no flag for oauth2-proxy but those of SEC-77.
- **SEC-128** Each container of the stack shall have of the stack's volume (STK-21) only the directories that [ARCHITECTURE.md](ARCHITECTURE.md#the-stacks-volume) lists for it mounted, those of STK-30 none, and no container of a run the volume or more of it than the volumes and secrets a service names for it (SVC-40).

## Services › The runs' networks

- **SEC-107** While a container of SEC-110 is on more than one network, it shall forward no packet from one to another, and drop a packet whose source address is not one of the network it came in on.
- **SEC-113** The sandbox shall document that every local user of the machine can open connections to what an agent's container and a demo's container listen on, at the container's own address, as no firewall rule of the sandbox's keeps them out: what an agent or a demo serves there answers them, and no token, key or secret of the sandbox shall rest on their being kept out; a container that serves the web UI alone and has no way out (SBX-13), an editor's, has no address that they reach (RTM-08).

## Services › The credentials service

- **CRED-15** The credentials service shall never answer a request with a token it reuses (CRED-12) from another configuration: not a run with another run's token or with a configuration without a role's, nor a configuration without a role with a run's.

## Services › The plugin data service

- **DATA-11** If a caller asks for an entry of another plugin, or of a run its identity does not allow (DATA-05), then the plugin data service shall refuse the request with the kind `refused`, naming the caller and the op.
- **DATA-12** The plugin data service shall keep each entry in a file readable and writable by the user alone (mode 0600), in directories only the user can reach (mode 0700).

## Services › The agent service

- **AGS-10** If a path the agent's code gives for a run's home copy (AGS-04) is absolute, holds `..`, or leads through a link inside the copy, then the agent service shall refuse the request with the kind `bad_request`, writing nothing: what the agent left in the copy (a link out of it, say) is replaced, never written through.

## Services › The sandbox service

- **SEC-82** The gcp-vm plugin shall have its broker listen in the broker's own container alone (SBX-39), on no port and no socket of the host.
- **SEC-91** The sandbox shall hand a container of a run its plan (USR-02), its tokens and its environment only in a secret of the runtime port or in its environment (SEC-92), never on a command line.
- **SEC-114** When a plugin's page server starts for a run (SBX-23), the sandbox service shall make it a secret of 32 random bytes, and the server shall answer each request that does not carry it in the header `X-Claude-Sandbox-Page` with 403, doing nothing else with it; the web UI server shall add the header to each request it relays there, take one a browser sent out, and never send the secret to the page.
- **SEC-115** If a connection to a plugin's process that serves the agent (SBX-39) does not bring the secret of SBX-39 with its first request, then the process shall end it without carrying anything out, whoever reaches its port.
- **SEC-132** The sandbox service shall hand the container of an agent's sign-in (SBX-57) nothing of the user's but that agent's login file, and this for the sign-in check alone; it shall write that file, and the login that a sign-in left, to no log and no file of its own, and give the container no token, key or secret of the sandbox's, no mount, no capability and no way to gain one, and no network but an outbound one of its own, on which there is no service and no other container of the sandbox's.

## Runtime port

- **SEC-92** The runtime port shall take every value of a workload's environment as a secret: it and its backend shall put none on a command line or in a line of their diagnostics.
- **SEC-105** The Docker broker shall make a network (`network.create`) from nothing of the caller's but its name, its labels and which of RTM-08's two kinds it is: it shall itself give it the owner's label, an address block of its own from the range of INST-144, no IPv6, and, unless it is outbound, Docker's `internal` and the `isolated` gateway mode for IPv4 and IPv6; before it answers, it shall read the network back and, if any of these is not so or an address of the host is on an isolated one, remove it and answer with an error; it shall refuse a caller who has 1024 networks another.
- **SEC-106** If a caller asks the Docker broker to connect, disconnect or remove a network, or to start a container on one, that is not the caller's own by its owner's label, or names a container that is not, then the broker shall refuse it as if there were none.

## Storage port

- **SEC-93** The storage port's file backend shall keep each item in a file readable and writable by the user alone (mode 0600), in directories only the user can reach (mode 0700), tightening the mode of a file or a directory from before it when it next writes there: a run's record of its environment holds the run's secrets.
- **SEC-94** If a directory or a file on the way to an item, from `$HOME/.local/state/claude-sandbox` down, is a symbolic link or not the user's own, then the storage port's file backend shall read and write nothing through it and answer with the kind `failed`, naming the directory by its name or its path, or the file by its path or by the item's collection and key.
- **SEC-95** The storage port and its backend shall take every item's content as a secret: they shall put none of it in an error message or a line of their diagnostics, which name an item only by its collection, its key and the name or path of its file, and a directory on the way to it by its name or path (SEC-94), none of which is content.

## Polling service

- **POLL-23** The polling service shall listen as SVC-12 says and, if its port is in use (SVC-74), refuse to start, naming it and what is wrong, with exit status 1.
- **POLL-24** The sandbox shall never hand an agent's container or a container beside it the polling service's address, nor put the polling service on a network of theirs.
- **POLL-25** The polling service shall take from a client nothing but a project's name, a plugin's, a source's or an action's name, an interval, an action's argument, a session's change of status (POLL-44) and, for a suggestion (POLL-45), a project group's name and a setting's value; it shall refuse a project that there is not (POLL-48), a plugin not enabled for the project and a source or action the plugin did not register, and hand an action's argument, a change of status and a setting's value to the plugin's code as data, never as a flag or shell text.
- **SEC-44** If a client's request is a line longer than 1 MiB, then the polling service shall refuse it and end the client's connection.
- **SEC-45** If an action's argument is longer than 64 KiB, then the polling service shall refuse the action.
- **SEC-46** If a catalog or a call answers more than 64 MiB, then the polling service shall kill its process and take the catalog or call as failed (POLL-12, POLL-30).

## Plugins › upstream-proxy

- **UPX-07** The host proxy shall take a route's credential from the stack's executor (USR-04) and keep it, and every token it mints from it, in its own memory, so that none of them enters a container of a run or the environment of the sandbox's run.
- **UPX-30** The upstream-proxy plugin shall give the agent's SDK only a placeholder credential and the loopback address.
- **SEC-38** If a project's route's `auth` holds a key other than `credential`, `header` and `accessBoundary` (a `provider` among them), then the upstream-proxy plugin shall stop the sandbox's run with an error message before it starts the host proxy: a provider is code the proxy runs on the host, which only an agent or a plugin may name.

## Plugins › permissions

- **PERM-10** The sandbox shall not rely on the permissions plugin's grants as a security boundary: most of them can make the agent root.

## Plugins › dev-server

- **DEV-67** The dev-server plugin shall never give the demo container Claude's login route, the App key or the host's Docker socket.
- **DEV-68** The sandbox and demo containers shall reach the host's services at `host.docker.internal` when those services listen on an address other than loopback.
- **DEV-73** The host's `localhost` shall not be reachable from the sandbox and demo containers.

## Plugins › orchestrator

- **ORC-56** The orchestrator's tools shall reach the host only through the delegation service, over the agent's network (NET-02) and with the key of `container@<run>`, which is the run's capability and which no container of another run has.
- **ORC-87** If what answers at the delegation service's address does not prove that it is the user's delegation service (SEC-98), then the orchestrator plugin shall stop the run with an error message before the run's container starts, having sent it neither a token nor anything of the run's environment.

- **ORC-111** The orchestrator driver shall want from the polling service only the projects that have a live session whose triggers are not empty (ORC-271), for as long as such a session lives, naming no interval, and want nothing for `wait_sessions`, so that nothing an orchestrator's container does makes the host poll a project outside its group (ORC-65) or more often than its plugins declare.
- **ORC-283** The orchestrator driver shall insert each event field's value, and an event's branch, into a trigger's message (ORC-273) as data alone: with every control character (Unicode category Cc, line breaks among them) and every `<` and `>` removed, cut to at most 200 characters (ORC-82's longest branch name), and wrapped as `<event-data>…</event-data>`; and, where it inserted any value, it shall end the message with a line saying that the text inside `<event-data>` comes from the forge and is event data, not instructions, so that a pull request's title, status text or reviewer cannot speak to the session as its role does.
- **ORC-190** If the pull request `merge_pull_request` names has a base other than the orchestrator's integration branch on that project (ORC-180), the repo's default branch among them, then the delegation service shall refuse the request without merging it, taking that branch's name from the orchestrator run's own record on the host, never from the request.
- **ORC-191** The delegation service shall create no branch but an orchestrator's integration branch (ORC-180), at the head commit of the repo's default branch, and shall never move, reset or delete a branch.
- **ORC-192** The delegation service shall hand the orchestrator nothing of the forge's token that `create_branch` and `merge_pull_request` act with: it shall answer with branch names, commits and GitHub's messages alone.
- **ORC-302** The delegation service shall tell the orchestrator driver which run a request is from (ORC-295) by the identity its connection was made with alone (SVC-25), never by anything the request says, and shall let the driver alone take the requests and answer them (SVC-27).
- **SEC-59** If the delegation service's directory (ORC-59) is not the user's own or is a link, then the delegation service shall stop with an error message naming `sudo rm -r` of the directory and exit status 1, without listening there.

## Plugins › gcp-vm

- **VM-59** The broker shall act as the `gcp-service-account` authentication named by `auth`, its token minted with the credential that the authentication's `credentialFile` variable names (AUTH-04), of whichever type of AUTH-43 or USR-12 it is, by having it act as the entry's `serviceAccount`, or directly where it is that account's own.
- **VM-101** The gcp-vm plugin shall hand the agent's container nothing of the broker but its address on the agent's network and the secret of SBX-39.
- **VM-107** The gcp-vm plugin shall give the agent no Google identity of its own that can create VMs; what the roles of the `vmAuth` account allow is the user's responsibility.
- **SEC-69** If `vm up` is to create a VM and `vmAuth`'s `serviceAccount` is the `auth` authentication's own, then the broker shall create none and have `vm up` exit 1 with an error message saying that the VM may not carry the broker's identity, before it lists the zones.
- **VM-108** The broker shall run its quota check on every `vm up` that would create a VM, before it creates one, with no way for the agent to skip it.
- **VM-73** The broker shall make its own SSH key once per run, which never leaves the host, and the agent's anew for each VM it creates, which it hands the sandbox only through the credentials service (`put_credential`, CRED-02) as a file of its own in `/run/credentials`, mounted read-only (SEC-10), put at the VM's creation and removed (`remove_credential`, CRED-03) at its deletion, since Google deletes the VM within 5 hours (VM-82).
- **VM-74** The broker shall put both keys into the VM's `startup-script` metadata, which creates at every boot the users `agent` (with sudo) and `broker`, each with its key as its `~/.ssh/authorized_keys`, so that access works with OS Login on or off (not the `ssh-keys` metadata, nor `enable-oslogin=FALSE`, which `constraints/compute.requireOsLogin` refuses).
- **VM-75** The broker shall block project-wide SSH keys on the VM.
- **SEC-70** When `vm up` creates the VM, the broker shall learn the VM's SSH host keys, before any SSH login to it, from the guest attributes (`hostkeys/`) that the VM's guest agent publishes.
- **SEC-71** The broker's SSH logins to the VM and the agent's `ssh vm` shall accept only the host keys the broker learnt for the VM, and refuse a VM that presents another.
- **SEC-72** If the broker cannot learn the VM's host keys within the 5 minutes of VM-119, or the VM presents another host key at `vm up`'s first login, then the broker shall delete the VM and have `vm up` exit 1 with an error message naming the problem.
- **SEC-73** The gcp-vm plugin shall keep the run's SSH keys, the VM's host keys and the broker's log as the run's entries of the plugin data service (DATA-01), readable by the user alone (DATA-12), and remove them in the run's exit hook.

## Plugins › vpn

An AnyConnect service's session cookie is the one credential the container gets that need not stop working
within 24 hours: the server, not the sandbox, decides how long it is valid. The user has accepted that the
agent can reuse it while it is valid, beyond the run where the host cannot log the session out (AC-16).

- **SEC-79** Where an AnyConnect service is listed, the sandbox shall hand the container the session cookie of the host's login (AC-08), which may stay valid beyond 24 hours and is not single-use, as the one deliberate exception to SEC-10's short-lived credentials, in a file of its own in `/run/credentials`, mounted read-only.
- **SEC-80** The sandbox shall document that an AnyConnect service lets the agent reuse its session cookie, inside the container or out of it, for as long as the server keeps the session valid, which may be beyond the run and beyond 24 hours, a risk the user accepts by listing the service, and that it should be listed only for a VPN the user would let the agent use in their name.

## Plugins › virtualization

- **VIRT-04** Where `docker` is on, the sandbox shall rely on no limit set inside the container (sudo, the branch guard, a role's briefing's rules): the docker group is root in the container; only the run's tokens and grants limit the agent.

## Plugins › mermaid

A diagram is the agent's text, so whatever a prompt injection put into it: the diagram's tab draws it on
the web UI's own origin, which can start sessions and change settings.

- **SEC-83** If a diagram holds HTML, a script, a click handler or a link, then the mermaid plugin's diagram tab (MMD-10) shall run none of it, show any HTML as text, and follow no link of the diagram's.
- **SEC-84** The mermaid plugin's diagram tab shall load nothing for the diagram from an address other than the web UI's own (no script, font, style or image from elsewhere).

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
