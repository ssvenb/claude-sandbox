"""The service interface: the base every service of layer 3 is built on (ARCHITECTURE.md, rule 8).

    wire.py        what goes over a service's connection: one JSON line a request and an answer, the
                   error kinds, where a service is (its address by its name), a caller's token
    connection.py  a connection to a service that has proved itself, for whoever calls one
    server/        the server half: a service daemon (its address, hello, its ops and their callers,
                   the runs the driver opens on it, its jobs for the job executors)

Its client half is layer 4's: the service client (src/interfaces/service), the one way any process
above layer 3 reaches a service. The standard library alone.
"""
