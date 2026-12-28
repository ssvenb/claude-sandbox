# Requirements of `src/interfaces/plugin`

What `src/interfaces/plugin` shall do. What holds of more than one component is in [the root's requirements](../../../../spec/REQUIREMENTS.md).

## Configuration

### Plugin access to configuration

- **CFG-14** The sandbox shall give a plugin's host stage and its sources and actions its own section of the configuration they run in (`.plugins["<this plugin>"]`, the files of every layer laid side by side) through `plugin_config` (`run.config`, `view.config`), taking a jq filter relative to that section and a fallback, and giving any JSON value.
- **CFG-15** If the file, the section or the key is missing, then `plugin_config` shall return the given fallback.

```python
routes = run.config(".routes", [])
some = run.config(".someKey", "")
```

## Settings

### Environment

- **SET-33** Plugins that publish what a session serves shall default to the host name in `SANDBOX_WEB_NAME`.

## Plugins

### Enabling plugins

- **PLG-01** The sandbox shall ship all plugins in the image, and run none that the run's configuration neither switches on (PLG-02) nor, for a settings-enabled plugin, enables by its settings (PLG-04).
- **PLG-02** Where a plugin has a switch, the sandbox shall run that plugin when the run's configuration switches it on via `.plugins["<name>"].enabled` in the file of the plugin's scope (its manifest's `scope`: the project file for most, or the project group's or the role's), taking `true`, `1`, `yes` or `on` as on and `false`, `0`, `no`, `off`, `null` or `""` as off, unless PLG-08 skips it.
- **PLG-03** If a plugin with a switch has a `.plugins["<name>"].enabled` other than `null`, `""`, `true`, `false`, `1`, `yes`, `on`, `0`, `no` or `off`, then the sandbox shall abort the run, naming the value, whatever agent runs.
- **PLG-04** Where a plugin is enabled by its settings (`"enabledBy": "settings"`), the sandbox shall run it, without a switch, once the run's configuration (the project's file, its group's, its role's) gives any of its settings a value other than an empty one (`null`, `""` or only blanks, `[]`, `{}`), a list of token entries counting only in the configuration it is for, unless PLG-08 skips it or PLG-43 aborts the run.
- **PLG-43** If the run's configuration gives a settings-enabled plugin a `.plugins["<name>"].enabled` other than `null` or `""`, then the sandbox shall abort the run, saying that the plugin has no switch and runs once any of its settings is set.
- **PLG-06** When a form leaves a switch of a settings-enabled plugin at its default, the sandbox shall leave it unset, so that with none of its switches on the plugin stays off.
- **PLG-07** The project's form shall show a settings-enabled plugin only where it has settings to make there.
- **PLG-08** If a plugin that the run's configuration switches on (PLG-02) or enables by its settings (PLG-04) has a `requiredAgent` that is neither the running agent's name nor one of the `features` that its manifest declares, then the sandbox shall skip that plugin, without an error.
- **PLG-13** If a plugin is skipped for its `requiredAgent`, then the sandbox shall keep its settings in the file for when that agent runs again.
- **PLG-09** The sandbox shall install into the image only the plugins that run, so that a plugin's dependencies stay out of the image where it does not run.
- **PLG-10** When the set of enabled plugins changes, the next `./run.sh` shall rebuild the affected image layers.
- **PLG-11** While all plugins are disabled, or none is shipped, the sandbox shall start the agent plain, in an empty `/workspace` with no GitHub access.
- **PLG-12** Each plugin shall work whether or not any other plugin is enabled.

### The plugin interface

A plugin's host side is Python: its `plugin.py`, whose `register(api)` declares what the plugin does
on the host (its host hooks, its sources and actions for the project's view). Its container side
stays shell (`install.sh`, `root-init.sh`, `agent-init.sh`). See
[ARCHITECTURE.md](ARCHITECTURE.md#pluginpy--registerapi).

- **PLG-14** Where a plugin has a `plugin.py`, the sandbox shall call its `register(api)` and take the plugin's host hooks, sources, events functions, actions, map filters and declarations from what `register` registered alone.
- **PLG-16** If a plugin's `register(api)` raises an exception while a run starts, then the sandbox shall stop the run with an error message naming the plugin and the exception's message.
- **PLG-17** If a plugin's `register(api)` raises an exception while the polling service makes a project's catalog, then the polling service shall leave that plugin's sources, events functions, actions, filters and declarations out of the project's view, with a note naming the plugin and the exception's message, and show the other plugins' parts.
- **PLG-18** The sandbox shall run every enabled plugin's host stage (its `plugin.py`'s `on_start` hooks) in priority order (lower first, ties by name).
- **PLG-19** When every host stage is done, the sandbox shall run the functions registered with `after_host_stages` (by a `plugin.py` or an agent's `agent.py`) in the order they were registered, before the image is built.
- **PLG-20** When the run's container is gone, the sandbox shall run the functions registered with `on_exit`, whether the run ended, failed or was interrupted, each once and in the process of the run's job alone, never in one that a hook forked.

  Note: every `on_exit` hook, a `plugin.py`'s or an `agent.py`'s, runs in the run's job (SBX-01), the one
  process the run's executor runs the run's hooks in: there is no bash stage beside it. They run when the run
  ends, fails or is interrupted (SIGINT, SIGTERM, SIGHUP; PLG-41, PLG-42), and also when the run's process is
  killed with SIGKILL, which the sandbox service notices within 10 s (SVC-34, SBX-04). They do not run when the
  run's job itself is killed (SBX-05, JOB-13, or by hand): then the run's container may keep running (the Docker client
  only detaches) until the session is stopped (the session daemon removes it) or it is removed by hand. An exit
  hook is therefore best-effort: a plugin or agent shall leave only bounded or self-expiring leftovers where it
  does not run (a service that expires by itself, a process that ends once its run is open no more).
- **PLG-41** When the run's process receives SIGHUP, SIGINT or SIGTERM, the sandbox shall start running the `on_exit` hooks in the run's job (SBX-04) within 5 s, whatever the job was doing (a hook, a pass to the run's spec, the wait for the container): no signal waits for an unfinished step.
- **PLG-42** When the run's last `on_exit` hook after a SIGHUP, SIGINT or SIGTERM has returned, the sandbox shall end the run's job and the run's process within 5 s.
- **PLG-21** The sandbox shall give a `plugin.py`'s host hooks the host stage's helpers (`pass_env`, `pass_value`, `pass_volume`, `pass_files`, `pass_feature`, `pass_build_arg`, `pass_data_dir`, `plugin_volume`, `start_process`, `sibling_pass`, `plugin_siblings`, `plugin_spec`, `workspace_mirror`, `runtime`, `register_container`, `put_credential`, `remove_credential`, `credential_proxy_serve`, `delegation_serve`, `agent_auth_provide`, `plugin_config`, `die`), each with the effect [ARCHITECTURE.md](ARCHITECTURE.md#pluginpy--registerapi) gives it, and no `pass_mount` and no `pass_port` (SBX-08), no `register_credential` and no `credentials_dir`: a plugin puts and removes its credentials through the credentials service (CRED-02, CRED-03), or declares a timed one (PLG-52).
- **PLG-52** The sandbox shall let a `plugin.py`'s or an agent's `agent.py`'s `register(api)` declare a timed credential (`api.credential(name, interval, mint, timeout)`), whose `mint(run)` the credentials service runs as a job for each run (CRED-06).
- **PLG-53** The sandbox shall give a `plugin.py`'s host hooks (`run.data`) and its sources and actions (`view.data`) the plugin data service's helpers `put`, `get`, `list`, `remove`, `append` and `runs` (DATA-02, DATA-03, DATA-13), each for the plugin's own entries alone.
- **PLG-70** When a plugin's or the agent's host hook calls `run.pass_files(container_dir, files)`, with `files` a map of names (as CRED-04 says of a credential's) to texts or bytes, at most 640 KiB together, the sandbox shall mount them in the run's container, read-only, as files of those names in `container_dir`, and `sibling_pass` shall do so in the containers beside it.
- **PLG-71** When a plugin's or the agent's host hook calls `run.pass_volume(volume, container_dir, read_only)`, `volume` one a service handed it (its home copy, AGS-02; the run's mirror, MIR-08; a volume of its own, SBX-37), the sandbox shall mount it at `container_dir` in the run's container; if it was handed no such volume, then the hook shall stop with an error message naming it.
- **PLG-22** If a `plugin.py`'s host hook raises an exception or calls `die`, then the sandbox shall stop the run with an error message naming the plugin and the exception's message or what `die` was given.
- **PLG-23** A plugin's source (`api.source(name, seconds, fn)`) shall give its part of the project's view: sections of items, run items, session items, live items, the repo's branches or why they could not be listed, and notes, and its own plugin's status command (`on_status`), by that plugin's name alone, each with the meaning [ARCHITECTURE.md](ARCHITECTURE.md#the-projects-view) gives it, and beside them any other keys, and items with any other fields, which the polling service keeps in the view as the source returned them, without a note, and of which each client (the dashboard, an events function, a driver) takes the fields it needs and leaves the rest.
- **PLG-24** If a source's interval is not a whole number of seconds from 2 to 3600, then the plugin's `register(api)` shall raise an exception naming the plugin and the source (PLG-16, PLG-17).
- **PLG-25** Where a source declares a timeout, the sandbox shall give each of its calls that long; otherwise 30 s.
- **PLG-26** If a source's timeout is not a whole number of seconds from 1 to 120, then the plugin's `register(api)` shall raise an exception naming the plugin and the source (PLG-16, PLG-17).
- **PLG-27** When the web UI's user agrees to tidy up an item with its `on_delete`, by picking its option in the delete dialog or answering **Yes** to its notice, the sandbox shall run the action the listing plugin registered under that name (`api.action(name, fn)`) with the item's argument, as data.
- **PLG-66** The sandbox shall let a plugin's item `on_delete` name either an option label (`option`), which the delete dialog shows as an option of its own, or a question alone (`ask`), which the web UI asks in a notice of its own.
- **PLG-28** If an action raises an exception or says it failed, then the web UI shall show its message with the item it was for.
- **PLG-30** The sandbox shall apply a plugin's map filter (`api.map(jq filter)`) to every item of the plugins of a lower priority.
- **PLG-31** The polling service shall apply the map filters in plugin priority order each time it composes a project's view, over its sources' last results.
- **PLG-67** The sandbox shall give a plugin's `register(api)` no tie filter (`api.tie`): which run works on a branch is the run's record's to say (SET-82), where the web UI looks a pull request's run up.
- **PLG-51** If a plugin's map filter fails or runs longer than 5 s, then the polling service shall leave the items it would have changed as they were, with a note in the view naming the plugin.
- **PLG-68** The sandbox shall take from a plugin's manifest (`plugin.json`) the operations the plugin provides (`operations`: each one's name, the fields it takes, and the fields it answers with their types) and the event names each of its events sources emits (`events`: for each source the plugin attaches an events function to, the list of its event names), and from no other place.
- **PLG-69** The sandbox shall let a plugin's `register(api)` attach an events function to a source of its own (`api.events(source, fn)`, with no interval of its own), which the polling service calls each time that source answers (POLL-40) as `fn(previous, current)`, with the source's previous result (POLL-41) and its new one, and which returns a list of events, each `{name, branch, fields}`: `name` the event's name, `branch` the branch of the project's repo it is about (both non-empty strings), and `fields` an object of the event's values.
- **PLG-40** If a plugin declares a status command with `api.on_status` and a source of it returns one too, then the polling service shall keep the declared one and leave the source's out of the view, with a note naming the plugin and the source.

#### The token interface

- **PLG-33** The sandbox shall let a plugin provide tokens of an authentication type (`api.provide_token`) and another plugin ask for one (`token`), for a run or for a configuration without a role, without either naming the other.
- **PLG-34** The sandbox shall answer a request for a token only from a provider enabled in the configuration the request is made in: the run's, or the project's without a role (POLL-04).
- **PLG-35** If no plugin enabled in the configuration provides tokens of the type asked for, then the token interface shall answer that there is none, with the reason, failing neither the run nor the project's view.
- **PLG-36** If a provider fails to mint a token asked for, then the token interface shall answer that it failed, with the provider's first line of complaint as the reason.

#### The provider interface

- **PLG-55** The sandbox shall declare no operation itself, the forge operations among them: an operation's name, what it takes and what it answers are those the manifest of a plugin that provides it declares (PLG-68).
- **PLG-56** The sandbox shall let a plugin's `register(api)` provide an operation its manifest declares (`api.provide(name, fn)`, which registers `fn` as the plugin's action of that name) and the driver ask for it on a project (`views.provided(project, name, arg)`), without either naming the other.
- **PLG-57** If a plugin's `register(api)` provides an operation (`api.provide`) its manifest's `operations` does not declare, or attaches an events function (`api.events`) to a source its manifest's `events` does not declare or that the plugin does not register, then `register(api)` shall raise an exception naming the plugin and the operation or the source (PLG-16, PLG-17).
- **PLG-58** When the driver asks for an operation on a project (`views.provided`), the driver interface shall have the polling service run, as an action (POLL-18), the function of the one plugin enabled for the project (its configuration without a role, POLL-04) that provides it, with the argument as data, and answer the declared fields of its answer.
- **PLG-59** If no plugin enabled for the project provides the operation asked for, then `views.provided` shall answer that none provides it, running nothing.
- **PLG-60** If more than one plugin enabled for the project provides the operation asked for, then `views.provided` shall answer with a configuration error naming the operation and each of those plugins, running none of them.
- **PLG-61** If a provider's answer lacks a field its plugin's manifest declares for the operation (PLG-68), or has one of another type, then `views.provided` shall answer that the provider failed, naming the plugin, the operation and the field.
- **PLG-62** If a provider raises an exception, says it failed, or is killed at its timeout (POLL-11), then `views.provided` shall answer that it failed, with the provider's message.
- **PLG-64** Where a plugin provides `forge.merge`, the plugin shall merge the pull request `number` names into `base` alone, and fail the operation, merging nothing, where that pull request's base is not `base`.
- **PLG-65** Where a plugin provides `forge.create-branch`, the plugin shall create no branch but `name`, at the head commit of the repo's default branch, and move, reset or delete no branch.

#### No bash host side

A plugin's host side is its `plugin.py` alone: the sandbox runs no plugin's `host.sh` or `web.sh`.

- **PLG-37** Every plugin under `plugins/` shall have its host side in its `plugin.py` alone: none shall have a `host.sh` or a `web.sh`.
- **PLG-39** If a plugin enabled for a run has a `host.sh` or a `web.sh`, then the sandbox shall stop the run with an error message naming the file and saying that a plugin's host side is its `plugin.py`.
- **PLG-50** If a plugin enabled for a project has a `host.sh` or a `web.sh`, then the polling service's catalog of the project shall fail, naming the file and saying that a plugin's host side is its `plugin.py` (POLL-26, POLL-30).
