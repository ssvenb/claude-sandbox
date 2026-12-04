"""Layer 2, Docker orchestration, on YOUR machine: the only code that talks to the broker (layer 1).

    sandbox_docker.py  the host's Docker as claude-sandbox uses it: the broker where there is one,
                       `docker` itself otherwise. Imported flat (`import sandbox_docker`), and run as
                       a command by the shell side (spec.sh's `sandbox_docker`)
    image.py           the image: its tag per variant, whether it needs building, one build at a time
    stage.py           a host stage as a process: one bash that lives as long as the run does
    spec.sh            what a host stage is sourced with to hand the sandbox something: its env,
                       mounts, features, ports and build args, and what runs once the run is over

It knows no plugin, agent or service: those (layers 3 and 4) register what they need here, and the
driver interface (layer 5) says which of them run. The container's half is ../container.
"""
import sys
from pathlib import Path

SANDBOX = Path(__file__).resolve().parents[3]  # the sandbox checkout: run.sh, plugins/, agents/, drivers/
sys.path.insert(0, str(Path(__file__).resolve().parent))  # sandbox_docker, which is imported flat


class Die(Exception):
    """A refusal, said as `❌ <message>` and exit status 1."""


def say(*lines, file=None):
    """A line for whoever watches the run. Flushed at once: what bash and docker print comes in
    between, and a chat session's stdout is a pipe."""
    print(*lines, file=file or sys.stdout, flush=True)
