# The plugin interface

What a plugin is written against. A plugin is a directory under `plugins/` with a manifest, `plugin.json`, and what it does at each stage of a run:

| File | Where and when it runs |
|---|---|
| `plugin.py` | on the host, in the run's own executor: `register(api)` names its hooks (`on_start`, `after_host_stages`, `on_exit`), its part of the project's view (sources, actions, events), the tokens and timed credentials it gives, its page's commands and server |
| `install.sh` | in the image's build, as root |
| `root-init.sh`, `agent-init.sh` | sourced as the container boots, as root and then as the agent's user, with `warn`, `die` and the agent service's functions at hand |
| `index.tsx`, in its folder for the pages | its part of the web UI's pages |

[host/api.py](host/api.py) has all that a `plugin.py` may use, with an example of each at its head; [host/plugins.py](host/plugins.py) says which plugins run.

- **Plugins are independent**: none requires or names another. What one has for others goes through an interface: a token by its type (`run.token(TYPE)`), a value for the agent through the agent service, an operation by its name (`operations` in the manifest).
- **It is off until switched on**: by `plugins.<name>.enabled`, or, where its manifest says `"enabledBy": "settings"`, by a setting of its own that is set. `requiredAgent` limits it to one agent, `requiredEnv` names the settings it cannot do without, `priority` (default 50, lower first) gives its turn.
- **Its settings are declared in the manifest** (`settings`: `key`, `type`, `scope`, `env`, …): the settings forms are drawn from that and the files checked against it.
- What a hook raises, or `run.die(…)`, stops the run and names the plugin.

A manifest with `"ordinaryWord": true` says that the plugin's name is a word of the language too, one with `"builtOn": "drivers/<name>"` that it is built on that driver: the repository's own checks go by both.
