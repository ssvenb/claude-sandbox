"""Layer 3, the sandbox service, on YOUR machine: the one place a run's sandbox is built, started
and removed, and what a host stage is sourced with to hand it something. It has two sides, and
tests/test_architecture.py holds each file to its own:

  the stage helpers, for the plugin and agent interfaces (layer 4), the driver interface (layer 5)
  and the other services:

    spec.sh     what a host stage is sourced with: pass_*, sibling_pass, on_exit, after_host_stages,
                die, sandbox_docker; and how the stage talks with stage.py
    spec.py     the same helpers for a host stage's Python (a plugin.py's hooks), run in its shell
    docker.py   the host's Docker for a plugin's own host script (a container beside the sandbox,
                a command in it)

  the sandbox itself, for the driver interface alone:

    stage.py    a host stage as a process: one bash that lives as long as the run does, and the
                Python it asks for (a run's plugin.py hooks) run in this one
    sandbox.py  the run's image and container: built, started, removed, asked for

Only the services use layer 2 (src/orchestration: the Docker client and the image).
"""
