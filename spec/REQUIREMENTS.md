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

Each requirement has a stable ID (`AREA-nn`); a removed one's ID is not reused. These are the requirements of the design in
[ARCHITECTURE.md](ARCHITECTURE.md), which is not built yet. The security requirements are in [SECURITY.md](SECURITY.md), those of one component in its own `spec/`.

| Term | Means |
|---|---|
| **run** | one agent's work, known by its run ID: its container, its sidecars, its workspace and what is kept of it until it is deleted for good |
| **session** | a run's agent while it runs, in a chat or a terminal; a resumed run is another session |
| **driver** | a program that starts and shows sessions: the command line's, the web UI's, the orchestrators', the sweep |
| **service** | sessions, actions, tokens, gateway or views |
| **sidecar** | a container beside the agent's, which a plugin or an agent declares |
| **action** | an operation outside the agent's container, which the agent, the user or a driver asks for |
| **route** | a way through the gateway to one target |
| **view** | what plugins show of a project: pull requests, CI, demos |
| **job** | a process that runs a plugin's or an agent's code for a service |
| **NAME** | the one user of the machine whom the sandbox was installed for |

## Installation and running

A release has a version, `<major>.<minor>.<bugfix>`, four images under it in the registry, and an archive with the **host's part**: `install.sh`, `run.sh`,
the Docker broker, the compose file's template and the manifests. Another bugfix changes the images alone.

### install.sh

- **INST-08** The sandbox shall need on the host nothing but Linux with systemd, a package manager of `apt-get`, `dnf`, `pacman` and `zypper`, and what install.sh installs: Docker Engine 28.0 or later with its compose plugin, the Sysbox runtime and `python3`.
- **INST-10** If install.sh is run without root and without `--dev` and `--help`, with `--user` naming no user of the host, or with one whose uid is 0, then install.sh shall stop with an error message saying how to call it, and exit status 1, before it changes anything.
- **INST-167** When `sudo ./install.sh --user NAME` is run, install.sh shall install what INST-08 names and is missing, the Docker broker and NAME's launcher `claude-sandbox`, write the compose file, and bring the stack up.
- **INST-168** When install.sh has brought the stack up, it shall wait up to 60 s until every container of the stack says that it is ready, and exit with status 0 then, else with status 1, naming each container that is not and how to read its log.
- **INST-108** If Docker or Sysbox has to be installed or restarted while containers run that are not the stack's, then install.sh shall stop with an error message naming them and exit status 1, before it changes anything.
- **INST-18** When install.sh is run again with the same options on an unchanged host, it shall change nothing, and when it is run after one that was cut short at any moment, it shall leave the host as one whole run does.
- **INST-161** When install.sh is run without an option that an earlier run was given, it shall go by the earlier value, unless `--unset OPTION` names it.
- **INST-61** If an option is none of install.sh's own nor one that a driver's manifest declares, or has a value that its declaration does not allow, then install.sh shall stop with an error message naming it and exit status 1, before it changes anything.
- **INST-26** Where `--skip DRIVER` is given, the stack shall have no container of that driver.
- **INST-144** install.sh shall take every network of the sandbox from one IPv4 range, `--network-range CIDR` (a prefix of /12 to /20) or `10.213.0.0/16`, and, if that overlaps a route of the host other than a default one or one of the sandbox's own, stop with an error message naming both and exit status 1, before it changes anything.
- **INST-169** Where `--proxy URL` is given, every container of the sandbox that reaches the internet shall do so through that proxy, but for the hosts that `--no-proxy` lists.
- **STK-16** Every container of the sandbox and every image build on the machine shall trust the certificate authorities of the host's system store as install.sh last found it, and the variables `SSL_CERT_FILE`, `REQUESTS_CA_BUNDLE` and `NODE_EXTRA_CA_CERTS` shall name them there.
- **INST-170** Where `--dev` is given, without root, install.sh shall install the test tools into the checkout and change nothing else.
- **STK-18** When install.sh is run for another NAME than before, it shall say that the earlier user's sandbox stops working, and go on only where `--yes` is given or the user agrees, else stop with exit status 1 and change nothing: a machine has one sandbox.
- **INST-158** The sandbox shall have no systemd unit on the host but the Docker broker's two, `claude-sandbox-broker.socket` and `claude-sandbox-broker.service`.

