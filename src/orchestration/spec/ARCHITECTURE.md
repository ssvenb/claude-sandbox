# Architecture of `src/orchestration`

What it must do: [REQUIREMENTS.md](REQUIREMENTS.md), [SECURITY.md](SECURITY.md). How the components stand together: [the root's](../../../spec/ARCHITECTURE.md#layers).

## The runtime port

RTM-01 to RTM-20, `host/runtime.py`:

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart TB
  svc["services"] --> port["runtime.py, the port:<br/>terms, checks, error kinds"]
  port --> ad["docker.py, its Docker adapter"]
  ad -- "broker.sock" --> broker["Docker broker"]
  ad -- "without a broker (RTM-02)" --> own["your own docker,<br/>unix socket alone"]
  broker --> docker[("Docker")]
  own --> docker
```

| Term | Means |
|---|---|
| workload | one program with its own root file system, started from an image; known by its `name`, its `id` the backend's own |
| network | a named group of workloads that reach each other by name |
| volume | named storage that outlives a workload |
| secret | named values that a workload reads as files |

| Operation | Takes → answers | On Docker (the broker) | On Kubernetes, later |
|---|---|---|---|
| `workload.run` | a workload → its name, once it is started | `sandbox.create`, `sandbox.start` | create a pod |
| `workload.attach` | name, `start` (`{out, err}`: for each output how many of its first bytes to leave out, a whole number from 0 on, by default 0) → a stream both ways: `{"out": <bytes>}` and `{"err": <bytes>}`, each output [from its own count on](#what-an-attachment-gives), last `{"exit": <status>}`; to it `{"in": <bytes>}`, `{"size": [rows, columns]}`, `{"signal": <number>}`; [no end of input](#no-end-of-input). The workload does not notice an attachment's end (RTM-16) | `sandbox.attach` | attach, and the log for what came before, joined by each output's count |
| `workload.watch` | `labels` → a stream: first the list of the workloads there are, each as `workload.inspect` answers it, then `{"started": <workload>}`, `{"ended": <workload>}` (its `exit` the status) and `{"removed": <name>}` (RTM-15) | `sandbox.watch` | watch |
| `workload.exec` | name, `command` (a list: the whole argv), `user`, `workdir`, `input` → `{exit, stdout, stderr}` | `sandbox.exec` | exec, `user` and `workdir` set by a wrapping command |
| `workload.list`, `workload.inspect` | `labels`, or a name → a list of workloads, or the one: each exactly `{id, name, image, state, exit, started, labels, networks, mounts}`; `exit` the status once it has ended, else none; `state` one of `waiting`, `running`, `ended`, `networks` `{<network>: <address>}` | `sandbox.list`, `sandbox.inspect` | list, get |
| `workload.log` | name, `tail` → its output, a text | `sandbox.logs` | log |
| `workload.remove` | name; ended first where it runs → `true`, or `false` where there was none | `sandbox.remove` | delete |
| `image.build` | `name`, `context` (a context directory) or `recipe` (a recipe's text: a Dockerfile), `args`, `labels`, `newest_bases` → `{exit, output}`, also when the build fails | `image.build` | a builder and a registry |
| `image.list`, `image.remove` | `name` or `built`; `ids` → a list of `{id, names, labels, created}`; `{removed, kept}` (RTM-20): `removed` the list of the ids removed, `kept` a list of `{id, reason}`, `id` as the caller gave it and `reason` a text, the backend's own message where it refused the removal | `image.list`, `image.remove` | the registry |
| `network.create` | `name`, `labels`, `outbound` → nothing; one of that name and kind that is there already is kept, one of another kind an error | `network.create` | a NetworkPolicy that lets in the pods with the network's label alone, and out only where `outbound`; names through a headless Service |
| `network.connect`, `network.disconnect` | `network`, `name`, and to connect `aliases` → nothing | the same, the workload as `id` | the network's label on the pod, or off it |
| `network.list`, `network.remove` | `labels` → `[{name, labels, outbound, members}]`; `name` → `true` or `false` | the same | list, delete |
| `volume.create`, `volume.list`, `volume.remove` | `name`, `labels` → nothing, one that is there kept as it is; `labels` → `[{name, labels}]`; `name` → `true` or `false` | the adapter's own: a directory ([below](#volumes-and-secrets-on-docker)); what another uid wrote is removed by [a throwaway container](#removing-a-volume) | a PersistentVolumeClaim |
| `volume.path` | `name` → where the calling process sees it | the directory | where the caller's own pod mounts it |
| `secret.put`, `secret.remove` | `name`, `key`, `data` (bytes, at most 640 KiB); `name`, and `key` or none for all of it | the adapter's own: a file | a Secret, patched |
| `runtime.info` | → `{nested_containers, tun, kvm}`: `true` or `false`, `kvm` the ID of the device's group or `false` (RTM-05) | `host.info` | the cluster's runtime classes and device plugins |

| A workload's field | Means | On Docker |
|---|---|---|
| `name`, `labels`, `image` | what it is called, whose it is, what it starts from (an image's name or id) | the same |
| `command`, `args` | the program in place of the image's own, a string (one program; `workload.exec`'s `command` is a list, the whole argv); its arguments, a list | `entrypoint`, `command` |
| `env` | its environment, every value a secret (SEC-92) | `env`, in the API's body |
| `user`, `workdir` | whom it runs as (always a string: a name, a uid or `uid:gid`), where it starts | the same |
| `mounts` | a list of `{source, target, readonly}`; `source` is `{volume, path?}` (whole, or a path in it, RTM-12) or `{secret, keys?}`, always read-only | `mounts` |
| `features` | more than a plain workload has, a list of names: `tun`, `net_admin`, `kvm`, `nested_containers` (container engines of its own inside) | `tun`, `net_admin`, `kvm`, `sysbox` |
| `networks` | the networks it is on from its start, a list of `{name, aliases}`; none: it reaches nothing and nobody reaches it. There is no field `network` | `networks` |
| `terminal`, `input` | it has a terminal; its input stays open for the caller | `tty`, `interactive`; the input outlasts an attachment (`StdinOnce` false) |
| `unprivileged` | no capability, and no way to gain one | `drop_capabilities` |
| `reaper` | an init process as its PID 1 (AGT-89) | `init` |
| `cleanup` | gone by itself once it has ended; without it, kept with its exit status and output until it is removed (RTM-17) | `remove` |
| `host_services` | the host's own services answer at `host.docker.internal` | `host_gateway` |

| Use | |
|---|---|
| `Runtime(env)` | the port over the backend that RTM-02 chooses |
| `.ask(op, args)` | one operation; fails with `refused`, `not_found` or `failed` (RTM-04) |
| a stream's answer | iterated, ended by `.close()` from any thread; an attachment's has `.send({…})` |
| `Runtime.over(backend, env)` | for the contract test alone (RTM-18) |

| A service without the broker's socket | |
|---|---|
| agent, credentials | volumes and secrets alone, as files of the directories they have mounted; anything else is `failed` |
| what another uid wrote in a home copy | left to the sandbox service, which is told next (AGS-05, SBX-47) |
| a mount of another service's secret | handed on unseen; the broker refuses one that is missing (CRED-01) |

<a id="what-an-attachment-gives"></a>
### What an attachment gives

RTM-16:

| | |
|---|---|
| `start` | `{out?, err?}`, each a whole number from 0, 0 where left out; anything else is `refused`. A terminal has `out` alone |
| A client's count | its `start` plus the length of every piece it got since; it attaches again with that |
| Order | within an output as printed, each byte once; between the two none is promised |
| Output without a newline | within 5 s; held back only by a backend that was itself restarted, until [the next newline](../../broker/spec/ARCHITECTURE.md#an-attachment-on-docker) |
| A count beyond what is kept | no error: goes on once it is passed |

<a id="no-end-of-input"></a>
### No end of input

`workload.attach` has no `eof`:

| Needs | Does |
|---|---|
| a program that reads its input to the end | `workload.exec` with `input`, which ends after it |
| a program that is to read nothing | starts it without `input`: it finds the end at once |
| to end a program on a terminal's input | sends the terminal's end-of-file character (`{"in": b"\x04"}`) |
| to end a workload that runs | an agreed last line, `{"signal": …}` or `workload.remove` |

<a id="volumes-and-secrets-on-docker"></a>
### Volumes and secrets on Docker

Directories of the stack's volume (RTM-13):

| Name | Is | Place |
|---|---|---|
| volume `home/<agent>/<RUN_ID>` | a run's copy of the agent's home (agent service) | `~/.local/state/claude-sandbox/agent/homes/<agent>/<RUN_ID>` |
| volume `workspace/<RUN_ID>` | a run's mirror (sandbox service) | `~/.agent-workspaces/<repo>-<date>-<RUN_ID>`, [found by its end](#a-mirrors-place) |
| volume `data/<project>` | a project's data (sandbox service) | `~/.local/share/claude-sandbox/data/<project>` |
| volume `plugin/<plugin>/<RUN_ID>/<name>` | a plugin's own (sandbox service, SBX-37) | `~/.local/share/claude-sandbox/plugins/<plugin>/<RUN_ID>/<name>` |
| secret `<service>/<name>` | a run's credentials (credentials service); tokens, plans and `pass_files` (sandbox service) | `~/.local/state/claude-sandbox/<the service's directory>/secrets/<name>/<key>`, 0600 in 0700, put by a rename; a run's credentials where they were, `credentials/runs/<run>/credentials/` |

| | |
|---|---|
| A volume's labels | `~/.local/state/claude-sandbox/volumes/<name>.json`, a `/` of the name as `+`; without that file none |
| `volume.list` without `labels` | every directory at these places |
| A mount of a secret | the directory, so that a later value shows (RTM-14) |

<a id="a-mirrors-place"></a>
**A mirror's place**, from the labels `claude-sandbox.repo` and `claude-sandbox.date`:

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart LR
  c["volume.create<br/>workspace/&lt;RUN_ID&gt;"] --> q{"a directory that<br/>ends in -&lt;RUN_ID&gt;?"}
  q -- "yes" --> take["that one, the first by name"]
  q -- "no" --> make["&lt;repo&gt;-&lt;date&gt;-&lt;RUN_ID&gt;;<br/>left out: repo and today (UTC)"]
```

<a id="removing-a-volume"></a>
**Removing a volume**:

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart LR
  a["remove it as the user"] --> q{"anything left?"}
  q -- "no" --> done["done"]
  q -- "yes" --> t["throwaway container: root, no network,<br/>the newest image the run built, 50 s"]
  t --> q2{"anything left?"}
  q2 -- "no" --> done2["done"]
  q2 -- "yes" --> f["failed, naming the directory<br/>(MIR-05, MIR-10)"]
```

<a id="not-neutral-yet"></a>
### Not neutral yet

| Term | Why | Goes |
|---|---|---|
| `volume.path` | a service writes files into a volume it has mounted itself; the port does not carry them | open: right wherever the service's container mounts the volume |
| `host_services` | the name `host.docker.internal` is Docker's, and what runs in a sandbox uses it | open: no stage removes it |
| `image.build` | it builds where the workloads run, and an image is found there by name or id, with no registry between; its `context` is a directory as the calling process sees it (RTM-19) | with the second backend |

## The storage port

STO-01 to STO-14, `host/storage.py`:

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart LR
  svc["a service, its own<br/>namespace alone"] --> port["storage.py, the port:<br/>terms, checks, limits, error kinds"]
  port --> files["src/storage/files.py,<br/>in the same process"]
  files --> vol[("the stack's volume, at<br/>$HOME/.local/state/claude-sandbox")]
```

| Term | Means | In a database, later | In an object store, later |
|---|---|---|---|
| **namespace** | everything one service keeps; no operation reaches another's | a schema, with credentials of its own | a bucket or a prefix, with credentials of its own |
| **collection** | a service's items of one kind and one shape | a table | a prefix |
| **key** | what names an item in its collection: 1 to 4 parts, each a text; every key of a collection has the same number | the primary key's columns | the rest of the object's name |
| **record** | one JSON value, read and replaced whole | a row | an object |
| **log** | a sequence of bytes that grows at its end; a **position** is a count of bytes from its start | rows of chunks | numbered objects and a list of them |
| **blob** | bytes, read and replaced whole | a large object | an object |
| **version** | an opaque text that stands for a record's value as it was read | a column | the entity tag |

| Operation | Takes → answers |
|---|---|
| `record.get` | collection, key → `{value, version}`, or none |
| `record.put` | collection, key, `value`, `expect` (optional: a version, or that there is no such record yet) → its new version |
| `record.remove` | collection, key, `expect` (optional) → `true`, or `false` where there was none |
| `record.list` | collection, `under` (optional: the first parts of a key) → each such record, in the order of their keys: `{key, value, version}`, or `{key, error}` for one that cannot be read |
| `log.append` | collection, key, `data`, `limit` (optional: the most bytes the log may then hold) → the position after it; the log is made where there is none |
| `log.read` | collection, key, `start` (a position; negative: that many bytes before the end; by default 0), `most` (optional) → `{start, data, end}`, `end` the log's end as it was read, or none |
| `log.put` | collection, key, `data` → the position after it: the log replaced by one that holds `data` |
| `log.list`, `log.remove` | collection, `under` → the keys, in their order; collection, key → `true` or `false` |
| `blob.put`, `blob.get`, `blob.remove` | collection, key, `data` → nothing; → the bytes, or none; → `true` or `false` |

| Field | |
|---|---|
| a part of a key | 1 to 200 letters, digits, `_`, `.`, `-`, `/`; starts with none of `.`, `-`, `/`; no `..`, no `//` |
| `key`, `under` | lists of texts; `under` the first parts of a key, or left out |
| `data` | bytes |
| `expect` | a version; `None`: no such record yet; left out: no condition |

| Use | |
|---|---|
| `Storage(service, collections, env=None)` | opens a namespace; `collections` is `{name: (shape, parts)}`, the shape `"record"`, `"log"` or `"blob"` |
| `.ask(op, args)` | one operation; fails with a `kind` and a `message` |
| `Storage.over(backend, service, collections, env=None)` | for the contract test alone (STO-13) |

**What the port guarantees** (STO-13):

| | |
|---|---|
| Seen at once | what an operation has answered, every later operation of any process sees |
| Replaced whole (STO-05) | a reader finds a record, a blob or a replaced log as one writer left it, the one before or the new one: never a mixture, a part, or nothing in between |
| No lost change (STO-06) | a `record.put` or `record.remove` with `expect` takes effect only where the record's version is still that one; of two that expect the same version and put different values, one takes effect and the other is told `conflict` |
| In order (STO-07) | appends to a log follow one another in the order they were answered, each whole, never one inside another, from however many processes |
| A log read while it grows (STO-08) | an unbroken run of bytes from `start`, everything answered before the read among them; its end may be an append not answered yet, or the beginning of one |
| A process killed (STO-09) | what was answered stays; the operation it was in took effect or did not, and a cut append may have left its beginning |
| Limits (STO-10) | a record's JSON text and one append or `log.put`: 16 MiB; a blob: 1 GiB; a log: its `limit`, else none |
| Errors | `refused` (not in the vocabulary, STO-04), `conflict`, `too_large`, `failed` (the backend could not, or what is kept cannot be read, STO-11): kinds of the service interface's too. An operation that fails leaves the item as it was. A message names the item by its collection and key, and may name a file or a directory by its name or path (a directory that is a link or not the user's own, always: SEC-94), never a content (SEC-95) |

