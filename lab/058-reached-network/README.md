---
tests: [ASM-87]
verdict: inconclusive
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

## Results

Not written yet: the runs are under way.
