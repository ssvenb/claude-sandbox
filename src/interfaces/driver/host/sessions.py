"""Sessions, for a driver: the runs held on this machine, whoever started them. A run started here
does not live in the driver's process: it is a process of its own (runs.command()) under the
sandbox service's session daemon, which keeps its conversation, so it outlives the driver and any
other driver sees it and may talk to it.

    held = connect()                    the session daemon of this user: the sandbox service's
                                        daemon, its systemd user unit, which nothing here starts
                                        (INST-142): Failed, naming the unit, where it does not answer
    held.run(project, kind, run_id, …)  a chat session of a run: {"session": summary, "new": …}
    held.terminal(args, …)              the same run on a terminal of its own, to attach one's
                                        own to (terminal.py): what run.sh is in a terminal
    held.list(), held.get(id), held.snapshot(id), held.prompt(id, …), held.tell(id, command),
    held.side(id, …), held.stop(id), held.remove(id), held.attach(id), held.watch()
    held.plugins_of(project, run_id, group)   the plugins that run started with, its role's included
                                        (WEB-305): None where it is not open on the sandbox service

A summary's `meta` is what run() was given: {project, kind, role, branch}, and of a project group's
run its `group` (its project is ""), of one another run's agent started its `parent` (that run's id),
of one started at a reasoning effort its `effort` (start_session's; a pick in its composer is kept
with the run instead, config.pick()), of one with a demo (DEV-74) `demo`. A refusal is NotFound,
Conflict or a ValueError; Failed when the daemon cannot be reached.

A session with a demo holds its branch's demo lock while it runs (DEV-80): the daemon refuses to
start another that would hold it (Conflict, naming the holder: DEV-83, DEV-84), whichever driver
asks, before anything of it starts.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from interfaces.service.host import sandbox as _client
from interfaces.service.host.sandbox import RUN_ID, Conflict, NotFound, pictures  # noqa: F401  what a driver hears a refusal as, and checks a first message with

from . import BRANCH, config, runs
from .credentials import service_run
from .scopes import ROLE_NAME

Failed = _client.Failed

# A run's own branch (the sandbox's, SET-78: <prefix>/<yyyymmdd>-<RUN_ID>) carries its run's id.
PER_RUN = re.compile(r".+/[0-9]{8}-([0-9a-f]{6})")


def demo_locks(project, run_id, branch=""):
    """The demo lock of a project's branch, which a session with a demo holds ({name: what it is}),
    keyed on the project's name and the branch's (DEV-80). A session on a branch of its own (none
    given) holds its run's: the branch carries the run's id (PER_RUN), so whoever names that branch
    later contends with it (DEV-82), and nobody can before it is pushed. Its lock says nothing of
    what it is ("": its branch is not known here), so a refusal names the branch as the holder,
    started on it, does (DEV-84)."""
    if not branch:
        return {f"demo {project} run {run_id}": ""}
    what = f"The demo of branch {branch} of {project}"
    locks = {f"demo {project} branch {branch}": what}
    if own := PER_RUN.fullmatch(branch):
        locks[f"demo {project} run {own[1]}"] = what
    return locks


def command(project, kind, run_id, role="", branch="", group="", parent="", base="", target=""):
    """A chat session's run, as a process of its own: its agent behind its chat bridge, as `role`,
    on `branch` if it has one, else on a branch of its own cut from `base` where given (GW-40), its
    work landing on `target` where given (SET-76); a project group's (`group`) instead of a project's, on
    `project` where given (ORC-231); started by the run `parent`'s agent. Its task goes as its first prompt."""
    of = (["--group", group] + (["--project", project] if project else [])) if group else ["--project", project]
    return [*runs.command(), *of, "--resume" if kind == "resume" else "--run-id", run_id, "--chat"] \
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
        `effort`), and on the model it last ran with (picked, else started on: config.last_model):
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
        env = dict(os.environ) if env is None else env
        picked = config.read_picked(env, run_id) if kind == "resume" else {}
        model = config.last_model({**(config.read_pinned(env, run_id) or {}), "picked": picked}) if kind == "resume" else None
        demo, _ = runs.demo(project, role, group, run_id, kind == "resume", env=env)
        meta = {"project": project, "kind": kind, "role": role, "branch": branch,
                **({"group": group} if group else {}), **({"parent": parent} if parent else {}),
                **({"effort": effort} if effort else {}), **({"base": base} if base else {}),
                **({"target": target} if target else {}), **({"demo": True} if demo else {})}
        return self.start(argv=command(project, kind, run_id, role, branch, group, parent, base, target), cwd=Path.home(),
                          effort=picked.get("effort") or effort or None, model=model, env=env, ui="chat", run_id=run_id,
                          key=key(project, run_id, group), meta=meta, info=info,
                          prompt={"text": task or "", "images": images} if task or images else None,
                          locks=demo_locks(project, run_id, branch) if demo and project else None)


    def terminal(self, args, *, project="", kind="run", run_id, role="", branch="", title="", size=None, group="", parent="",
                 sets=None):
        """A run on a terminal of its own, to attach to (terminal.attach): `args` are run.sh's, the
        run's id among them (`sets` its --set ones), and it starts in this process's directory with
        its environment. {"session": its summary, "new": whether it was started now}. Without a
        project the directory is what makes it one run."""
        if not RUN_ID.fullmatch(run_id or ""):
            raise ValueError("a run id is 6 hex chars")
        where = os.getcwd()
        demo, taken = runs.demo(project, role, group, run_id, kind == "resume", sets)
        # Without --project, the project's file (PROJECT_CONFIG_FILE) names it.
        name = project or Path(os.environ.get("PROJECT_CONFIG_FILE") or "").stem
        return self.start(argv=[*runs.command(), *args], cwd=where, env=dict(os.environ), ui="terminal", run_id=run_id,
                          key=key(project or where, run_id, group), title=title, size=size,
                          meta={"project": project, "kind": kind, "role": role or taken, "branch": branch, "cwd": where,
                                **({"group": group} if group else {}), **({"parent": parent} if parent else {}),
                                **({"demo": True} if demo else {})},
                          locks=demo_locks(name, run_id, branch) if demo and name and not group else None)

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


def connect(folder=None) -> Sessions:
    """The session daemon of this user: its sessions under ~/.local/state/claude-sandbox/sessions
    (or `folder`)."""
    return Sessions(folder)
