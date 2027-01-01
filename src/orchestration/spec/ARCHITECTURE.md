# Architecture of `src/orchestration`

How `src/orchestration` is built. How the components stand together, and the rules, are in [the root's](../../../spec/ARCHITECTURE.md).

## The runtime port

What the services ask of whatever runs the containers and builds the images (layer 2, `src/orchestration/host/runtime.py`,
RTM-01..RTM-19). A caller names no backend. The port checks a request's fields, hands it to the adapter of its one
backend, Docker, and answers in its own terms.

```
 L3 services → L2 runtime.py (the port: terms, checks, error kinds)
                 └─ docker.py (its Docker adapter: the port's terms ↔ the broker's operations)
                      ├─ /run/claude-sandbox/broker.sock (only NAME) → L1 broker.py (root) → Docker
                      └─ your own docker (unix socket only), where there is no broker
```

Which of the two is the service's own environment to say, never a run's (RTM-02): an `env` that comes with a request is no part of the choice.

**A service without the broker.** In the stack the sandbox service alone has the broker's socket (SEC-111). The agent and the credentials service use volumes and secrets
alone, which are the adapter's own files in the directories they have mounted, and need no Docker; an operation that does need it answers them `failed`. Two things follow:

- **A home copy's last remains.** What a container wrote as another user the agent service cannot remove: that takes [a throwaway container](#removing-a-volume). So it removes what it can and says nothing of the rest, and the
  sandbox service, which the driver tells next that the run is deleted (`SERVICES` has that order), removes the volume `home/<agent>/<RUN_ID>` with whatever is left (AGS-05, SBX-47). For that, and to
  see whether a home copy it is asked to mount is there, it has `agent/homes/` mounted too.
- **Another service's secret in a mount** (the run's credentials). Its directory is not in the sandbox service's container, so the adapter there hands the broker the place without looking or making it, and the
  broker, which opens it on the host, refuses one that is missing. The credentials service makes the secret, empty, as the run opens (CRED-01).

A **workload** is one program with its own root filesystem, started from an image: a container on Docker, a pod of one
container on Kubernetes. It is named by its `name`; its `id` is the backend's own and opaque. There is no state between
made and started, and none of the port's operations needs one. A **network** is a named group of workloads that reach each other
by name, a **volume** named storage that outlives a workload, a **secret** a set of named values a workload reads as files.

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

**How a service uses it**: `Runtime(env)` is the port over the backend RTM-02 chooses, and `.ask(op, args)` carries out one operation. A stream
operation answers an object that is iterated, gives each item as it comes and is ended by `.close()`, from any thread; an attachment's
has `.send({…})` too. A watch whose backend goes away raises `failed`. `Runtime.over(backend, env)` is the port over the class
`Adapter` of `src/orchestration/host/<backend>.py`: for the contract test alone (RTM-18), never for a service.

<a id="what-an-attachment-gives"></a>
**What an attachment gives** (RTM-16). Each output is counted on its own. A workload with a terminal has one output, `out`.

- **`start`** has this one form, for a terminal too (`{"out": 4096}`), so that the port can check it without asking what the workload
  is. A key left out is 0, and `start` left out is both. A plain number, a negative count or any other key is `refused` (RTM-03).
- **A client's counts.** An event holds bytes of one output and no position. A client's count of an output is the count it
  attached with plus the length of every piece of that output it has got since; it attaches again with those two counts.
- **Order.** Each output's bytes come once each, in their own order. Between the two outputs none is promised: a piece is passed on
  as the backend hands it over, so what comes live comes about as it was printed, and what was kept may come in another order,
  and in another one the next time. No backend can say how two outputs lie to each other where a piece is not whole yet.
