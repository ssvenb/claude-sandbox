# Who may reach what

One connection, as the gateway decides on it ([access.smt2](access.smt2)).

```mermaid
stateDiagram-v2
  [*] --> Asked : a connection comes in on a cable (SEC-162)
  [*] --> Refused : from outside every cable (SEC-165)
  Asked --> Refused : the policy does not name it (SEC-163, GATE-07, GATE-08)
  Asked --> Service : a service and operation that it names (GATE-07, SEC-164)
  Asked --> Sidecar : a sidecar that is ready (GATE-13)
  Asked --> SecretRoute : a secret route
  Asked --> ProgramRoute : a program route
  SecretRoute --> Refused : an escaped slash (UPX-19), a method or path that is not allowed (UPX-16), no valid secret (UPX-34)
  SecretRoute --> Upstream : else, with the secret (GATE-09)
  ProgramRoute --> Refused : its sidecar is not ready (GATE-12)
  ProgramRoute --> Sidecar : it is ready (GATE-10)
```
