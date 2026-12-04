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

Plugins and agents stay shell: their host.sh and web.sh are sourced by one bash process per run.
"""
import re
import sys
from pathlib import Path

SANDBOX = Path(__file__).resolve().parent.parent.parent  # the sandbox checkout: run.sh, plugins/, agents/
sys.path.insert(0, str(SANDBOX / "src/contract/host"))  # sandbox_docker: the host's Docker, through the broker or not


# A branch `run.sh --branch` takes: a git branch's name, never one that git or a shell would read
# as more (an option, a range, a path out of refs/heads).
BRANCH = re.compile(r"(?!-)(?!.*\.\.)(?!.*//)(?!.*\.lock$)[A-Za-z0-9._/-]{1,200}(?<![./])")


class Die(Exception):
    """A refusal, said as `❌ <message>` and exit status 1."""


def say(*lines, file=None):
    """A line for whoever watches the run. Flushed at once: what bash and docker print comes in
    between, and a chat session's stdout is a pipe."""
    print(*lines, file=file or sys.stdout, flush=True)