- **Output without a newline** (a prompt, a terminal's redraw) reaches whoever is attached as it is printed within 5 s; it does not wait
  for its newline. The one exception is a backend that did not see the workload start (it was itself started again since): it may hold
  such output back, but never lose or double a byte of it, until it knows where in the output it is again. On Docker that is
  [the next newline](../../broker/spec/ARCHITECTURE.md#an-attachment-on-docker).
- **A count beyond what the backend has kept so far** is no error: a client may have got a piece live that is not in the log yet.
  That output goes on once it has passed the count.

<a id="no-end-of-input"></a>
**No end of input.** The port cannot tell a workload, by an attachment, that its input is over. Docker closes a container's input only with
its first attachment (`StdinOnce`), and RTM-16 wants the input to outlast each. So `eof` is no part of `workload.attach`. A caller that
needs an end of input has these:

| Needs | Does |
|---|---|
| a program that reads its input to the end | `workload.exec` with `input`, which ends after it |
| a program that is to read nothing | starts it without `input`: it finds the end at once |
| to end a program on a terminal's input | sends the terminal's end-of-file character (`{"in": b"\x04"}`) |
| to end a workload that runs | an agreed last line, `{"signal": …}` or `workload.remove` |

A session does not need it: the holder's `eof` closes the input of the run's process, which from part 4.2 on has nothing to pass on for it;
the hang-up that comes with it is sent on as a signal (SBX-10), and the container is removed.

An operation that does not succeed answers one of the kinds `refused`, `not_found` and `failed` (RTM-04), which are kinds of
the service interface's too, so the sandbox service hands them on as they are.

<a id="volumes-and-secrets-on-docker"></a>
### Volumes and secrets on Docker

The Docker adapter keeps both as directories of [the stack's volume](../../../spec/ARCHITECTURE.md#the-stacks-volume), at the places its container sees them, which are those the sandbox had in the home before it had volumes, and hands the
broker the directory as a mount's source, which it checks as ever and opens in the volume (RTM-13). The table is the adapter's alone; a service names volumes and secrets.

| Name | Is | Place |
|---|---|---|
| volume `home/<agent>/<RUN_ID>` | a run's copy of the agent's home (agent service) | `~/.local/state/claude-sandbox/agent/homes/<agent>/<RUN_ID>` |
| volume `workspace/<RUN_ID>` | a run's mirror (sandbox service) | `~/.agent-workspaces/<repo>-<date>-<RUN_ID>`, [found by its end](#a-mirrors-place) |
| volume `data/<project>` | a project's data (sandbox service) | `~/.local/share/claude-sandbox/data/<project>` |
| volume `plugin/<plugin>/<RUN_ID>/<name>` | a plugin's own (sandbox service, SBX-37) | `~/.local/share/claude-sandbox/plugins/<plugin>/<RUN_ID>/<name>` |
| secret `<service>/<name>` | a run's credentials (credentials service); tokens, plans and `pass_files` (sandbox service) | `~/.local/state/claude-sandbox/<the service's directory>/secrets/<name>/<key>`, 0600 in 0700, put by a rename; a run's credentials where they were, `credentials/runs/<run>/credentials/` |

A volume's labels lie beside the state, in `~/.local/state/claude-sandbox/volumes/<name>.json`, a `/` of the name as `+`. A directory without
such a file, one from before stage 4, is a volume without labels. `volume.list` without `labels` answers every directory at these places.

<a id="a-mirrors-place"></a>
**A mirror's place.** The name says the run alone, so the sandbox service gives the rest as labels of `volume.create`: `claude-sandbox.repo` and
`claude-sandbox.date`, MIR-01's `<repo>` and `<date>`, from the run's environment. The adapter

- takes the directory whose name ends in `-<RUN_ID>` where there is one (the first by name), whatever the labels say, else makes
  `<repo>-<date>-<RUN_ID>`: `repo` and today (UTC) for a label left out, `refused` for one that holds a `/`, a `:` or a NUL;
- reads the two labels of a mirror off its directory's name, so that `volume.list` gives them for a mirror of any age;
- removes with `volume.remove` every directory of that end, and takes one of another form (`the-users-own`) for no volume.

So a mirror left behind is found and removed (MIR-04, MIR-11). To reuse one emptied (MIR-03) the service removes it and
makes it again with the labels it had, which gives the same directory. The place is no state of the storage port (STO-12).

<a id="removing-a-volume"></a>
**Removing a volume.** The adapter first removes the directory as the user. Where something is left, what a container wrote as another user, it runs
a throwaway container: root, no network, that volume alone mounted, `find <mount> -mindepth 1 -delete`, for 50 s at most. Then it
removes the directory. Its image is the newest the sandbox's run built that is the user's (`image.list` with `built`: the
label `claude-sandbox.inputs`); the caller names none, and it pulls none. With no such image, or where something is still left, the
answer is `failed`, naming the directory, which MIR-05's and MIR-10's messages take from it; what is left stays a volume, to be removed another time.

A mount of a secret is the directory, so that a value put later shows (RTM-14); on Kubernetes a changed Secret reaches a pod after up to a minute, so
that adapter would have to do more to keep the 10 s.

<a id="not-neutral-yet"></a>
### Not neutral yet

| Term | Why | Goes |
|---|---|---|
| `volume.path` | a service writes files into a volume it has mounted itself; the port does not carry them | open: right wherever the service's container mounts the volume |
| `host_services` | the name `host.docker.internal` is Docker's, and what runs in a sandbox uses it | open: no stage removes it |
| `image.build` | it builds where the workloads run, and an image is found there by name or id, with no registry between; its `context` is a directory as the calling process sees it (RTM-19) | with the second backend |

## The storage port

What the services keep their state through (layer 2, `src/orchestration/host/storage.py`, STO-01..STO-14). A caller names
no backend. The port checks a request, hands it to its one backend, plain files (layer 1, `src/storage/`), and answers in its own terms.

```
 L3 a service: its daemon
      │  opens its own namespace, naming its collections: each one's shape and how many parts its key has
      ▼
 L2 storage.py (the port: terms, checks, limits, error kinds)
      ▼
 L1 files.py (in the caller's own process) → $HOME/.local/state/claude-sandbox, which is the stack's volume there
```

**How a service uses it**: `Storage(service, collections, env=None)` opens the namespace of `service`, one of `sandbox`, `agent`,
`credentials`, `plugin-data`, `credproxy`, `delegation` and `poll`. `collections` is `{name: (shape, parts)}`: the shape
`"record"`, `"log"` or `"blob"`, and how many parts a key has. `env` is the environment whose `HOME` counts, by default the
process's own. `.ask(op, args)` carries out one operation of the table below, `args` a dict of its fields, and returns its
answer (`None` for none) or raises an exception with a `kind` and a `message`, as the runtime port does.
`Storage.over(backend, service, collections, env=None)` is the same over the backend `src/storage/<backend>.py`: for the
contract test alone (STO-13), never for a service (STO-03, STO-14).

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

- **`key`, `under`**: lists of texts. `under` holds the first parts of a key, or is left out for the whole collection. Lists
  are in the order of their keys, compared part by part.
- **`data`**: bytes, in a request and in an answer.
- **`expect`**: a version; or `None`, which says that there is no such record yet. Left out, it sets no condition: `None` and
  left out are not the same. A version named for a record that is gone is a `conflict`, for a removal too.
- **An unreadable record in a list**: `{key, error: {kind: "failed", message}}`, in its place among the others (STO-11).

A part of a key is 1 to 200 letters, digits, `_`, `.`, `-` and `/`, starts with none of `.`, `-` and `/`, and holds no `..`
and no `//`. A `/` in a part means nothing to the port.

**What the port guarantees**, whichever the backend (each has its case in the contract test, STO-13):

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

**What it does not**: no operation spans two items, so a service that keeps several of one thing removes first the one it
finds the others by. It tells nobody of a change. And it does not promise that the last writes before the machine itself
goes down (a power cut) are there afterwards, or whole: the file backend leaves that to the kernel, as the services did
before the port. A caller takes what it then cannot read as `failed`, never as missing.

### What each service keeps

The file backend keeps each item below the service's directory in [the stack's volume](../../../spec/ARCHITECTURE.md#the-stacks-volume), at the places the services have had since before there was a port, so that no version of the stack has to move what
the one before it kept (STO-12), and [the migration](../../../spec/ARCHITECTURE.md#migrations) is a copy. This table is the file backend's alone: a service names its collections and
keys, never a file. A collection it does not list lies at `<the service's directory>/<collection>/<key's parts>`. A `/` in a
key's part is a `+` in a file's name.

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

- **A conversation is a blob, not a log.** Its events are folded as they come: a streamed word goes into a text already
  there, a result into its tool call. What only grows is the holder's output, which is the log a daemon catches up from,
  by position.
- **A plugin's entry is a log**, since a plugin may both replace an entry (`data.put`: `log.put`) and add to it
  (`data.append`: `log.append` with the limit of DATA-07).
- **A run's record is read, changed and written by several processes** (run.sh, the drivers' containers, the sweep). They
  change it by its version (SBX-18), which takes the place of the lock on the records' directory. Of a resume and a
  sweep that meet at a kept run the first to change the record wins (SVC-60): the sweep marks it as being deleted before it
  tells any service, and removes it last, so that a sweep cut short is taken up by the next; a resume that finds it so
  marked stops with an error (SVC-70), since some service may have removed its part of the run already. That one sweep runs at a time (SVC-62) is no
  state: the sandbox service holds it for the sweep's connection (SBX-19).

### What stays out of the port

| What | Where | Why | Goes |
|---|---|---|---|
| volumes, their labels, and secrets: home copies, mirrors, projects' data, plugins' volumes, credentials, tokens, plans | [above](#volumes-and-secrets-on-docker) | file trees and files a container mounts: the runtime port's | stays, in the stack's volume |
| the environment file, the service key, the driver's and the stack's executor's token, the certificates added to the host | `/var/lib/claude-sandbox/<uid>` | [the stack's secrets](../../../spec/ARCHITECTURE.md#the-stacks-secrets), root's program's | stays |

A run's own sockets, the working copies of `data.path`, the image build's lock, a holder's log and the file with a run's starter's
environment are gone with stage 4.

What a service keeps in memory alone stays there: the polling service's views, the credentials service's and the credential proxy's reused tokens.

### Not neutral yet: what is kept

None of the port's terms names a file system, and nothing a service keeps names a path of the host any more.
