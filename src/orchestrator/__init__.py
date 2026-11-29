"""The orchestrator: what `run.sh` does on YOUR machine, before and around `docker run`.

    config.py   a project's file (~/.config/claude-sandbox/projects/<name>.json), and the settings it layers
    agents.py   which agent runs, and the version its image installs
    plugins.py  which plugins run: discovery, enablement, validation
    auth.py     the named authentications (~/.config/claude-sandbox/auth.json) plugins take
    stage.py    the plugins' own host.sh / web.sh, sourced by bash (src/contract/host/stage.sh)
    image.py    the image's build: its tag per variant, whether it is needed, one at a time, the build cache
    main.py     the command line, and the run itself
    kernel.json the sandbox's own settings, declared as plugins declare theirs

The rest of the core, beside it under src/:

    contract/   what a plugin's or an agent's scripts are sourced with: host/ on this machine,
                container/ in the image
    boot/       the container's root stage and agent stage
    services/   core features, host and container side together: settings/, chat/
    shared/     helpers of more than one of those

Plugins and agents stay shell: their host.sh and web.sh are sourced by one bash process per run.
"""
import os
import sys
from pathlib import Path

SANDBOX = Path(__file__).resolve().parent.parent.parent  # the sandbox checkout: run.sh, plugins/, agents/
DOCKER_CLIENT = SANDBOX / "src/contract/host/bin"  # its `docker`: through the broker where there is one (#154)


def with_docker_client(path: str) -> str:
    """PATH with DOCKER_CLIENT first, so every `docker` the run and the web UI's server call, and
    what they start (the plugins' stages, their web commands and servers), is the broker's client."""
    rest = [p for p in path.split(os.pathsep) if p and p != str(DOCKER_CLIENT)]
    return os.pathsep.join([str(DOCKER_CLIENT), *rest])


class Die(Exception):
    """A refusal, said as `❌ <message>` and exit status 1."""


def say(*lines, file=None):
    """A line for whoever watches the run. Flushed at once: what bash and docker print comes in
    between, and a chat session's stdout is a pipe."""
    print(*lines, file=file or sys.stdout, flush=True)
