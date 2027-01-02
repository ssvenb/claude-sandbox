# Requirements of `src/interfaces/plugin`

What the plugin interface shall do. What holds of more than one component is in [the root's requirements](../../../../spec/REQUIREMENTS.md).

## Plugins

- **PLG-02** A plugin shall run where the settings of its scope (project, project group or role) have `enabled` as `true` in its section, and nowhere else.
- **PLG-12** Each plugin shall work whether or not any other plugin is enabled.
- **PLG-08** If a plugin's manifest names a feature of the agent that the run's agent does not have, then the run shall go on without the plugin and say so.
- **PLG-09** A run's image shall hold of the plugins only those that run.

## What a plugin declares

A plugin is its manifest, `plugin.json`, its host side, `plugin.py`, and the files that it brings into the agent's container.

- **PLG-72** A plugin's manifest shall declare its name, what it is for, its settings, the types of authentications that it takes, and the names of the actions, tokens, routes, sidecars and events that it has.
- **PLG-14** The plugin interface shall call the function `register(api)` of a plugin's `plugin.py` and take from what it registers alone: a function that declares what a run gets, the code of actions, tokens, sources and events, and nothing of what it does besides.
- **PLG-73** When a run starts, the plugin interface shall hand that function the run's settings of the plugin, the project, the role, the branches and whether the run is resumed, and take from its answer, as data, what the run gets of the plugin: sidecars, actions, tokens, routes, and, for the agent's container, packages, build commands, start commands, variables and a briefing.
- **PLG-74** If the answer names something that the manifest does not declare or has a form that the interface does not know, then the run shall be refused, naming the plugin and what is wrong.
- **PLG-22** If a plugin's code raises an exception as a run starts, then the run shall be refused with its message, naming the plugin; if it does so for a project's view, then the view shall go on without the plugin, with a note.
- **PLG-75** The files that a plugin has in its folder `container/` shall be in the agent's container at `/opt/plugins/<name>`, readable by everybody and writable by root alone, and each program in its folder `bin/` on the agent's PATH.
- **PLG-76** A plugin's action, token and source shall be handed the plugin's settings, what it was asked for with, and functions to ask for a token (PLG-33), to reach the plugin's entries (DATA-01), to start, end and look at its own sidecars (SBX-83) and to run a command in the run's agent container as the agent's user.
- **PLG-77** A plugin may have a part in the pages, in a folder of its own, which is built with them and shows what the plugin adds to a session or a setting.
