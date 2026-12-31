# The virtualization plugin's model

`virtualization.smt2` models this plugin's requirements, its security requirements among them: the checks its host stage makes, what the container gets, and, with `kvm` on, how
the run's one VM comes and goes. Whatever else may stop a run at its start is one "other stop". Each transition is labelled with its trigger and the requirements whose clauses give it.

What holds wherever the run goes is not drawn: the Docker daemon the container gets (VIRT-02, VIRT-04), no `/dev/kvm` and what the agent is told in its place (VIRT-05, VIRT-07, VIRT-09), and what
each VM is started with (its boot VIRT-34 and VIRT-35, no KVM in it SEC-156, QEMU's bound SEC-154).

## A run's start

```mermaid
stateDiagram-v2
    state "Host stage checks" as Checks
    state "Run stopped with an error message" as Stopped
    state "KVM broker starting" as Broker
    state "Container booting" as Boot
    state "Agent running" as Up

    [*] --> Checks
    Checks --> Stopped : docker without Sysbox (VIRT-03), kvm without /dev/kvm, as the runtime port answers (VIRT-06)
    Checks --> Stopped : kvm, the VM's image cannot be built (VIRT-18), its container cannot open /dev/kvm (VIRT-13) or forwards packets (VIRT-14)
    Checks --> Broker : kvm, the VM's image there (VIRT-17), one broker for the run (VIRT-12)
    Checks --> Boot : no kvm
    Broker --> Stopped : exits, or no answer in 30 s (VIRT-15)
    Broker --> Boot
    Boot --> Boot : own Docker daemon fails, warned (VIRT-08)
    Boot --> Boot : resolver of its containers does not start, warned once, daemon started all the same (VIRT-11)
    Boot --> Up
    Stopped --> [*]
    Up --> [*]
```

## The run's VM

```mermaid
stateDiagram-v2
    state "No VM" as NoVM
    state "Image streamed" as Image
    state "VM coming up" as Coming
    state "VM up" as Up
    state "Session or broker ended, no VM" as Ended

    [*] --> NoVM
    NoVM --> NoVM : kvm up, no place found on the host, exit 3 (VIRT-25)
    NoVM --> NoVM : kvm down, exit 0 (VIRT-28)
    NoVM --> Coming : kvm up (VIRT-20)
    NoVM --> Image : kvm up --image, passed on unread (VIRT-21, SEC-155)
    Image --> NoVM : not fetched, stalled, cut short, exit 1 (VIRT-27)
    Image --> NoVM : refused by size, sum or header, no QEMU, exit 1 (VIRT-26, SEC-152, SEC-153)
    Image --> Coming : passes
    Coming --> Coming : a second kvm up waits (VIRT-24)
    Coming --> NoVM : no login in 120 s or 300 s, exit 1 (VIRT-22)
    Coming --> NoVM : kvm down (VIRT-28), ends by itself (VIRT-39), a waiting kvm up exits 1
    Coming --> Up : login, exit 0 (VIRT-20, VIRT-21)
    Up --> Up : kvm up, exit 0, with --image exit 1 (VIRT-24)
    Up --> Up : ssh kvm relayed (VIRT-31)
    Up --> NoVM : kvm down, disk removed, exit 0 (VIRT-28, VIRT-40)
    Up --> NoVM : ends by itself, why is kept, disk removed (VIRT-39, VIRT-40)
    Up --> Up : probe finds the agent's processes (VIRT-43)
    Up --> NoVM : idleMinutes with no connection and no process, disk removed (VIRT-42, VIRT-40)
    Up --> Ended : session ends (VIRT-37, VIRT-41), broker ends (VIRT-38)
    Coming --> Ended : session ends (VIRT-37, VIRT-41), broker ends (VIRT-38)
    Image --> Ended : session ends (VIRT-37, VIRT-41), broker ends (VIRT-38)
    NoVM --> Ended : session ends, broker ends
    Ended --> [*]
```

In any state `kvm status` exits 0 (VIRT-29), `ssh kvm` fails where the broker or the VM's SSH port is silent or no VM is up (VIRT-32), and `kvm` exits 1 where the broker does not answer (VIRT-30).
