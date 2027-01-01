---
tests: [ASM-87]
verdict: confirmed
---

# 058: one isolated network between the plugin's process and the VM's container carries SSH, and nobody else gets in

## Assumption

> If the sandbox service puts a registered container and the running container of the plugin's process on one isolated network, the process opens a TCP connection to the registered container's port and an SSH session through it lasts 10 minutes, while the agent's container, a container of another run and a process of the host cannot open one to that address. A stand-in made with the runtime port's `network.create` and `network.connect` is enough.

Source: [ASM-87](../../research/assumptions.md), page [research/kvm-broker/findings/02-reaching-the-vm.md](../../research/kvm-broker/findings/02-reaching-the-vm.md).

## Hypothesis

On an isolated network made by the broker's `network.create` and `network.connect`, the process's container holds an SSH session into the guest for 10 minutes; the agent's container, a container and a plugin's process of another run, and processes of the host (the user, `nobody`, root) cannot connect to that address, at the start and at the end.

## Criteria

- **Confirmed:** the session lasts 600 s with every line in order, and every other attempt fails while the process's own connects.
- **Refuted:** the session breaks, or one of the others connects.
- **Inconclusive:** what was run could not decide a part of it.

## Timebox

1 hour.

## Setup and versions

The [emulated host](../kvm-host/README.md#the-emulated-host), on 2026-12-30, as [056](../056-device-by-group/README.md#setup-and-versions). The network is the stand-in that the assumption allows: made by the Docker broker's `network.create` and
`network.connect` (isolated: `Internal`, both gateway modes `isolated`, no IPv6), which put the plugin's process (`start_process`) and the VM's container (`register_container`, `outbound`) on it, both running already. QEMU then forwards the guest's SSH from
its address on that network alone. `ssh` runs in the process's container.

## Run it

`./run.sh [SECONDS]` on a host with KVM and the sandbox, or `../kvm-host/emulated.sh run 058-reached-network`. About 12 minutes.

## Results (observed, [results/emulated.log](results/emulated.log))

| Who tries the address, at the start and at the end of the session | |
|---|---|
| the plugin's process (control) | connects |
| the agent's container's stand-in, same run | times out |
| a container, and a plugin's process, of another run | time out |
| the host: the user, `nobody`, root | time out |
| the host, at the VM container's **outbound** address, which it does reach | refused: nothing listens there |

The SSH session lasted **601 s**, 119 lines in order, at most 5.1 s between two (one is sent each 5 s). Docker lists the two containers as the network's only members.

### With KVM on a real CPU (2026-12-31)

On [the machine with KVM](../kvm-host/README.md#the-machine-with-kvm) ([log](results/kvm-vm.log)): the session lasted 601 s, 120 lines in order, at most 5.0 s between two, and every attempt of the table above ended as there, at the start and at the end. A first run was
[cut short](results/kvm-vm-cut-short.log) in its session as the shared host ran out of memory and killed the machine.

## Verdict

**Confirmed**, on an emulated host and with KVM on a real CPU, in a guest with nested KVM. That it was no bare host does not weaken it: the networks are Docker's and the kernel's, and do not hang on the CPU.

## Limits

- The agent's container is stood in for by a registered container with a way out; the agent's own network was not there. Nobody tried with `NET_ADMIN` or a forged address: [026](../026-cross-network-netadmin/README.md) and
  [028](../028-spoofed-source/README.md) did.
- Root of the host could join the network if it wanted to; what was tried is a plain connection.
- An idle host with no firewall rules of its own.

## Implications (inference)

- `reached` can be built from what the runtime port has. The program in the VM's container has to **wait for that network** where it is connected after the start; made on it from the start, it need not.
- It must pick its address by the network's whole block. The sandbox's networks are `/28`s side by side in `10.213.0.0/16`: a first version of these probes went by the first three numbers, and listened on the wrong network.
- The trap that the page names is real: the host reaches the outbound address, and only the choice of the listening address keeps the port shut there.
