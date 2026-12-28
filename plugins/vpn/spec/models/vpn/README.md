# The vpn plugin's model

`vpn.smt2` models this plugin's requirements, its security requirements among them: the checks its host stage makes at a run's start, the connections
of its two kinds of service, and the run's end. Whatever else may stop a run at its start is one "other stop".

Each transition is labelled with its condition and the requirements whose clauses give it. What the container gets once it starts holds wherever the run goes, and is not drawn: `NET_ADMIN` and `/dev/net/tun` VPN-05; the NetBird
setup key NB-03, in a file in `/run/credentials` NB-14, the PAT kept on the host NB-04, NB-11; the AnyConnect session cookie, server host and fingerprint in a
file in `/run/credentials` AC-08, SEC-79, the login kept on the host AC-04, AC-05, the server pinned by its fingerprint AC-09. An old section of the project file
is never read (VPN-07). The services connect each on its own (VPN-02): the states of the two are drawn one after the other, but one's failure leaves the other as it is.

```mermaid
stateDiagram-v2
    state "Host stage checks" as Checks
    state "Run stopped with an error message" as Stopped
    state "Container booting" as Boot
    state "On the mesh" as Mesh
    state "Without the mesh" as NoMesh
    state "AnyConnect tunnel up" as Tunnel
    state "Agent running, split routes through the VPN" as Split
    state "Agent running, without the VPN" as NoVpn
    state "Run ended" as Ended

    [*] --> Checks
    Checks --> Stopped : a service of no known type or a second of one type, an auth missing or of another type (VPN-03, VPN-04)
    Checks --> Stopped : no /dev/net/tun, as the runtime port answers (VPN-06)
    Checks --> Stopped : a netbird-setup-key, which would enter the container (NB-06)
    Checks --> Stopped : netbird-pat with bad groups or keyExpiry, or the server fails (NB-08, NB-09, NB-10)
    Checks --> Stopped : AnyConnect server, routes or domains malformed, no openconnect (AC-02, AC-12, AC-17)
    Checks --> Stopped : AnyConnect login asks for more than username and password, or fails (AC-06, AC-07)
    Checks --> Boot : key minted (NB-03), logged in (AC-03)
    Boot --> Mesh : enrolled, briefed on its peer name (NB-02, NB-13)
    Boot --> NoMesh : enrolment fails, briefed, run goes on (NB-12)
    Mesh --> Tunnel : connected on the session (AC-01)
    NoMesh --> Tunnel : connected on the session (AC-01)
    Mesh --> NoVpn : connection fails, briefed, run goes on (AC-14)
    NoMesh --> NoVpn : connection fails, briefed, run goes on (AC-14)
    Tunnel --> Split : split-include or configured routes, briefed, the rest outside the VPN (AC-10, AC-11, AC-15)
    Tunnel --> Stopped : full tunnel and no routes: disconnected, routes named (AC-13)
    Split --> Ended : run ends, fails or is interrupted
    NoVpn --> Ended : run ends, fails or is interrupted
    Ended --> [*] : setup key and peers deleted, AnyConnect session logged out, failures warned (NB-05, AC-16)
    Stopped --> [*]
```

SEC-80 (what the documentation says of the cookie) is not modelled.
