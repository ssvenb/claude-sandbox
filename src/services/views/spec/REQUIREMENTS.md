# Requirements of `src/services/views`

What the views service shall do. What holds of more than one component is in [the root's requirements](../../../../spec/REQUIREMENTS.md).

## Views

A plugin declares **sources**: functions that answer a part of a project's view (items, branches, notes), each at its interval.

- **POLL-06** While a driver watches a project, the views service shall call each of its sources at the source's interval, one from 2 s to 3600 s, and while nobody does, none.
- **POLL-09** The views service shall run one call of a source at a time, in a process that it keeps for the source while the project is watched.
- **POLL-04** The views service shall call the sources of the plugins that the project's settings enable without a role, with tokens of that configuration.
- **POLL-05** When the settings of a project, its project group or this machine have changed, the views service shall go by the new ones from the next call on.
- **POLL-13** The views service shall put a project's view together from the last answer of each source, in the order of the plugins' priority, and say of each source whether its last call succeeded and when.
- **POLL-12** If a call of a source fails or takes longer than its time, then the views service shall keep the source's last answer in the view with a note naming the plugin and why.
- **POLL-16** When a driver watches a project, the views service shall answer with the view as it is and then with the view each time that it changes.
- **POLL-17** When a driver asks for a refresh of a project or of one plugin's sources, the views service shall call them at once and answer with the view once they have answered.
- **POLL-20** The views service shall keep the views in its memory alone.
- **PLG-23** An item of a source shall have a `title` and a `url` and may have a `status`, a `branch`, a `run`, an `icon`, a `note`, the actions that the user can ask for on it, and a `start`: the role and the first message of a run that is started from it.

## Events

- **POLL-40** When a source that declares events has answered twice, the views service shall have the plugin's code compare the two answers and send each event that it gives, `{name, branch, fields}`, once to every driver that watches the project.
- **POLL-41** The views service shall send no event for the first answer that it has of a source after it started.
- **POLL-42** If the plugin's code gives an event that its manifest does not declare, then the views service shall leave it out and log that.

## What plugins keep

- **DATA-01** The views service shall keep for a plugin entries of its own, each a key and a text or JSON value of at most 1 MiB, for a run or for the plugin as a whole.
- **DATA-05** A plugin's code for a run shall reach its plugin's entries of that run and of the plugin as a whole, its sources the entries of every run of the project, and no code another plugin's.
- **DATA-02** When an entry is put with the version that was read, and it has changed since, then the views service shall answer `conflict` and keep it as it is.
- **DATA-08** The views service shall keep a run's entries until the run is deleted for good.
