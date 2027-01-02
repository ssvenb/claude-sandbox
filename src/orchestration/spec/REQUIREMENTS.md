# Requirements of `src/orchestration`

What the two ports shall do. What holds of more than one component is in [the root's requirements](../../../spec/REQUIREMENTS.md).

## Runtime port

What the sessions service asks of whatever runs the containers ([ARCHITECTURE.md](ARCHITECTURE.md#the-runtime-port)). A **workload** is a container on Docker, the one backend.

- **RTM-01** The sessions service shall run every container and build every image through the runtime port, whose terms name no product.
- **RTM-03** If a request names an operation or a field that the port does not have, or a value that it does not allow, then the runtime port shall answer `refused`, naming it, and ask its backend nothing.
- **RTM-08** A network that is not made as outbound shall lead nowhere outside its members, over IPv4 and IPv6 alike, and no process of the host shall be able to open a connection to them.
- **RTM-09** If a network cannot be made as asked, or is not so when it is read back, then the runtime port shall remove it and answer `failed`.
- **RTM-11** The runtime port shall keep a volume until it is removed, and then remove everything in it, whichever user of a container wrote it.
- **RTM-14** When a file that a container was handed is replaced, the container shall find the new one within 10 s, and never a part of one.
- **RTM-15** When the sessions service watches the workloads, the runtime port shall tell it of each that starts or ends, with its exit status, within 2 s.
- **RTM-16** When the sessions service attaches to a workload from a byte of its output on, the runtime port shall answer every byte from there on once and in order, also what was printed while nobody was attached, and the workload shall not notice when the attachment ends.

## Storage port

What the services keep their state through ([ARCHITECTURE.md](ARCHITECTURE.md#the-storage-port)): records, logs and blobs, each service's apart.

- **STO-02** The storage port shall give each service a namespace of its own and no way into another's.
- **STO-05** When an item is replaced, a reader shall find the whole earlier one or the whole new one, also where the process or the machine stops meanwhile.
- **STO-06** If a record is put with the version that was read, and it has another by now, then the storage port shall answer `conflict` and leave it.
- **STO-07** When several processes append to a log, the storage port shall add each append whole, in the order in which it answers them.
- **STO-11** If an item cannot be read, then the storage port shall answer `failed`, naming it, and never as if there were none.
