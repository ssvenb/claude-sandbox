"""What the services and the interfaces (layers 3, 4 and 5) share on YOUR machine and that is no
layer's own: where the checkout is, a refusal, a line for whoever watches. It uses nothing else of
the sandbox, so anything of those layers may use it.
"""
import sys
from pathlib import Path

SANDBOX = Path(__file__).resolve().parents[3]  # the sandbox checkout: run.sh, plugins/, agents/, drivers/


class Die(Exception):
    """A refusal, said as `❌ <message>` and exit status 1."""


def say(*lines, file=None):
    """A line for whoever watches the run. Flushed at once: what bash and docker print comes in
    between, and a chat session's stdout is a pipe."""
    print(*lines, file=file or sys.stdout, flush=True)
