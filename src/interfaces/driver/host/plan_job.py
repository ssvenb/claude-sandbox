"""The job `plan` (USR-02, USR-04; jobs.py): a run worked out from what its driver handed the sandbox service, in the user's executor's process, the one that opens
the user's own files for it. Core code alone, like user_jobs.py's: it loads no plugin's or agent's, is handed no token, and asks no service for anything.

Its input, one JSON object, is the service's:

    args        the run's arguments, as run.sh takes them (runs.parse)
    env         the environment the run is started with
    directory   the one it is started in, by which a run without a project or a project group is known; left out where the driver names none
    effort      the reasoning effort its starter asks for, if any
    record      the run's record, null for none
    files       the projects' files that the runs' records name (INST-138)

Its answer, what the service starts the session with:

    plan        the run's plan (plan.py)
    argv, ui    the run's process, in its container, and what its stdio is: "chat" or "terminal"
    key         what makes two sessions the same run (sessions.key)
    meta        what every list says of the session (sessions.py)
    locks       its branch's demo lock, where the run has a demo
    model, effort   those a chat's agent is told ahead of its first message (SET-75), null for none

Where there can be no plan it fails, and what it says then is what the driver's user reads."""
from __future__ import annotations

import contextlib
import json
import os
import re
import sys
from pathlib import Path

from common.host import Die

from . import config, runs, scopes
from .sessions import key

# A run's own branch (the sandbox's, SET-78: <prefix>/<yyyymmdd>-<RUN_ID>) carries its run's id.
PER_RUN = re.compile(r".+/[0-9]{8}-([0-9a-f]{6})")


def demo_locks(project, run_id, branch=""):
    """The demo lock of a project's branch, which a session with a demo holds ({name: what it is}),
    keyed on the project's name and the branch's. A session on a branch of its own (none
    given) holds its run's: the branch carries the run's id (PER_RUN), so whoever names that branch
    later contends with it, and nobody can before it is pushed. Its lock says nothing of
    what it is ("": its branch is not known here), so a refusal names the branch as the holder,
    started on it, does."""
    if not branch:
        return {f"demo {project} run {run_id}": ""}
    what = f"The demo of branch {branch} of {project}"
    locks = {f"demo {project} branch {branch}": what}
    if own := PER_RUN.fullmatch(branch):
        locks[f"demo {project} run {own[1]}"] = what
    return locks


def settings_dir(env: dict) -> str:
    """The sandbox's settings directory, this process's, which every run goes by. USR-24: refused where the run's starter names another."""
    own, named = scopes.settings_dir(dict(os.environ)), env.get("SANDBOX_SETTINGS_DIR")
    if named and Path(named).resolve() != own.resolve():
        raise Die(f"SANDBOX_SETTINGS_DIR names {named}, which is not the sandbox's settings directory, {own}: start the run without that variable, or run "
                  "./install.sh with it set to have the sandbox take that directory.")
    return str(own)


def worked_out(args: list, env: dict, directory: str = "", effort: str = "", record: dict | None = None, files=()) -> dict:
    if directory:
        with contextlib.suppress(OSError):  # a relative path in the environment is meant from there
            os.chdir(directory)
    try:
        opts = runs.parse(args)
    except runs.Usage as e:
        raise Die(str(e)) from None
    # Named in what the sessions that this run's agent starts are started with, too: they go by the same.
    # And the user's home is this process's: its starter's may be that of a container's image, which has nothing of the user's.
    plan = runs.plan_of(opts, {**env, "HOME": os.environ["HOME"], "SANDBOX_SETTINGS_DIR": settings_dir(env)}, directory, record, files)
    ran, run_id, chat, resumed = plan["run"]["env"], plan["run"]["env"]["RUN_ID"], opts["chat"], record if opts["resume"] and record else {}
    project, group, demo = opts["project"] or "", opts["group"] or "", ran["SANDBOX_DEMO"] == "1"
    # The demo's project and branch as the run goes by them, not as it was asked for: a resumed project group's are its record's. A run on no project has no project's file.
    name, branch = Path(ran.get("PROJECT_CONFIG_FILE") or "").stem, ran["RUN_BRANCH"]
    if (own := PER_RUN.fullmatch(branch)) and own[1] == run_id:  # on a branch of its own
        branch = ""
    # run.sh's says the role it takes where it was given none; any other driver's session with none has none (ORC-269).
    role = opts["role"] or (ran["SANDBOX_ROLE"] if directory else "")
    meta = {"project": project, "kind": "resume" if opts["resume"] else "run", "role": role, "branch": opts["branch"],
            **({"cwd": directory} if directory else {}), **({"demo": True} if demo else {}),
            **{k: v for k, v in (("group", group), ("parent", opts["parent"]), ("effort", effort), ("base", opts["base"]), ("target", opts["target"])) if v}}
    return {"plan": plan, "argv": runs.in_the_image([*runs.command(), *args]), "ui": "chat" if chat else "terminal",
            "key": key(project or directory, run_id, group), "meta": meta, "locks": demo_locks(name, run_id, branch) if demo and name else {},
            "model": config.last_model(resumed) if chat else None,
            "effort": config.picked_of(resumed).get("effort") or effort or None if chat else None}


def job() -> dict:
    return worked_out(**json.load(sys.stdin))
