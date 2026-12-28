# Requirements of `src/interfaces/driver`

What `src/interfaces/driver` shall do. What holds of more than one component is in [the root's requirements](../../../../spec/REQUIREMENTS.md).

## Configuration

### Project file

- **CFG-01** The sandbox shall read a project's settings from its project file, `projects/<name>.json`, which the sandbox service keeps (CFG-29), the one place they are made: the sandbox's own at the top level, an agent's under `.agents["<agent>"]`, a plugin's (and a switched plugin's switch, PLG-02) under `.plugins["<plugin>"]`, each under the key its owner declares (see [Settings](ARCHITECTURE.md#settings)).
- **CFG-02** The sandbox shall take a run's settings only from the files of its configuration (the project file, its project group's `groups/<name>.json`, its role's part for the group in `roles.json` and `settings.json`, CFG-18) and from the run's `run.sh --set <VAR>=<value>` for a setting's variable (AUTH-08): not from the sandbox's own directory, a `.env` file or a variable of its environment (SET-31).
- **CFG-03** When `run.sh --project <name>` is given and there is a project file `<name>.json`, the sandbox shall start the run with that project file.
- **CFG-21** If `run.sh --project <name>` is given and there is no project file `<name>.json`, then run.sh shall stop with an error message naming the file and exit status 1; there shall be none, a save or an import of one being refused, whose `<name>` is empty, has more than 120 bytes in UTF-8, holds a `/` or a character that cannot be printed, or starts with `.`.
- **CFG-22** When `run.sh --group <name>` is given without `--project` and `<name>` is one of the system's `groups` (`settings.json`), run.sh shall start the project group's own run, with no project file and no repo.
- **CFG-23** If `run.sh --group <name>` names a group that is not one of the system's `groups`, then run.sh shall stop with an error message naming the groups there and exit status 1.
- **CFG-24** If `run.sh` is given both `--project` and `--group` and no `--role`, or a `--role` that does not orchestrate that group, then run.sh shall stop with an error message and exit status 1.
- **CFG-04** The sandbox shall take the repo the agent works on from the project file's `repo` (a setting of the sandbox's own, handed to every stage as `REPO_URL`): a git URL, or none (empty, or only blanks).
- **CFG-05** Where no repo is named, the sandbox shall start an empty repo with no remote in the container.
- **CFG-08** If a project's repo is neither none nor a git URL (`<scheme>://…` or `<user>@<host>:…`; a path on this machine, say), then the sandbox shall refuse it.
- **CFG-09** Where a project names a repo, the sandbox shall not clone it on the host: `$REPO_URL` shall be the URL.
- **CFG-28** Where a project names a repo and no plugin that clones it is switched on for it, the sandbox shall start the run with nothing cloned and refuse nothing.
- **CFG-20** If `run.sh` is asked to start a session with neither `--project` nor `--group`, then run.sh shall stop with an error message and exit status 1, whatever directory it was started in.
- **CFG-12** The sandbox shall treat every key of the project file but `group` as optional.
- **CFG-17** A plugin that reads config shall work without a project file.
- **CFG-13** The sandbox shall pass nothing in the project file to the container by itself; only what a plugin hands over via `pass_*` shall cross over. See [examples/projects/](../../../../examples/projects/).
- **CFG-18** If a file of the run's configuration (the project file, the project group's file, the role's part for the group in `roles.json`, `settings.json`) sets a setting that its owner declares for another of them (`agent` or `agentVersion` in the project file, say), or a profile setting (SET-46) anywhere but in a profile, then the sandbox shall refuse the file, naming the key and the file it belongs in.
- **CFG-26** If the project group's file, the role's part for the group in `roles.json` or `settings.json` sets a key that no owner declares (at the top level, or in an agent's or a plugin's section), then the sandbox shall refuse the file, naming the key and the project file as the file it belongs in.
- **CFG-27** If the project file sets a key that no owner declares (at the top level, or in an agent's or a plugin's section), then the sandbox shall not refuse the file for it.
- **CFG-19** If a project file names no `group`, or a group not among the system's `groups`, then run.sh shall refuse the run and a save or an import of the file shall be refused.

An example of a project file: [examples/projects/](../../../../examples/projects/).

## Authentications

### The authentication file

- **AUTH-08** When the CLI driver (`run.sh`) is given `--set <VAR>=<entry>` for the variable of an authentication setting of a plugin the run enables or of the run's agent (`run.sh --set SOME_AUTH=reviewer`), the sandbox's run shall take that entry for that setting, in that run alone (a kind's of a list, AUTH-18: only where its plugin runs).
- **AUTH-26** If the CLI driver (`run.sh`) is given `--set` for a variable an authentication setting fills (`--set GH_HOST=…`), then the sandbox's run shall stop with an error message naming the variable and exit status 1 before its host stages run.
- **AUTH-27** If an authentication setting that takes one type and has a variable of its own (`env`), of a plugin the run enables or of the run's agent, names an authentication the authentication file lacks, one of another type or one without a field other than a `File` field its type requires, or no plugin or agent declares the setting's type, then the sandbox's run shall stop with an error message naming the setting's variable and the entry before its host stages run.

### Authentication types

- **AUTH-12** The sandbox shall take authentication types only from the `authTypes` of the manifests of the checkout's plugins and agents, enabled or not, each declaring the types its settings take: the fields an entry of the type must hold (`required`), those it may (`optional`), and which of them hold a secret itself (`secrets`).

```json
"authTypes": {"netbird-setup-key": {"required": ["key"], "optional": ["managementUrl"], "secrets": ["key"]}}
```

- **AUTH-29** If a plugin's or agent's `authTypes` declares a type not named in lowercase letters, digits and `-`, one holding a part other than `required`, `optional` and `secrets` or a part that is not a list of field names, a field that is both required and optional or listed twice, a field named `type`, or a secret that is not one of its fields or is a `File` field, then a run whose settings name an authentication of one type shall stop with an error message naming the plugin or agent and the type before its host stages run.
- **AUTH-14** Where several plugins or agents declare one type identically, the sandbox shall take it as one type.
- **AUTH-15** If two plugins or agents declare one type differently, then a run whose settings name an authentication of one type shall stop with an error message naming the type and both of them before its host stages run.
- **AUTH-16** The sandbox shall provide the authentication types that its plugins and agents declare, and no others; of each the requirements of whoever declares it shall say which settings name an entry of it and which fields it has.

### Authentication settings

- **AUTH-17** The sandbox shall let a plugin or agent declare a setting of type `auth` naming the authentication type it takes and, in `fills`, which of its own variables each field of the entry fills.
- **AUTH-23** The sandbox shall set each variable of an `auth` setting's `fills` that a field other than a `File` field fills from that field of the entry the setting names alone, as its text, and leave it unset where the entry has no value for it; nothing else shall set it (AUTH-26).

```json
{"key": "auth", "env": "A_PLUGIN_AUTH", "type": "auth", "auth": "gcp-service-account", "label": "Service account",
 "fills": {"serviceAccount": "A_PLUGIN_ACCOUNT", "project": "A_PLUGIN_PROJECT"}}
```

- **AUTH-18** Where a setting is a list of `{kind, auth}` entries declaring `kinds`, the sandbox shall, in a configuration the setting is for (one marked `withoutRole` only in a configuration without a role, any other only in a run), set each kind's variable to the name its entry gives and fill that kind's `fills` variables, as an `auth` setting of its own would.

```json
"kinds": {"github-app": {"env": "APP_AUTH", "fills": {"appId": "APP_ID", "privateKeyFile": "APP_KEY_FILE"}}}
```

- **AUTH-19** Where an authentication setting has no `fills` (an agent's `auth`; a route's `credential`; a vpn service's `auth`, which takes a `netbird-pat`, a `netbird-setup-key` or an `anyconnect-password`), the sandbox shall set no variable from the entry but the setting's own, holding the entry's name, and the setting's owner shall read the entry from the authentication file itself.
- **AUTH-24** The sandbox shall hand `SANDBOX_SETTINGS_DIR`, as an absolute path in its container, to every host stage of a run, whichever driver started it, and to every plugin's `suggest` program, holding the path of a directory made for it alone, whose `auth.json` has the entries that the configuration it runs in names (USR-03) and no others, each with its files in `auth-files/<entry>/<field without File>`.

## Settings

### Sandbox and agent settings

- **SET-02** Where the run's profile sets `agentVersion`, the sandbox shall run that version of the agent CLI; otherwise it shall run the latest release, asked of the npm registry on every run, unless the registry names none (SET-72).
- **SET-72** If the run's profile sets no `agentVersion` and the npm registry names no latest release of the agent CLI within 10 seconds, then the sandbox shall leave the agent CLI at the version the session's image has, warning that it could not reach the registry, and go on.

### Agent profiles

- **SET-45** The sandbox shall read each agent's profiles from `.agents["<agent>"].profiles` in this machine's `settings.json`: an ordered list, each profile with a `name`.
- **SET-46** A profile shall hold the agent's `auth` and `agentVersion` (and what else the agent declares for a profile), each optional, with the defaults stated where each is required.
- **SET-47** If a profile's `name` is not 1 to 64 letters, digits, `-` or `_`, or repeats another profile's name of the same agent, then the web UI server shall refuse to save it and run.sh shall refuse the run.
- **SET-66** If the run's profile holds a key other than `name`, `model`, `effort` (SET-62) and the settings SET-46 gives a profile of its agent, then run.sh shall refuse the run, naming the profile and the key.
- **SET-48** The sandbox shall start every run of a project group that is not resumed, the group's own run among them, with the agent named by the group's `agent` (`groups/<name>.json`): one of the agents shipped, by default the one that the core's `kernel.json` names.
- **SET-69** If the run's agent is none of the agents shipped, then run.sh shall refuse the run, naming the agents shipped.
- **SET-49** Where the group's `agentProfile` names one of its agent's profiles, the sandbox shall start the group's runs that are not resumed with that profile.
- **SET-50** Where the group sets no `agentProfile`, the sandbox shall start the group's runs that are not resumed with the profile settings' defaults, even if the agent has profiles.
- **SET-51** If the group's `agentProfile` names no profile of the group's agent, then run.sh shall refuse a run of the group that is not resumed, naming the agent's profiles.
- **SET-52** The sandbox shall keep one login for each agent that has a sign-in (AGS-08), the same for every profile of the agent, every project and every run on this machine.
- **SET-54** When a run is resumed that kept the agent and the profile it was started with, the sandbox shall run it with that agent and, where it was started with none or its agent still has that profile, with that profile, whatever its group sets by then.
- **SET-67** If a resumed run kept a profile that its agent no longer has, then run.sh shall refuse the run, naming the profile and the agent's profiles.
- **SET-75** When a run is resumed, the sandbox shall run it on the model and at the reasoning effort it last ran with, whatever its role sets by then: the last picked in its composer, else those it was started with; a chat whose agent no longer offers that model aside.

```json
// settings.json
{"groups": ["work"],
 "agents": {"an-agent": {"profiles": [
   {"name": "login"},
   {"name": "team", "auth": "team-token", "agentVersion": "2.1.0"}]}}}
// groups/work.json
{"agent": "an-agent", "agentProfile": "team"}
```

### Target branch

- **SET-13** The sandbox shall take the run's target branch from the target branch the run is given where it is given one (SET-76); else from its role's `targetBranch` for the project's group (`groupSettings.<group>.targetBranch`) unless the project's `roleTargetBranch` is `false` (SET-17); and, where neither names one, take the repo's default branch.
- **SET-76** Where a run is given a target branch of its own (`run.sh --target <branch>`), the sandbox shall take that branch as the run's target branch, in place of its role's `targetBranch`, whatever the project's `roleTargetBranch` says.
- **SET-37** Where the run's target branch is one the run is given (SET-76) or its role's `targetBranch` (SET-13), the sandbox shall hand every stage its name as `TARGET_BRANCH`; where it is the repo's default branch, the sandbox shall hand no `TARGET_BRANCH`.
- **SET-15** When a forge plugin opens a pull request on the run's repo that names no base of its own, the forge plugin shall target the run's target branch where it is one the run is given (SET-76) or its role's `targetBranch` (SET-13), and otherwise leave the base to the forge, the repo's default branch.
- **SET-17** Where `roleTargetBranch` is `false`, the sandbox shall not apply the role's `targetBranch` for the project's group to this project, keeping its work on the repo's default branch unless the run is given a target branch of its own (SET-76) (default: `true`).

### Run branch

- **SET-23** The sandbox shall begin each run's own branch name (SET-78) with its project group's `branchPrefix` (a setting of the sandbox's own in `groups/<name>.json`, handed to every stage as `BRANCH_PREFIX` where set); where the group sets none, with the run's agent manifest's `branchPrefix`, else with the agent's directory name.
- **SET-78** When a run is created (not resumed), the sandbox shall work out on the host, once, the run's own branch name `<prefix>/<yyyymmdd>-<RUN_ID>`, with `<prefix>` as SET-23 says and `<yyyymmdd>` the day the run is created (UTC), and keep it with the run, for a project's run and a project group's run alike.
- **SET-79** When a run is resumed, the sandbox shall take the run's own branch name from what it kept with the run (SET-78), whatever the group's `branchPrefix` or the agent says by then.
- **SET-80** The sandbox shall hand every stage of a run the run's branch as `RUN_BRANCH`: the branch `run.sh --branch` names where it names one, else the run's own branch name (SET-78, SET-79).
- **SET-81** If a run is resumed that has no own branch name kept with it (it was created before runs kept one), then run.sh shall stop with an error message saying that the run was created before runs kept their branch and cannot be resumed, and exit status 1, before the run's container starts.
- **SET-82** When a run is created (not resumed), the sandbox shall keep in the run's record on the host (`~/.local/state/claude-sandbox/runs/<RUN_ID>.json`), beside its own branch name (SET-78), the run's project (for a project group's run, the project it was started on, else none) and the branch the run works on (`RUN_BRANCH`, SET-80: the branch `run.sh --branch` names, else its own branch name), for a project's run and a project group's run alike.
- **SET-86** Where a run's record keeps no branch the run works on (the run was created before runs kept one, SET-82), the sandbox shall take as that branch the branch its record keeps for a project group's run started on a project, else its own branch name (SET-78), else none.
- **SET-88** When a run is created (not resumed), the driver interface shall keep in the run's record the run's target branch as SET-13 resolves it: its name where it is the target branch the run is given (SET-76) or its role's `targetBranch` (SET-13), with each `{branch}` in it replaced by the branch the run works on (`RUN_BRANCH`, SET-80) as a plugin that works on the branches expands it, whether or not one runs, and else a mark that it is the repo's default branch, with no name; a resume shall keep it as it is and add none to a record that keeps none.
- **SET-83** When a run is created (not resumed), the sandbox shall keep in the run's record the role it runs as (none where it runs with no role) and its parent run: the RUN_ID of the orchestrator run that started it (`start_session`), else none.
- **SET-87** When a run is started or resumed, the sandbox shall keep in the run's record the time it was last started or resumed.
- **SET-84** When a run whose record keeps a role (SET-83) is resumed, the sandbox shall run it as that role and with the parent run its record keeps, whatever role the resume is given, so that a run resumed without an ended session of it (a pull request's **Resume**, an orchestrator's `resume_session` of a kept run) neither takes the first role of `roles.json` nor leaves its orchestrator.
- **SET-85** Where a resumed run's record keeps no role (the run was created before runs kept one), the sandbox shall run it as the role the resume is given, else as the first role of `roles.json`.

### Model and reasoning effort

- **SET-57** The sandbox shall take a run's reasoning effort, where its agent's manifest says that it takes one (`takes`: `effort`), from the role's settings per project group (`groupSettings.<group>.effort`): one of `low`, `medium`, `high`, `xhigh`, `max`.
- **SET-77** The sandbox shall take a run's model, where its agent's manifest says that it takes one (`takes`: `model`), from the role's settings per project group (`groupSettings.<group>.model`) as it is written there: the full id of a model as the group's agent's API lists it, not an alias.
- **SET-61** If the role's `effort` for a project group is not one of `low`, `medium`, `high`, `xhigh`, `max`, then the web UI server shall refuse to save it and run.sh shall refuse the run, naming the allowed levels.
- **SET-71** If the role's `model` for a project group is not 1 to 128 letters, digits, `.`, `_`, `:`, `/`, `[`, `]` or `-`, starting with a letter or a digit, then the web UI server shall refuse to save it and run.sh shall refuse the run, naming the setting.
- **SET-62** If a profile in `settings.json` still sets `model` or `effort`, then the sandbox shall ignore both, with no warning, no refusal and no change to the file.
- **SET-64** If the role's settings for a project group set `effort` while the group's agent takes no reasoning effort, or `model` while it takes no model (SET-57, SET-77), then the web UI server shall refuse to save them and run.sh shall refuse the run, naming the setting.

```json
// roles.json
{"coder": {"groupSettings": {"work": {"targetBranch": "main", "model": "some-model-5-5", "effort": "high"}}}}
```

### Plugin settings

- **SET-30** Where a plugin's manifest declares further settings, the sandbox shall take them from the plugin's own section and the settings form shall show them.

### Environment

- **SET-31** The sandbox shall take its configuration from its environment only through what the web UI sets when it starts `run.sh`, `SANDBOX_WEB_BIND`, `SANDBOX_WEB_NAME` and `SANDBOX_WEB_SUBDOMAINS`: no variable of its starter's names a file or a directory of its settings.

## Services

### Runs

- **SVC-76** While a run's process runs, it shall hold the run open on each service it opened it on, by a connection to that service that lasts as long as the process (the stream op `hold_run`, the driver's alone), and, where that connection ends, shall take hold of the run again, trying at least once every 1 s until the service answers.
- **SVC-78** If a service answers a run's process that takes hold of its run again (SVC-76) that the run is not open there, then the run's process shall warn the run's user, naming the service and saying that what it did for the run has ended, and go on with the run.
- **SVC-53** When a run's last session is deleted, by whatever driver (the web UI's delete, an orchestrator's `delete_session`, another driver), the driver interface shall delete the run for good (tell every service, SVC-36, of which the agent service has the agent's forget-run hooks run, AGS-12; remove the run's record), unless SVC-54, SVC-55 or SVC-56 keeps it.
- **SVC-54** Where the polling service's view of the project the run's record keeps lists an item that is not done (its `status` other than `done`: an open pull request) whose branch is the branch the run works on (SET-82), when the run's last session is deleted, the driver interface shall keep the run: keep its record, marked deleted, its agent's home copy with its conversation (AGS-06), its plugins' data (DATA-08) and whatever every service keeps of it, and tell no service that it is deleted for good.
- **SVC-55** If, when a run's last session is deleted, its record keeps a project and a branch and the polling service does not answer, its view of the project is not described yet (POLL-15) or that view says that a source's last call failed (POLL-39), then the driver interface shall keep the run as SVC-54 says: a view it cannot trust never counts as listing nothing.
- **SVC-56** While a run whose record names a run as its parent (SET-83) has a record on this machine (a session of it is listed, or it is kept, SVC-54), when the parent run's last session is deleted, the driver interface shall keep the parent run as SVC-54 says, deciding on the sessions it started first where they are deleted with it, so that an orchestrator run stays resumable while a run it started is.
- **SVC-57** When the driver interface's sweep of the kept runs (`sweep_deleted_runs`) runs, it shall, for each project that a kept run's record keeps, have the polling service refresh the project (POLL-17), and delete for good (as SVC-53 says) each kept run of that project on whose branch the refreshed view lists no item that is not done, unless SVC-58 or SVC-59 keeps it.
- **SVC-58** If the polling service does not answer the sweep's refresh of a project, answers it with the view not described yet (POLL-15) or still being composed (POLL-29), or the refreshed view says that a source's last call failed (POLL-39), then the sweep shall delete none of that project's kept runs and go on with the next project.
- **SVC-59** The sweep shall keep a kept run while a run whose record names it as its parent (SET-83) has a record (SVC-56), deciding on a run's children before the run, so that an orchestrator run whose last kept child the sweep deletes for good is deleted for good in the same sweep; a kept run whose record keeps no project (a project group's run started on no project) shall be deleted for good once none of its children keeps it.
- **SVC-60** If a kept run is resumed while the sweep runs, then the sweep shall not delete it for good: it shall look at the run's mark (SVC-66) right before it deletes the run.
- **SVC-66** When a kept run is resumed (a pull request's **Resume**, an orchestrator's `resume_session`, `run.sh --resume`), the sandbox shall resume it with its conversation, its agent's home copy and its plugins' data as kept, list its session again and clear its record's deleted mark.
- **SVC-70** If a run is resumed whose record says that the sweep is deleting it for good (the sweep marks the record so before it tells any service, SVC-57), then the sandbox shall, instead of resuming it as SVC-66 says, stop with an error message saying that the run is being deleted for good and cannot be resumed, and exit status 1, before the run's container starts, and leave the record as it is.
- **SVC-62** If `run.sh --sweep-runs` is run while another sweep runs, then run.sh shall say so, delete nothing and exit with status 0.
- **SVC-65** No driver and no service daemon shall delete a kept run for good other than by the sweep, and the sweep shall run in the sweep's container alone (SVC-63): deleting a session only keeps or deletes its own run (SVC-53..SVC-56), and the polling service, which calls no other service (SVC-01), deletes no run.
- **SVC-69** If the sandbox service does not answer (SVC-08) when the driver interface reads, changes or removes a run's record (SBX-17), then the driver interface shall fail what it was asked with that error message, and never take the run for one that has no record: no run shall be deleted for good (SVC-53) on a record that could not be read.

### Jobs

- **SVC-42** If a job runs longer than its timeout, then its executor shall kill it and every process it started, one that has left its parent, its process group and its session among them, and the service shall answer the call it ran for with the kind `timeout`.
- **SVC-44** The job executor shall run a run's job (a plugin's or the agent's code for a run) with the run's environment, which the driver hands the service with `open_run` (the environment of the run's starter, as the run has it), and a job without a run with the stack's executor's own (JOB-04), a polling job less every setting of the sandbox's (POLL-21), never with another run's.
- **JOB-01** The sandbox shall run every job (SVC-41) as a process of its own, in a session of its own, under a job executor: the jobs of a run under that run's executor, one for each run open on the sandbox service, and the jobs without a run under the stack's executor.
- **JOB-03** The stack's executor shall run as the container `jobs` of the stack (STK-30), with nothing of the user's home mounted, and be made anew, as STK-06 says, where its image, the environment file, its token or the certificates of STK-37 are others than when it was made.
- **JOB-04** The stack's executor shall take its environment from the environment file, and refuse to start without a sound one, as INST-90, INST-91 and INST-94 say.
- **JOB-05** Each job executor shall connect, at their addresses (SVC-71), to the services that have jobs for it (the stack's as `executor`; a run's as `executor@<run>`, once the run is open there), take the jobs each sends it on that connection, and send back what each job prints and how it ended, trying a service that does not answer again at least once every 1 s; it shall listen on no address itself.
- **JOB-08** When a job executor's connection to a service ends, the executor shall kill the jobs it took from that service with every process they started, but for the run's job (SBX-01) and the run's page servers (SBX-23): those it shall keep running and tell the service of when it is connected again.
- **JOB-09** If a service sends a job executor a job of a kind that the driver interface does not name, or does not give that service ([ARCHITECTURE.md](ARCHITECTURE.md#jobs-and-their-executors)'s table), or with arguments its kind does not take, then the executor shall start nothing and answer it with the kind `bad_request`, naming the kind.
- **JOB-11** When a run's job has ended, the run's executor shall send SIGTERM to every process the job started that still runs, and SIGKILL to each that runs 5 s later; a process that a hook forked shall end at once on a SIGTERM, SIGHUP or SIGINT, with 128 plus the signal's number as its exit status, but for one forked while the `on_exit` hooks run, which holds these signals back and ends with the SIGKILL.
- **JOB-13** If the sandbox service, having proven itself (SEC-97), refuses the `jobs` of a run's executor with the kind `refused` (SVC-31, JOB-14: it has taken the run's job as ended, JOB-12, or no longer keeps the run), then the executor shall connect to no service again, kill each job it still runs, the run's job without running its `on_exit` hooks, end every process these started as JOB-11 says, and exit with status 1 and an error message naming the run and giving the service's reason; anything else (no answer, a connection that ends, no proof or a wrong one, an error of another kind, a refusal by another service) it shall take as a service that is away, and go on as JOB-05 and JOB-08 say.

### A run's plan and what the user has entered

What the user has entered is kept by the sandbox, in the stack's volume (STK-21), and nothing of it in the user's home: the **settings**
(this machine's, the project groups', the projects', the roles') by the sandbox service, the **authentications** with their files by the
credentials service, the agents' **logins** by the agent service. These requirements call the settings and the authentications by the names of the
files they once were: `settings.json`, `roles.json`, `groups/<name>.json`, `projects/<name>.json` (a **project file**) and `auth.json`
(the **authentication file**). Each is a document of the service that keeps it: no path of the host leads to one.

The **stack's executor** is the job executor (JOB-01) of what runs without a run, one container of the stack (JOB-03). It has nothing of the user's mounted: a job
that needs a setting or an authentication asks the service that keeps it. What a run needs of them the sandbox puts together as the run starts: the run's **plan**.

- **USR-02** When a driver starts or resumes a run, it shall hand the sandbox service the run's arguments, the environment the run is started with and, where the run is known by the directory it is started in, that directory, and the sandbox service shall have the stack's executor work out from these, the settings and the run's record the run's configuration and its plan (the run's environment, its agent, its enabled plugins and the files of USR-03) and start the session with that plan, or refuse the start with the message of whatever stands in its way before there is a session; the job that works them out shall ask the services by its own environment (the addresses, the `HOME` with its token), never by the one the run is started with; the run's process and the run's job shall take the configuration from the plan alone.
- **USR-03** The run's plan shall hold, of what the user has entered, only the settings of the run's configuration and the entries of the authentication file that this configuration names (in a setting of its own or within a list), each with its files (AUTH-03) and, on the sandbox's own identity, the credential of USR-12, and, where the manifest of one of its enabled plugins asks for them (`"hostCertificates": true`), the host's certificates of STK-37, and shall give the run's job each file at a path in its own container.
- **USR-04** Each service shall ask the stack's executor, as a job (SVC-41), for what it needs of the settings or the authentications that another service keeps: whether a project is there, whether a document that a catalog was made from has changed or is gone, and an entry of the authentication file with its files and, on the sandbox's own identity, the credential of USR-12 where it is to mint with it.
- **USR-05** When a setting or an authentication that a service has asked about (USR-04) is saved, imported or removed, or an entry's token that the service was given is signed anew (AUTH-39), the stack's executor shall tell that service within 2 s, and whether it is gone, one that was saved again counting as changed also where it holds what it held before, and the service shall reuse nothing it derived from the earlier content for a request that comes after it was told.
- **USR-06** If the files of a run's plan hold more than 640 KiB together, then the driver interface shall stop the run's start with an error message naming the largest of them and its size, and exit status 1, starting no container.
- **USR-09** If a setting or an authentication that a service asks the stack's executor to watch (USR-05) is not, as the watch begins, as it was when what the service derived from it was read, then the stack's executor shall tell the service so as of a change (USR-05), so that no change between the two goes untold, nor one made while the stack's executor was not connected to the service.
- **USR-10** When a run's plan is worked out, the driver interface shall set `SANDBOX_HOST_NAME` in the plan's environment (USR-02) to the host's name as the environment file has it (INST-88), whatever the environment of the run's starter holds for it, and a plugin that labels something with the host (a VM of its own, say) shall take the host from that variable.
- **USR-12** Where a setting of the run's configuration names an entry on the sandbox's own identity (AUTH-38) to mint with, that is, a setting that has no `fills` (AUTH-19) or one whose `fills` names the entry's `credentialFile`, the run's plan shall hold as that `credentialFile` a Google credential of the type `external_account` that names the registered provider and, as the one file it takes its token from, the token signed for that entry (AUTH-39), which the plan shall hold beside it, at the place that the credential names in the run's executor's container; whoever asks for the entry by USR-04 shall be given both; for an entry that settings with other `fills` alone name (one whose service account is attached to something, say) nothing shall be signed.
- **USR-14** If a setting of the run's configuration names to mint with (USR-12) an entry of the type `gcp-service-account` whose `credentialFile` is not in place, and either no provider is registered (AUTH-38) or nothing is signed for the entry (AUTH-40), then the driver interface shall stop the run's start with an error message naming the authentication and the two ways to set it right in the web UI's menu General (register the sandbox with Google, upload a credential file for the entry), and exit status 1, starting no container; it shall look for no credential elsewhere: not in gcloud's directory, not where a variable names one, and not at an address of the host.
- **USR-15** If `HTTPS_PROXY`, `HTTP_PROXY` or `ALL_PROXY` (or its lower-case name) in the environment a run is started with names an address on the host's loopback (the host `localhost`, a name under `.localhost`, an address of 127.0.0.0/8 or `::1`), which no container reaches, then the driver interface shall stop the run's start with an error message naming the variable and the address and saying to have that proxy listen on an address of Docker's bridge too and to name it as `host.docker.internal` (NET-09), and exit status 1, starting no container.
- **USR-16** The run's container and the run's executor's container shall take `PATH`, `HOME`, the places of the sandbox's own code (`AGENT_DIR` among them), the services' addresses (SVC-71) and the variables that name certificates (STK-16) from their image, whatever the run's environment in its plan (USR-02) holds for them, and every other variable of the run from the plan, so that nothing on the run's host side finds a file of the user's or a token by the `HOME` of whoever started the run.
- **USR-18** If the environment a run is started with sets `SSL_CERT_FILE`, `SSL_CERT_DIR` or `REQUESTS_CA_BUNDLE`, then the driver interface shall warn the run's user, naming the variable and saying that the run's host side goes by the host's system store of certificates as `./install.sh` last found it (STK-16), and go on with the run.
- **USR-19** When a driver reads or saves a setting, it shall ask the sandbox service, and for an authentication or one of its files the credentials service; that service shall have the stack's executor check what is to be saved against what the manifests declare, keep it in one step, whole or not at all, and answer the driver with what is there or why it could not be saved; a save after which a document or a file would hold more than 640 KiB, counted in its own bytes, it shall refuse with the kind `too_large`.
