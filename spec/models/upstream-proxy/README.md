# The upstream-proxy's model

`upstream-proxy.smt2` models REQUIREMENTS.md's Plugins › upstream-proxy and SECURITY.md's Plugins ›
upstream-proxy (SPEC-33): how the sandbox's run checks a route at its start and starts, shares and
stops the host proxy, and how the proxy relays or refuses a request on the route.

The diagram shows one run, whichever driver started it, and one request on one of its routes. Each
transition is labelled with its condition and the requirements whose clauses give it. Which
containers get the route (UPX-10, UPX-11), what their variables hold (UPX-05, UPX-06, UPX-30) and
where the credential is kept (UPX-07, UPX-29) hold wherever the run goes on, and are not drawn.

```mermaid
stateDiagram-v2
    state "Plugin not run" as Idle
    state "Checking the routes" as Checking
    state "Checking the credential" as Credential
    state "Starting the host proxy" as Starting
    state "Sharing the running proxy" as Sharing
    state "Run stopped with an error message" as Stopped
    state "Container running, route reachable" as Up
    state "Request on the route" as Request
    state "Refused with 403" as R403
    state "Refused with 413" as R413
    state "Refused with 400" as R400
    state "Answered with 502" as R502
    state "Relayed with the credential" as Relayed
    state "Upstream's answer handed back" as Answered
    state "Proxy stopped" as ProxyStopped
    state "Proxy left to the other runs" as ProxyKept

    [*] --> Idle : no routes, no grants (UPX-02)
    [*] --> Stopped : grants set, with or without routes (UPX-32, UPX-02)
    [*] --> Checking : routes not empty (UPX-01)
    Checking --> Stopped : grants set, or auth with a key but credential, header, accessBoundary (UPX-32, SEC-38)
    Checking --> Stopped : routes invalid (UPX-31)
    Checking --> Credential : routes valid
    Credential --> Stopped : entry missing, of another type or lacking a field, or the file open to others (UPX-08)
    Credential --> Stopped : GCP token cannot be minted (UPX-23)
    Credential --> Starting : no run has the proxy running (UPX-24)
    Credential --> Sharing : another run has it running (UPX-24, UPX-25)
    Starting --> Up : sockets mounted read-only (UPX-03)
    Sharing --> Up : sockets mounted read-only (UPX-03)
    Up --> Request : a client calls the route's port
    Request --> R403 : method or path not listed (UPX-16, UPX-18)
    Request --> R403 : a dot segment, on every route (UPX-19)
    Request --> R413 : body over maxBodyBytes (UPX-33)
    Request --> R400 : body cut short of its Content-Length, or chunked and framed wrong or cut short (UPX-40)
    Request --> R502 : credential cannot be read or minted (UPX-34)
    Request --> Relayed : permitted (UPX-16, UPX-17), own auth headers dropped (UPX-36), the whole body, chunked or not (UPX-39)
    Relayed --> R502 : upstream unreachable or silent (UPX-35)
    Relayed --> Answered : to the route's upstream alone (UPX-20), through the host's HTTP(S)_PROXY where set (UPX-41), a 3xx not followed (UPX-21, UPX-38)
    R403 --> Up
    R413 --> Up
    R400 --> Up
    R502 --> Up
    Answered --> Up
    Up --> ProxyStopped : run ends, the last to use it (UPX-24)
    Up --> ProxyKept : run ends, another still shares it (UPX-24)
    ProxyStopped --> [*]
    ProxyKept --> [*]
    Stopped --> [*]
    Idle --> [*]
```

How the credential is sent on a relayed request: an `api-key` in `auth.header`, else as
`Authorization: Bearer` (UPX-04); an `oauth2-client`'s token as `Authorization: Bearer` (UPX-37); a
`gcp-service-account`'s token, minted with its `credentialFile` or else the application default
credentials (UPX-13), downscoped where the route sets `accessBoundary` (UPX-15); none where the route
names no credential (UPX-09).
