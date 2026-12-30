# The virtualization plugin's model

`virtualization.smt2` models this plugin's requirements, its security requirements among them: the checks its host stage makes, and what the container gets.
Whatever else may stop a run at its start is one "other stop". Each transition is labelled with its condition and the requirements whose clauses give it. What the container gets once it starts is not drawn: the Docker daemon, `/dev/kvm` and QEMU
(VIRT-02, VIRT-05, VIRT-07, VIRT-09, VIRT-04, VIRT-13).

```mermaid
stateDiagram-v2
    state "Host stage checks" as Checks
    state "Run stopped with an error message" as Stopped
    state "Container booting" as Boot
    state "Agent running" as Up

    [*] --> Checks
    Checks --> Stopped : docker without Sysbox (VIRT-03), kvm without /dev/kvm, as the runtime port answers (VIRT-06)
    Checks --> Boot
    Boot --> Boot : own Docker daemon fails, warned (VIRT-08)
    Boot --> Boot : resolver of its containers does not start, warned once, daemon started all the same (VIRT-11)
    Boot --> Boot : agent user cannot open /dev/kvm, warned once, naming install-host.sh (VIRT-12)
    Boot --> Up
    Stopped --> [*]
    Up --> [*]
```
