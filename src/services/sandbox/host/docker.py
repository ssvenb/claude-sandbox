"""The host's Docker, for a plugin's or an agent's own host script: through the broker where there
is one, as `sandbox_docker` (spec.py) is for its helpers. One of the sandbox service's stage helpers.

    from services.sandbox.host import docker
    docker.connect().exec(f"sandbox-{run_id}", ["true"])
"""
import orchestration.host  # noqa: F401  puts layer 2's flat module on the path
from sandbox_docker import DockerFailed, NoSuchContainer, Refused, connect, spec  # noqa: E402,F401
