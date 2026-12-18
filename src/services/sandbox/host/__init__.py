"""Layer 3, the sandbox service, on YOUR machine: the one place a run's sandbox is built, started
and removed, and what a host stage's hooks hand it something with. It has two sides, and
tests/unit/test_architecture.py holds each file to its own:

  the stage helpers, for the plugin and agent interfaces (layer 4), the driver interface (layer 5)
  and the other services:

    spec.py     the run's one spec, and the helpers a host stage's hooks (an agent.py's, a plugin.py's)
                hand it with: pass_*, pass_socket, sibling_pass, on_exit, after_host_stages, die,
                sandbox_docker; in the run's job each one the service's op too (RemoteSpec)
    docker.py   the host's Docker for a plugin's own host script (a container beside the sandbox,
                a command in it)
    client.py   the service's typed wrappers: the sessions and a run (the driver's), a run's job's own

  the sandbox itself, for the driver interface alone:

    stage.py    a run's host stage, in the run's job (no shell): its spec, what is left for after
                every host stage, its exit hooks once the run is over, a signal acted on at once
    sandbox.py  the run's image and container: built, started, removed, asked for

  the service's daemon (daemon.py, its unit's command: service.json), the session daemon: every
  session (sessions.py, each under its holder.py) and every run's spec and job (SBX-01..SBX-08).

Only the services use layer 2 (src/orchestration: the Docker client and the image).
"""
