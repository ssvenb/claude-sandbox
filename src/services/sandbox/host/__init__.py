"""Layer 3, the sandbox service, on YOUR machine: every session, and a run's sandbox, from what its hooks
hand it to its container.

    daemon.py    the service's daemon (its unit's command: service.json), the session daemon: its ops, every
                 run's spec and job (SBX-01..SBX-09), the runtime port for a run's plugins and agent, the
                 containers tied to a session (SBX-11..SBX-16), what the driver interface keeps (SBX-17..SBX-19)
    sessions.py  the sessions, each under its holder.py
    spec.py      a run's one spec, and what a hook may pass it
    planned.py   the files of a run's plan, laid out for its jobs
    sandbox.py   the run's image built, its container started and carried to who asks for it (SBX-03, SBX-10)

What a caller of the service uses is the service client's (src/interfaces/service/host/sandbox.py,
helpers.py). Only the services use layer 2 (src/orchestration: the runtime port and the storage port).
"""
