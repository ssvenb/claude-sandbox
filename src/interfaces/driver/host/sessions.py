"""Sessions, for a driver: the runs held on this machine, whoever started them. A run started here
does not live in the driver's process: it is a process of its own (runs.command()) under the
sandbox service's session daemon, which keeps its conversation, so it outlives the driver and any
other driver sees it and may talk to it.

    held = connect()                    the session daemon of this user: the sandbox service's
                                        daemon, in its container, which nothing here starts
                                        (INST-142): Failed, saying where to look, where it does not answer
    held.run(project, kind, run_id, …)  a chat session of a run: {"session": summary, "new": …}
    held.terminal(args, …)              the same run on a terminal of its own, to attach one's
                                        own to (terminal.py): what run.sh is in a terminal
    held.chat(args, …)                  the same run as a chat session, nothing attached to it: run.sh --chat
    held.wait(id)                       until that session has ended: its exit status
    held.list(), held.get(id), held.snapshot(id), held.prompt(id, …), held.tell(id, command),
    held.side(id, …), held.stop(id), held.remove(id), held.attach(id), held.watch()
    go_by(token)                        the driver's token, for the driver that has no file of it: run.sh, once and before connect() (SEC-125)
    held.plugins_of(project, run_id, group)   the plugins that run started with, its role's included
                                        (WEB-305): None where it is not open on the sandbox service

A summary's `meta` is what the run was asked for with (plan_job.py): {project, kind, role, branch}, and of a project group's
run its `group` (its project is ""), of one another run's agent started its `parent` (that run's id),
of one started at a reasoning effort its `effort` (start_session's; a pick in its composer is kept
with the run instead, config.pick()), of one with a demo (DEV-74) `demo`, of one run.sh started its `cwd`. A refusal is NotFound,
Conflict or a ValueError; Failed when the daemon cannot be reached.

A session with a demo holds its branch's demo lock while it runs (DEV-80): the daemon refuses to
start another that would hold it (Conflict, naming the holder: DEV-83, DEV-84), whichever driver
asks, before anything of it starts.

A driver hands over a run's arguments and the environment it is started with, and nothing of the user's files, which it does not open (USR-01): the sandbox
service has the user's executor work the run out from them (USR-02; plan_job.py). A run that cannot be (a setting that is wrong, a login that is not there) is
refused with a ValueError before there is a session.
"""
from __future__ import annotations

import os
import time

from interfaces.service.host import client as _services
from interfaces.service.host import sandbox as _client
from interfaces.service.host.sandbox import RUN_ID, Conflict, NotFound, pictures  # noqa: F401  what a driver hears a refusal as, and checks a first message with

from . import BRANCH
from .credentials import service_run
from .scopes import ROLE_NAME

Failed = _client.Failed

AGAIN = 0.5  # seconds between two tries to reach the daemon again


def arguments(project, kind, run_id, role="", branch="", group="", parent="", base="", target=""):
    """A chat session's run, as run.sh's arguments ask for it: its agent behind its chat bridge, as `role`,
    on `branch` if it has one, else on a branch of its own cut from `base` where given (GW-40), its
    work landing on `target` where given (SET-76); a project group's (`group`) instead of a project's, on
    `project` where given (ORC-231); started by the run `parent`'s agent. Its task goes as its first prompt."""
    of = (["--group", group] + (["--project", project] if project else [])) if group else ["--project", project]
    return [*of, "--resume" if kind == "resume" else "--run-id", run_id, "--chat"] \
        + (["--role", role] if role else []) + (["--branch", branch] if branch else []) \
        + (["--base", base] if base else []) + (["--target", target] if target else []) \
        + (["--parent", parent] if parent else [])


def key(project, run_id, group=""):
    """What makes two sessions the same run: the daemon hands back the live one rather than start
    a second container on its branch. A project group's run is its group's, apart from any project's."""
    return f"@{group}/{run_id}" if group else f"{project}/{run_id}"


