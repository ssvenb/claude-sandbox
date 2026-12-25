# The small plugins' model

`small-plugins.smt2` models REQUIREMENTS.md's Plugins › ca-certs, › vpn (with › NetBird and
› AnyConnect), › agent-status, › data-mounts and › virtualization, and SECURITY.md's Plugins › vpn and
› virtualization (SPEC-45). It covers the checks the plugins' host stages make at a run's start and what
the run's container then gets. It also covers the agent's status as the terminal and the webhook hear
it, the VPN services' connections, and the run's end.

The diagram shows one run with all five plugins enabled and both VPN services listed. Each transition
is labelled with its condition and the requirements whose clauses give it. What the container gets once
it starts holds wherever the run goes, and is not drawn: the certificates and their variables CA-02,
CA-03; `NET_ADMIN` and `/dev/net/tun` VPN-05; the NetBird setup key NB-03, in a file in
`/run/credentials` NB-14, the PAT kept on the host NB-04, NB-11; the AnyConnect session cookie, server
host and fingerprint in a file in `/run/credentials` AC-08, SEC-79, the login kept on the host AC-04,
AC-05, the server pinned by its fingerprint AC-09; `/data` and its mode DM-01..DM-03; the Docker daemon,
`/dev/kvm` and QEMU VIRT-02, VIRT-05, VIRT-07, VIRT-09, VIRT-04. A project file's `.plugins["netbird"]`
is never read (VPN-07). The services connect each on its own (VPN-02): the NetBird and the AnyConnect
states are drawn one after the other, but one's failure leaves the other as it is.

```mermaid
stateDiagram-v2
    state "Host stages check" as Checks
    state "Run stopped with an error message" as Stopped
    state "Container booting" as Boot
    state "On the mesh" as Mesh
    state "Without the mesh" as NoMesh
    state "AnyConnect tunnel up" as Tunnel
    state "Agent running, split routes through the VPN" as Split
    state "Agent running, without the VPN" as NoVpn
    state "Status told" as Told
    state "Run ended" as Ended

    [*] --> Checks
    Checks --> Stopped : certificates directory missing or without a certificate (CA-04)
    Checks --> Stopped : a service of no known type or a second of one type, an auth missing or of another type (VPN-03, VPN-04)
    Checks --> Stopped : no /dev/net/tun, as the runtime port answers (VPN-06)
    Checks --> Stopped : a netbird-setup-key, which would enter the container (NB-06)
    Checks --> Stopped : netbird-pat with bad groups or keyExpiry, or the server fails (NB-08, NB-09, NB-10)
    Checks --> Stopped : AnyConnect server, routes or domains malformed, no openconnect (AC-02, AC-12, AC-17)
    Checks --> Stopped : AnyConnect login asks for more than username and password, or fails (AC-06, AC-07)
    Checks --> Stopped : docker without Sysbox (VIRT-03), kvm without /dev/kvm, as the runtime port answers (VIRT-06)
    Checks --> Boot : a non-certificate file skipped with a warning (CA-05), key minted (NB-03), logged in (AC-03)
    Boot --> Boot : own Docker daemon fails, warned (VIRT-08)
    Boot --> Boot : resolver of its containers does not start, warned once, daemon started all the same (VIRT-11)
    Boot --> Mesh : enrolled, briefed on its peer name (NB-02, NB-13)
    Boot --> NoMesh : enrolment fails, briefed, run goes on (NB-12)
    Mesh --> Tunnel : connected on the session (AC-01)
    NoMesh --> Tunnel : connected on the session (AC-01)
    Mesh --> NoVpn : connection fails, briefed, run goes on (AC-14)
    NoMesh --> NoVpn : connection fails, briefed, run goes on (AC-14)
    Tunnel --> Split : split-include or configured routes, briefed, the rest outside the VPN (AC-10, AC-11, AC-15)
    Tunnel --> Stopped : full tunnel and no routes: disconnected, routes named (AC-13)
    Split --> Told : hook event, terminal's agent_status (AST-02), silent without a terminal (AST-06)
    NoVpn --> Told : hook event (AST-02, AST-06)
    Told --> Told : session idle or waiting on the user, webhook POST generic or google-chat (AST-03, AST-04, AST-05)
    Told --> Told : the idle its start-up ends in, no POST (AST-03)
    Told --> Ended : run ends, fails or is interrupted
    Ended --> [*] : setup key and peers deleted, AnyConnect session logged out, failures warned (NB-05, AC-16)
    Stopped --> [*]
```

agent-status runs for the `claude` agent alone (AST-01): for another agent the terminal is told nothing.
SEC-80 (what the documentation says of the cookie) is not modelled.
