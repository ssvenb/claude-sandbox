"""The other half of the runtime port's Docker adapter: the installers' part, which no service has (stack.py's; the services' half is docker.py, and their image has that alone, STK-38).

    root_stack            root's own program for the stack (layer 1, src/broker/stack.py), for what of a manifest, an option or a flag can be checked as the user, before root is asked
    stack(op, args)       the broker's operations on the stack, on their own socket (SEC-123)
    unfit(path, source, write, home)    why root's program would not mount that
"""
from __future__ import annotations

import os

from . import Refused
from .docker import BrokerDocker, _errors, api, broker_socket  # which puts layer 1 on the path of what follows

import mounts as root_mounts  # noqa: E402  what root's program goes by
import stack as root_stack  # noqa: E402

STACK_SOCKET = "/run/claude-sandbox-host/stack.sock"  # where the broker answers the stack's operations alone (SEC-123), unless CLAUDE_SANDBOX_STACK names another


def stack(op, args=None, env=None):
    """The broker's `stack.up`, `stack.status` or `stack.token` (ARCHITECTURE.md › The stack): install.sh's and run.sh's alone (stack.py)."""
    path = broker_socket(env, "CLAUDE_SANDBOX_STACK", STACK_SOCKET)
    if path is None:
        raise Refused("the Docker broker there is answers nothing about the sandbox's containers")
    with _errors():
        return BrokerDocker(path).op(f"stack.{op}", args or {})


def unfit(path, source, write, home):
    """Why root's program would not mount `source` at `path` in the user's executor's container for the caller (SEC-109, SEC-122), as far as that can be told as
    the user, before the image is there; None where it would."""
    if why := root_stack.unfit(path, home) or root_stack.unfit(source, home):
        return why
    try:
        os.close(root_mounts.open_users(source, os.getuid(), write))
    except api.Refused as e:
        return str(e)
    return None