| Not promised | |
|---|---|
| | an operation over two items; news of a change; the last writes before a power cut |

### What each service keeps

STO-12. A collection not listed lies at `<the service's directory>/<collection>/<key's parts>`; a `/` in a part is a `+` in a file's name.

| Service | Collection (its key) | Shape | Holds | File, under `$HOME/.local/state/claude-sandbox/` |
|---|---|---|---|---|
| each but poll | `runs` (run) | record | an open run: its environment and arguments, and what the service keeps of it (sandbox: its spec and how far its job is; agent: what plugins and agent said; credentials: owners and deadlines; credproxy: its route sets; delegation: with which limits it takes the run's requests) | `<dir>/runs/<run>/run.json` |
| sandbox | `sessions` (session) | record | who a session is | `sessions/<session>/meta.json` |
| | `conversations` (session) | blob | what is known of it, a chat's conversation folded: replaced whole | `sessions/<session>/state.json` |
| | `output` (session) | log | what its process printed; the daemon appends what the holder sends (SBX-27) | `sessions/<session>/out` |
| | `exits` (session) | record | how the process its holder started ended, as the holder said it | `sessions/<session>/exit` |
| | `tied` (run) | record | the containers tied to a run's session | `sessions/runs/<run>/tied.json` |
| | `undelivered` (run) | blob | the prompts that the run's chats ended without, by chat, once the run was resumed in a terminal, until its next chat shows them (SBX-52) | `sessions/undelivered/<run>` |
| | `run-records` (RUN_ID) | record | a run's record, for the driver interface (SBX-17) | `runs/<RUN_ID>.json` |
| | `settings` (`system`, `roles`, `group/<name>`, `project/<name>`; `group-b64/…`, `project-b64/…` for a name that no key can hold, in base64) | record | what the user has entered but the authentications (CFG-29) | `sessions/settings/<key>` |
| | `containers` (session, container) | log | the end of the log of a run's own container that is gone (SBX-60) | `sessions/<session>/<container>.log` |
| | `offers` (`offers`) | record | what each project's agent last offered, for the web UI (SBX-17); not taken over from its place before stage 4, being remembered anew with each chat | `sessions/offers.json` |
| | `built-images` (the image's ID, its hexadecimal digits) | record | an image built for a plugin or an agent of a run: whose it is, the names asked for, the runs that asked for it, and the projects and project groups whose current one it is (SBX-63..SBX-65) | `sessions/built-images/<ID>` |
| agent | `homes` (run) | record | which home copy is the run's | `agent/runs/<run>/home.json` |
| | `logins` (agent) | blob | the agent's login, as its last sign-in or its provider left it (AGS-08) | `agent/logins/<agent>` |
| credentials | `authentications` (`authentications`) | record | every entry (AUTH-01) | `credentials/authentications/authentications` |
| | `authentication-files` (entry, field) | blob | a file of an entry (AUTH-03) | `credentials/authentication-files/<entry>/<field>` |
| | `file-notes` (`files`) | record | of each of these files its kind, its size and since when it is there | `credentials/file-notes/files` |
| | `signing` (`identity`) | record | the sandbox's own identity at Google: its issuer, the registered provider, the signing key, two of them while it is changed (AUTH-37, AUTH-45) | `credentials/signing/identity` |
| plugin data | `run-entries` (plugin, run, key) | log | a plugin's entry of a run | `plugin-data/runs/<run>/entries/<plugin>/<key>` |
| | `entries` (plugin, key) | log | a plugin's own entry | `plugin-data/plugins/<plugin>/<key>` |
| poll | none | | its views are in memory (POLL-20) | |

**A run's record** has several writers (run.sh, the drivers, the sweep), told apart by its version (SBX-18):

```mermaid
%%{init: {"flowchart": {"curve": "linear"}}}%%
flowchart TB
  START(( ))
  Kept(["<b>Kept</b><br/>a resume changed it<br/>first (SVC-60)"])
  Deleting(["<b>Deleting</b><br/>a resume stops with an<br/>error (SVC-70), a cut<br/>sweep is taken up by the<br/>next"])
  END_(("gone"))
  START --> Kept
  Kept -- "the sweep marked it<br/>first" --> Deleting
  Deleting -- "removed last, once every<br/>service has forgotten<br/>the run" --> END_
```

### What stays out of the port

| What | Where | Why |
|---|---|---|
| volumes, their labels, secrets | [above](#volumes-and-secrets-on-docker) | the runtime port's |
| the environment file, the service key, the tokens of the driver and the stack's executor, the added certificates | `/var/lib/claude-sandbox/<uid>` | root's program's |
| the polling service's views, reused tokens | a service's memory | not kept |
