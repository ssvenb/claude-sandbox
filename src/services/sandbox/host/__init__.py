"""Layer 3, the sandbox service: every session, and a run's sandbox, from what its hooks hand it to its
containers.

    daemon.py    the service's daemon (its container's command: service.json), the session daemon: its ops, every
                 run's spec and job (SBX-01..SBX-09), the runtime port for a run's plugins and agent, the
                 containers tied to a session (SBX-11..SBX-16, SBX-38), what the driver interface keeps (SBX-17..SBX-19)
    contained.py the containers of a run's own processes, its session's, its executor's (SBX-32..SBX-35) and its plugins' (SBX-38),
                 and every service on the runs' networks (NET-01, NET-06)
    process.py   the first program of a plugin's process's container
    sessions.py  the sessions, each under its holder.py, the program of the run's container
    spec.py      a run's one spec, and what a hook may pass it
    planned.py   a run's plan, taken apart for the containers that are handed it
    sandbox.py   the run's image built, its container started and carried to who asks for it (SBX-03, SBX-10)

What a caller of the service uses is the service client's (src/interfaces/service/host/sandbox.py,
helpers.py). Only the services use layer 2 (src/orchestration: the runtime port and the storage port).
"""