class Sessions(_client.Client):
    """The session daemon, as a driver asks it."""
    NotFound, Conflict, Failed = NotFound, Conflict, Failed

    def run(self, project, kind, run_id, role="", branch="", info=None, task=None, images=None, group="", parent="", env=None,
            effort="", base="", target=""):
        """A chat session of `project`'s run `run_id`, new (`kind` run) or resumed (resume), with
        this process's environment (or `env`): {"session": its summary, "new": whether it was
        started now} (the live one of that run otherwise). `info` is what its agent offered the
        last time (models, commands), shown until it says so itself; `task` and `images` are a new
        one's first message. With `group`, a project group's run (on `project` where given, ORC-231); with `parent`,
        one the run of that id started; with `base`, on a new branch cut from that one (GW-40, kept in
        its meta, for whoever resumes it before it pushed); with `target`, its work landing on that branch
        (SET-76, kept in its meta, for whoever resumes it); with `effort`, at that reasoning effort (kept in its meta, for
        whoever resumes it to start it at the same again). A resumed one runs on the model and at the
        effort last picked in its composer, where one was (SET-75, ORC-86: the later pick wins over
        `effort`), and on the model it last ran with (picked, else started on), as its record has them (plan_job.py):
        its agent is told them ahead of its first message, and warns of a model it no longer offers,
        staying on its role's current one (WEB-219)."""
        if kind not in ("run", "resume") or not RUN_ID.fullmatch(run_id or ""):
            raise ValueError("kind must be run or resume, with a 6-hex-char run_id")
        if branch and not BRANCH.fullmatch(branch):
            raise ValueError("a branch is a branch's name")
        if not (group or project) or (group and (base or (branch and not project) or not ROLE_NAME.fullmatch(group))):
            raise ValueError("a run is a project's, or a project group's (on a project where it has a branch; no base)")
        if base and (branch or not BRANCH.fullmatch(base)):
            raise ValueError("a base is a branch's name, for a run on a branch of its own")
        if target and not BRANCH.fullmatch(target):
            raise ValueError("a target is a branch's name")
        if parent and not RUN_ID.fullmatch(parent):
            raise ValueError("a parent is a run's id")
        if live := self.live(key(project, run_id, group)):
            return {"session": live, "new": False}
        return self.start(args=arguments(project, kind, run_id, role, branch, group, parent, base, target), env=dict(os.environ if env is None else env),
                          run_id=run_id, effort=effort or None, info=info, prompt={"text": task or "", "images": images} if task or images else None)

    def live(self, key_):
        """The live session of the run that `key_` is, None for none: what start() would answer, asked first, for its settings may be gone by now (INST-116)."""
        return next((s for s in self.list() or () if s.get("key") == key_ and s.get("exit") is None), None)

    def terminal(self, args, *, size=None, title="", **of):
        """A run on a terminal of its own, to attach to (terminal.attach): `args` are run.sh's, the
        run's id among them, and it starts in this process's directory with
        its environment; `of`: what they say of the run, whose `run_id`, `project` and `group` tell which one it is. {"session": its summary, "new": whether it was started now}. Without a
        project the directory is what makes it one run."""
        return self._own(args, size=size, title=title, **of)

    def chat(self, args, **of):
        """The same as a chat session (`args` with run.sh's --chat among them), which outlives this process as each does (INST-111)."""
        return self._own(args, **of)

    def _own(self, args, *, run_id, project="", group="", size=None, title="", **_):
        if not RUN_ID.fullmatch(run_id or ""):
            raise ValueError("a run id is 6 hex chars")
        where = os.getcwd()
        if live := self.live(key(project or where, run_id, group)):
            return {"session": live, "new": False}
        return self.start(args=args, env=dict(os.environ), directory=where, run_id=run_id, size=size, title=title)

    def wait(self, sid):
        """Until the session has ended: its exit status, as a shell has it. A daemon that goes meanwhile (an update) is waited for;
        NotFound for a session that is deleted."""
        while True:
            try:
                for message in self.watch():
                    listed = message.get("ok") if "ok" in message else [message["session"]] if "session" in message else []
                    if message.get("gone") == sid or "ok" in message and sid not in [s["id"] for s in listed]:
                        raise NotFound(f"session {sid} was deleted")
                    for s in listed:
                        if s["id"] == sid and s["exit"] is not None:
                            return s["exit"] if s["exit"] >= 0 else 128 - s["exit"]
            except Failed:
                pass
            time.sleep(AGAIN)

    def plugins_of(self, project, run_id, group=""):
        """The plugins `project`'s run `run_id` (a project group's with `group`) started with, its
        role's included (WEB-305): what its open run on the sandbox service keeps, under its id there
        (service_run), else under its RUN_ID. None where it is not open there."""
        if not RUN_ID.fullmatch(run_id or ""):
            return None
        on = service_run(run_id, f"@{group}" if group else project)
        found = self.run_plugins(on)
        return found if found is not None else self.run_plugins(run_id)

    def find(self, name):
        """The session `name` names: by its id, or by its run's (the live one first). NotFound without one."""
        listed = self.list()
        for s in sorted(listed, key=lambda s: s["exit"] is not None):
            if name in (s["id"], s["run_id"]):
                return s
        raise NotFound(f"no session {name!r}: `--list` says which there are")


def go_by(token: str) -> None:
    """This process is the driver by `token` from now on, at every service; it stays in its memory."""
    _services.hold({"driver": token})


def connect(env=None) -> Sessions:
    """The session daemon of this user, at its address in `env` (this process's: SVC-71)."""
    return Sessions(env)