### Export and import

- **CFG-31** When `sudo ./install.sh --export FILE` is run, install.sh shall write the settings and the authentications with their files, but no agent's login and no signing key, into a new file that root alone can read.
- **CFG-30** When `sudo ./install.sh --import FILE` is run, the sandbox shall put each setting and authentication that FILE holds in the place of the one of that name and leave every other as it is.
- **CFG-32** If FILE of an import holds anything that a save in the web UI would refuse, then the sandbox shall change nothing and install.sh shall name each thing at fault, without a secret's value, and exit with status 1.

### The migration script

- **MIG-28** The repository shall hold at its root one migration script, named after the version it migrates to, which, run as root on the version before this design, stops its stack, carries over the settings, the authentications with their files, the agents' logins and each project's data, naming each setting that there is no more, and removes its units, containers and networks; run twice it shall do no harm.
- **MIG-29** If install.sh finds an installation of the version before, then it shall stop with an error message naming the migration script and exit status 1, before it changes anything.

## The stack

- **STK-01** The stack shall be the containers of one compose file, `/etc/claude-sandbox/compose.yml`, which root alone can read and write: the five services, the job executor, oauth-proxy where a sign-in is configured, nginx, the UI web server and one for each driver.
- **CMP-14** install.sh shall make the drivers' containers in the compose file from the drivers' manifests and hold no list of drivers, plugins or agents of its own.
- **STK-04** When a container of the stack ends by itself, or the machine or Docker was restarted, Docker shall start it again without a login, every open session going on.
- **STK-10** The stack shall publish no port on the host but the web UI's and those of the sidecars that it shows, of oauth-proxy where a sign-in is configured and else of nginx.
- **STK-05** The compose file shall name the sandbox's images by the tag `X.Y` of the version that install.sh is of, and every image of others by its digest.
- **STK-47** When root runs `docker compose -f /etc/claude-sandbox/compose.yml up -d`, the stack shall go over to the newest bugfix of its version `X.Y`, every open session going on. (PoC: lab/065-bugfix-update)
- **STK-39** Where install.sh is run from a clone of the repository, it shall build the images itself, each only if what it is built from has changed, and ask no registry for them.
- **STK-38** The sandbox's own code shall be in four images, each with only the code and the packages that its containers use: `claude-sandbox-services`, `claude-sandbox-jobs` with the plugins' and agents' code, `claude-sandbox-drivers`, and `claude-sandbox-web-server` with the pages.
- **STK-33** No image in the registry shall hold an agent's program or anything else that its licence does not let anybody pass on.
- **STK-21** The sandbox shall keep everything that outlives a container in one Docker volume, `claude-sandbox-<uid>`, and nothing in NAME's home.
- **STK-11** Each container of the stack shall write its diagnostics to the host's journal as `claude-sandbox-<name>`.

## Networks

Three kinds: the one **trusted** network, a **cable** for each container that is not trusted, and the **static** networks from the browser to the web UI's driver.

- **NET-13** The trusted network shall have as members the services and the job executor, and no other container, and lead nowhere else.
- **NET-14** Each driver's container, each run's agent container and each sidecar shall be on a cable: a network of its own with two members, that container and the gateway, which leads nowhere else.
- **NET-15** The stack shall have a network of their own for each two of these that are neighbours, and for no others: oauth-proxy and nginx, nginx and the UI web server, nginx and the web UI's driver.
- **NET-16** Each of these shall have an outbound network of its own, which leads to the internet, and no other container of the sandbox one: a run's agent container, a sidecar that declares it, the container of an agent's sign-in, the gateway, the job executor, oauth-proxy, and the container that publishes the web UI's port.
- **NET-05** While two runs run, no container of one shall be able to open a connection to a container of the other, whatever address it uses. (PoC: lab/026-cross-network-netadmin)

## Code

