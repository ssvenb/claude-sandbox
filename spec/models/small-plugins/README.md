# The small plugins' model

`small-plugins.smt2` models REQUIREMENTS.md's Plugins › ca-certs, › netbird, › agent-status,
› data-mounts and › virtualization, and SECURITY.md's Plugins › virtualization (SPEC-45). It covers the
checks the plugins' host stages make at a run's start and what the run's container then gets. It also
covers the agent's status as the terminal and the webhook hear it, the NetBird enrolment, and the run's
end.

The diagram shows one run with all five plugins enabled. Each transition is labelled with its
condition and the requirements whose clauses give it. What the container gets once it starts (the
certificates and their variables CA-02, CA-03; the setup key NB-03, in a file in `/run/credentials` NB-14, the PAT kept on the host
NB-04, NB-11; `/data` and its mode DM-01..DM-03; the Docker daemon, `/dev/kvm` and QEMU VIRT-02, VIRT-05,
VIRT-07, VIRT-09, VIRT-04) holds wherever the run goes, and is not drawn.

```mermaid
stateDiagram-v2
    state "Host stages check" as Checks
    state "Run stopped with an error message" as Stopped
    state "Container booting" as Boot
    state "Agent running, on the mesh" as Mesh
    state "Agent running, without the mesh" as NoMesh
    state "Status told" as Told
    state "Run ended" as Ended

    [*] --> Checks
    Checks --> Stopped : certificates directory missing or without a certificate (CA-04)
    Checks --> Stopped : no /dev/net/tun (NB-07)
    Checks --> Stopped : a netbird-setup-key, which would enter the container (NB-06)
    Checks --> Stopped : netbird-pat with bad groups or keyExpiry, or the server fails (NB-08, NB-09, NB-10)
    Checks --> Stopped : docker without Sysbox (VIRT-03), kvm without /dev/kvm (VIRT-06)
    Checks --> Boot : a non-certificate file skipped with a warning (CA-05), key minted (NB-03)
    Boot --> Boot : own Docker daemon fails, warned (VIRT-08)
    Boot --> Mesh : enrolled, briefed on its peer name (NB-02, NB-13)
    Boot --> NoMesh : enrolment fails, briefed, run goes on (NB-12)
    Mesh --> Told : hook event, terminal's agent_status (AST-02), silent without a terminal (AST-06)
    NoMesh --> Told : hook event (AST-02, AST-06)
    Told --> Told : session idle or waiting on the user, webhook POST generic or google-chat (AST-03, AST-04, AST-05)
    Told --> Told : the idle its start-up ends in, no POST (AST-03)
    Told --> Ended : run ends, fails or is interrupted
    Ended --> [*] : setup key and peers deleted, failures warned (NB-05)
    Stopped --> [*]
```

agent-status runs for the `claude` agent alone (AST-01): for another agent the terminal is told nothing.
