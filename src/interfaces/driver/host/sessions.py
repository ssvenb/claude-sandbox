"""Sessions, for a driver: the runs held on this machine, whoever started them. A run started here
does not live in the driver's process: it is a process of its own (runs.command()) under the
sandbox service's session daemon, which keeps its conversation, so it outlives the driver and any
other driver sees it and may talk to it.

    held = connect()                    the session daemon of this user (started when none answers)
    held.run(project, kind, run_id, …)  a chat session of a run: {"session": summary, "new": …}
    held.list(), held.get(id), held.snapshot(id), held.prompt(id, …), held.tell(id, command),
    held.side(id, …), held.stop(id), held.remove(id), held.attach(id), held.watch()

A summary's `meta` is what run() was given: {project, kind, role, branch}. A refusal is NotFound,
Conflict or a ValueError; Failed when the daemon cannot be reached.
"""
from __future__ import annotations

import os
from pathlib import Path

from services.sandbox.host import client as _client
from services.sandbox.host.sessions import RUN_ID, Conflict, NotFound, pictures  # noqa: F401  what a driver hears a refusal as, and checks a first message with

from . import BRANCH, runs

Failed = _client.Failed


def command(project, kind, run_id, role="", branch=""):
    """A chat session's run, as a process of its own: its agent behind its chat bridge, as `role`,
    on `branch` if it has one. Its task goes as its first prompt."""
    return [*runs.command(), "--project", project, "--resume" if kind == "resume" else "--run-id", run_id, "--chat"] \
        + (["--role", role] if role else []) + (["--branch", branch] if branch else [])


def key(project, run_id):
    """What makes two sessions the same run: the daemon hands back the live one rather than start
    a second container on its branch."""
    return f"{project}/{run_id}"


class Sessions(_client.Client):
    """The session daemon, as a driver asks it."""

    def run(self, project, kind, run_id, role="", branch="", info=None, task=None, images=None):
        """A chat session of `project`'s run `run_id`, new (`kind` run) or resumed (resume), with
        this process's environment: {"session": its summary, "new": whether it was started now}
        (the live one of that run otherwise). `info` is what its agent offered the last time
        (models, commands), shown until it says so itself; `task` and `images` are a new one's
        first message."""
        if kind not in ("run", "resume") or not RUN_ID.fullmatch(run_id or ""):
            raise ValueError("kind must be run or resume, with a 6-hex-char run_id")
        if branch and not BRANCH.fullmatch(branch):
            raise ValueError("a branch is a branch's name")
        return self.start(argv=command(project, kind, run_id, role, branch), cwd=Path.home(), env=dict(os.environ),
                          ui="chat", run_id=run_id, key=key(project, run_id),
                          meta={"project": project, "kind": kind, "role": role, "branch": branch}, info=info,
                          prompt={"text": task or "", "images": images} if task or images else None)


def connect(folder=None) -> Sessions:
    """The session daemon of this user: its sessions under ~/.local/state/claude-sandbox/sessions
    (or `folder`)."""
    return Sessions(folder)
