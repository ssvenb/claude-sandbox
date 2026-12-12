"""Layer 2, Docker orchestration, on YOUR machine: the only code that talks to the broker (layer 1).

    sandbox_docker.py  the host's Docker as claude-sandbox uses it: the broker where there is one,
                       `docker` itself otherwise. Imported flat (`import sandbox_docker`), and run as
                       a command by the sandbox service's stage helpers (spec.py's `sandbox_docker`)
    image.py           the image: its tag per variant, whether it needs building, one build at a time

It knows no plugin, agent or service, and only the services (layer 3) use it: what a plugin, an
agent or the driver interface needs of Docker, the sandbox service (src/services/sandbox) hands
them. The container's half is ../container.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # sandbox_docker, which is imported flat