- **SVC-68** If code of a component uses one that the layers of [ARCHITECTURE.md](ARCHITECTURE.md#layers) do not let it use, then `tests/unit/test_architecture.py` shall fail, naming the file and what it uses.
- **SVC-83** If code other than the job executor's loads a `plugin.py` or an `agent.py` or starts a plugin's or an agent's program, then `tests/unit/test_architecture.py` shall fail, naming the file and the line.
- **STK-14** If the compose file's template gives a container a namespace of the host, `privileged`, a capability, a device, a mount, a network or a published port that the list in `tests/unit/test_architecture.py` does not have for it, then that test shall fail, naming the container and the key.

## Logging

- **LOG-02** When a program of the sandbox warns the user, it shall write one line `⚠️  COMPONENT: MESSAGE` to its standard error and go on; when it refuses what it was asked, it shall write `❌ COMPONENT: MESSAGE`, which says what the user can do about it, and exit with status 1.
- **LOG-10** Each line of a program's diagnostics shall have the form `TIMESTAMP LEVEL COMPONENT: MESSAGE`, its level one of `ERROR`, `WARNING`, `INFO` and `DEBUG`, its time in ISO 8601 with its offset, and its message naming the run or the project it concerns.
- **LOG-12** The sandbox shall write lines at `DEBUG` only where install.sh was given `--debug`.
- **LOG-30** The start and the end of a service, a session and a sidecar shall be logged at `INFO`; whatever else succeeds or ends as expected, and a request that a service refuses, shall be logged at `DEBUG` at most; what the gateway refuses a run's container shows at `WARNING`.
- **LOG-32** The sandbox shall log a failure once, where it is decided what happens next, and a failure that repeats for the same reason only the first time and when it is over.
- **LOG-24** If a command that the sandbox started fails, then the line about it shall give its exit status and the last 5 lines of its standard error.

## Components

- **CMP-01** The components of the repository shall be each directory under `plugins/`, `agents/`, `drivers/`, `src/services/` and `src/interfaces/`, each other directory under `src/`, and `web/`, `.github` and `examples`; whatever lies in none of them is the root's.
- **CMP-02** Each component shall have its requirements, models and architecture in its own `spec/`, its tests in its own `tests/`, split into `unit/`, `integration/` and `acceptance/`, and a `README.md`, which for `.github` is a part of the root's.
- **CMP-03** The root's `spec/` shall hold only what concerns more than one component, each of its headings with requirements on the list `spec/models/shared.txt` with the reason.
- **CMP-04** If two requirements have the same ID, or one has a higher number than `spec/models/ids.txt` gives for its area, then the model check shall fail, naming the ID.
- **CMP-06** If a relative link in a Markdown file outside `lab/` and `research/` leads to no file, heading or anchor, then `tests/unit/test_links.py` shall fail, naming the file and the line.
- **CMP-07** If a file of the core (`src/`, the root) names a plugin, an agent or a driver, then `tests/unit/test_mentions.py` shall fail, naming the file and the line; its exceptions are on one list in the test.
- **CMP-12** The unit tests of each component shall pass in a copy of the repository without every plugin, agent and driver that the component is not built on.

## The requirements' formal model

Selected areas have a formal model in SMT-LIB beside the text, which stays the source of truth: [FORMAL_MODEL.md](FORMAL_MODEL.md).

- **SPEC-01** The model check shall take as a requirement's hash the first 12 hexadecimal digits of the SHA-256 of its text, each run of whitespace made one space and a link's target left out.
- **SPEC-13** If a model refers to a requirement that there is not, or by another hash than its text has now, then the model check shall fail, naming the reference.
- **SPEC-14** If a requirement under a heading that a model names has neither a clause in it nor a mark that leaves it out with a reason, or has both, then the model check shall fail, naming the ID.
- **SPEC-48** If a heading that directly holds requirements is named by no model and is not on the exempt list of its `spec/` folder with a reason, or an entry of that list is not needed, then the model check shall fail, naming it.
- **SPEC-17** If two clauses can apply at once and demand different values of one outcome, then the model check shall fail, naming both requirements and one such situation.
- **SPEC-18** If a clause can never apply, or others always demand the same where it does, then the model check shall fail, naming the requirement.
- **SPEC-19** If there is a situation in which the model says that an outcome must be decided and no clause decides it, then the model check shall fail, naming the outcome and the situation.
- **SPEC-21** Where a model waives a gap or a redundancy with a reason, the model check shall list the waiver and not fail on it.
- **SPEC-23** If the solver does not answer a query within 60 s, or the whole check is not done within 10 minutes, then the model check shall fail.
