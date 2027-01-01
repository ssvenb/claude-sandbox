# Requirements of `src/orchestration`

What `src/orchestration` shall do. What holds of more than one component is in [the root's requirements](../../../spec/REQUIREMENTS.md).

## Settings

### Mounts and ownership

- **SET-36** Where whoever runs the sandbox's run is not root, the sandbox shall give the agent's user, `node`, that user's uid, so that the volumes mounted for it are the agent's own and what the agent writes in `/workspace` belongs to the user.
- **SET-74** Where root (uid 0) runs the sandbox's run, the sandbox shall leave the agent's user, `node`, at the image's uid.

## Runtime port

Layer 2 of the sandbox ([ARCHITECTURE.md](ARCHITECTURE.md#the-runtime-port)) is the **runtime port**: what the
services ask of whatever runs the sandbox's containers and builds its images, in terms that name no
product. A **workload** is what it runs, one container on Docker. A **backend** carries its operations
out: Docker, through the [Docker broker](../../broker/spec/ARCHITECTURE.md#the-docker-broker) or the user's own Docker, is
the only one. A **network** is a named group of workloads that reach each other by name, a **volume** named
storage that outlives a workload, a **secret** a set of named values a workload reads as files.

- **RTM-01** The services shall run every container and build every image of the sandbox through the runtime port alone, whose operations, fields, answers and errors shall be those of the port's vocabulary in [ARCHITECTURE.md](ARCHITECTURE.md#the-runtime-port) and no other.
- **RTM-02** The runtime port shall choose its backend itself, by the environment of the service that uses it and never by a run's, no caller naming one: Docker through the Docker broker, where the path `CLAUDE_SANDBOX_BROKER` gives (`/run/claude-sandbox/broker.sock` where it is not set) is a socket and the user is not root, else Docker through the user's own `docker`.
- **RTM-03** If a request to the runtime port names an operation or a field the port's vocabulary does not have, or gives a field a value it does not allow, then the runtime port shall refuse it with the kind `refused`, naming the operation or the field, and ask nothing of its backend.
- **RTM-04** If an operation of the runtime port does not succeed, then the runtime port shall answer with one of the kinds `refused` (the port or its backend does not allow it), `not_found` (there is no such workload or image, or it is not the user's) and `failed` (the backend could not do it), and the backend's message.
- **RTM-05** When asked what the runtime offers (`runtime.info`), the runtime port shall answer whether a workload can have the feature `nested_containers` (on Docker, whether the host's Docker lists the Sysbox runtime `sysbox-runc`, INST-09), the feature `tun` (whether the host has the device `/dev/net/tun`) and the feature `kvm` (whether the host has the character device `/dev/kvm`, and the ID of the group it belongs to).
- **RTM-07** While two workloads are on one network, each shall reach every port the other listens on at its name and at each alias the other was attached with; while two workloads share no network, neither shall be able to open a connection to the other's address on a network, also with the feature `net_admin`. (PoC: lab/026-cross-network-netadmin)
- **RTM-08** The runtime port shall make a network (`network.create`) that leads nowhere outside its members, over IPv4 and IPv6 alike, and to whose members no process of the host can open a connection, unless the request says that it is `outbound`: its members then reach the internet, and the host's processes reach its members.
- **RTM-09** If the backend cannot make a network as asked, or what it made is not as asked when read back, then the runtime port shall remove what it made and answer with the kind `failed`, naming what is missing, and never leave or answer a network more open than the one asked for.
- **RTM-10** When asked to remove a network (`network.remove`), the runtime port shall detach the workloads on it, remove it and answer `true`, or `false` where there was none.
- **RTM-11** The runtime port shall keep what workloads write to a volume (`volume.create`) after they have ended, show each workload that mounts it, or a path in it, what every other wrote there, and keep it until `volume.remove`, which shall remove everything in it, whichever user of a workload wrote it.
- **RTM-12** If a path a mount names in a volume is absolute, holds `..`, is not there or leads through a symbolic link, then the runtime port shall start no workload with it and answer with the kind `refused`, naming the volume and the path.
- **RTM-13** The Docker adapter shall keep each volume at the place [ARCHITECTURE.md](ARCHITECTURE.md#volumes-and-secrets-on-docker) gives for it in the stack's volume (STK-21), so that every version of the stack finds the home copies, mirrors and project data of the one before.
- **RTM-14** When a value of a secret is put or removed (`secret.put`, `secret.remove`), the runtime port shall show the change to every workload that mounts the secret within 10 s, without starting it again, as a file named by the value's key, readable by the workload's user alone and writable by nobody in the workload, whose reader finds the whole earlier value or the whole new one.
- **RTM-15** When a service watches workloads by their labels (`workload.watch`), the runtime port shall answer with those there are, as `workload.inspect` gives them, and then tell of each that starts, ends (with its exit status) or is removed, within 2 s, until the service ends the watch; while its backend does not answer, it shall end the watch with the kind `failed`.
- **RTM-16** When a service attaches to a workload (`workload.attach`, with `start` a count of bytes for each of the workload's outputs on its own: its standard output and its standard error, or a terminal's one output), the runtime port shall answer every byte the workload printed on each output from that output's count on, exactly once and in the order it was printed on that output, but in no promised order between the two outputs, also what it printed while nobody was attached, pass on to it the input, the terminal's size and the signals it is sent, and end with its exit status; the end of an attachment shall neither end the workload nor close its input.
- **RTM-17** The runtime port shall keep an ended workload that was not started with `cleanup`, with its exit status and its output, until it is removed (`workload.remove`).
- **RTM-18** The sandbox's tests shall hold every backend of the runtime port to RTM-07..RTM-12 and RTM-14..RTM-17 with one and the same contract test, which reaches the backend through the port alone and takes it as its parameter.
- **RTM-19** The runtime port's vocabulary shall name no path, address or port of the host, so that a request that gives one is refused as RTM-03 says: a mount's source is a volume or a secret, a workload publishes no port and `workload.inspect` answers none, the two directories it does name (`image.build`'s `context`, `volume.path`'s answer) are the calling process's own as that process sees them, and what stays named after one product is listed in [ARCHITECTURE.md](ARCHITECTURE.md#not-neutral-yet) with why.
- **RTM-20** When asked to remove images (`image.remove`), the runtime port shall try each one by itself, so that one that stays holds back none of the others, and answer the IDs of those it removed and, of each that is still there, its ID with the reason why it was kept, in the backend's own words where the backend refused it; one that was not there any more shall be in neither list, and an image that is kept shall be no error of RTM-04, also where all are.

## Storage port

Layer 2 of the sandbox also holds the **storage port** ([ARCHITECTURE.md](ARCHITECTURE.md#the-storage-port)): what the
services keep their state through, in terms that name no file system. A service's **state** is what it
reads back after a restart or for a later request. It is kept as **items**, each of one of three
shapes: a **record** (one JSON value), a **log** (bytes added at its end) or a **blob** (bytes replaced
whole). A service's items of one kind are a **collection**, and its collections its **namespace**. A
**backend** keeps them: plain files, the only one. A service's **working files** are no state: its
sockets, the directories it has mounted into containers and the rest that
[ARCHITECTURE.md](ARCHITECTURE.md#what-stays-out-of-the-port) lists.

- **STO-01** The services shall keep all their state through the storage port, whose operations, fields, answers and errors shall be those of the port's vocabulary in [ARCHITECTURE.md](ARCHITECTURE.md#the-storage-port) and no other, and keep outside it only the working files that document lists.
- **STO-02** The storage port shall give each service a namespace of its own, and offer no operation that reads, lists or changes an item of another service's namespace.
- **STO-03** The storage port shall choose its backend itself, no caller naming one: plain files under `$HOME/.local/state/claude-sandbox`.
- **STO-04** If a request to the storage port names an operation or a field the port's vocabulary does not have or a collection the service did not declare, applies an operation of one shape to a collection of another, gives a key of another number of parts than its collection's, gives a part of a key that is not 1 to 200 letters, digits, `_`, `.`, `-` and `/`, that starts with `.`, `-` or `/` or that holds `..` or `//`, or gives a record a value that is not JSON, then the storage port shall refuse it with the kind `refused`, naming what is wrong, and ask nothing of its backend.
- **STO-05** When a record or a blob is put, or a log is put anew (`log.put`), the storage port shall replace it in one step: a reader at any moment gets the whole of what was there before or the whole of the new content, and from the answer on the new content.
- **STO-06** If a record is put or removed with `expect` and its version is no longer the one `expect` names (or, where `expect` says that there is none, there is one), then the storage port shall refuse it with the kind `conflict` and leave the record as it is, also where two processes ask at the same moment: of two that expect the same version and put different values, exactly one shall succeed.
- **STO-07** When processes append to a log, the storage port shall add each append whole at the log's end, in the order it answers them, no two mixed, and answer the position after it (the count of bytes from the log's start).
- **STO-08** When a log is read while a process appends to it, the storage port shall answer an unbroken run of the log's bytes from the position asked for, holding, up to the most bytes asked for, every append answered before the read began; only its end may be an append not answered yet, or the beginning of one.
- **STO-09** If a process that uses the storage port is killed, then the storage port shall keep everything it had answered that process, and of the operation it was in keep all or nothing, or, of an append, all, nothing or its beginning.
- **STO-10** If a record's JSON text, the data of one append or the data of a `log.put` is larger than 16 MiB, a blob is larger than 1 GiB, or an append would make the log larger than the `limit` it names, then the storage port shall refuse it with the kind `too_large`, leaving the item as it was.
- **STO-11** If the backend cannot carry out an operation, or an item it keeps cannot be read (a record that is no JSON, say), then the storage port shall answer with the kind `failed`, naming the collection and the key, never as if there were no such item, and leave the item as it was; and a `record.list` shall answer every other record beside the one that cannot be read, which it names with its error.
- **STO-13** The sandbox's tests shall hold every backend of the storage port to STO-05..STO-11 with one and the same contract test, which reaches a backend through the port alone and takes it as its parameter; if a backend under `src/storage/` is not among those the contract test runs on, then the tests shall fail, naming it.
