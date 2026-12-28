# Requirements of `src/services/plugin_data`

What `src/services/plugin_data` shall do. What holds of more than one component is in [the root's requirements](../../../../spec/REQUIREMENTS.md).

## Services

### The plugin data service

The plugin data service keeps what plugins keep on the host: the web UI's items they list (what
once was in `items.json` files of theirs) and their private state (known hosts, pid files, logs,
caches), each plugin's apart, scoped to a run or to the plugin.

- **DATA-01** The plugin data service shall keep a plugin's data as entries, each a key and its data, in one of two scopes: the plugin's entries for one run (`run`), or the plugin's own across runs and projects (`plugin`).
- **DATA-02** When a plugin's code puts an entry (`data.put(scope, key, data)`), the plugin data service shall keep `data` under `key` in that scope, replacing an entry of that key atomically, and answer once it is kept; and when it asks for an entry (`get`), the entries of a scope (`list`, optionally those whose key starts with a prefix) or the removal of an entry (`remove`), the plugin data service shall answer the entry's data, the keys, or remove it (a key it has no entry of: changing nothing).
- **DATA-03** When a plugin's code appends a line to an entry (`data.append(scope, key, line)`), the plugin data service shall add it at the entry's end, making the entry where it has none (a log).
- **DATA-05** The plugin data service shall let a run's plugin code (`plugin:<name>@<run>`) reach its plugin's entries of that run and its plugin's own, and a polling job of the plugin (`plugin:<name>`) its plugin's entries of every run and its plugin's own.
- **DATA-13** When a plugin's code asks for its runs (`data.runs()`), as a plugin of a run or without one, the plugin data service shall answer the id of each run it keeps an entry of that plugin of, each with whether the run is open there (SVC-34), and nothing of the entries.
- **DATA-06** If a key is not 1 to 200 letters, digits, `_`, `.`, `-` and `/`, starts with `.`, `-` or `/`, or holds `..` or `//`, then the plugin data service shall refuse the request with the kind `bad_request`, naming the key.
- **DATA-07** If a put or an append would make an entry larger than 16 MiB, then the plugin data service shall refuse it with the kind `too_large`, leaving the entry as it was.
- **DATA-08** The plugin data service shall keep a run's entries across the run's resumes and the service's restarts until the run is deleted for good (SVC-36), and the plugin's own until the plugin removes them.
- **DATA-09** Where a plugin lists a run's web UI items (PLG-23), it shall keep them as entries of the run in the plugin data service and read them back in its source, writing no `items.json` of its own.
- **DATA-10** Every plugin under `plugins/` shall keep what it keeps on the host (its web UI items, keys, known hosts, pid files, logs, caches) in the plugin data service, and write no file on the host itself (SVC-50), and take from the sandbox service what a container of its own works in (SBX-37).
