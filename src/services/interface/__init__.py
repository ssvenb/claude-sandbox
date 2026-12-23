"""The service interface: the base every service of layer 3 is built on (ARCHITECTURE.md, rule 8).

    wire.py     what goes over a service's socket: one JSON line a request and an answer, the
                error kinds, where a service's socket is, a caller's token
    server/     the server half: a service daemon (its socket, hello, its ops and their callers,
                the runs the driver opens on it, the job runner)

Its client half is layer 4's: the service client (src/interfaces/service), the one way any process
above layer 3 reaches a service. The standard library alone.
"""
