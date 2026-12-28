"""The job `plan` (USR-02, USR-04; jobs.py): a run worked out from what its driver handed the sandbox service and from what the services keep of what the user has entered,
of which it asks them as the stack's executor (entered.py). Core code alone: it loads no plugin's or agent's, and is handed no token.

Its input, one JSON object, is the service's:

    args        the run's arguments, as run.sh takes them (runs.parse)
    env         the environment the run is started with
    directory   the one it is started in, by which a run without a project or a project group is known; left out where the driver names none
    effort      the reasoning effort its starter asks for, if any
    record      the run's record, null for none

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

from common.host import Die

from . import config, entered, runs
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


def worked_out(args: list, env: dict, directory: str = "", effort: str = "", record: dict | None = None) -> dict:
    if directory:
        with contextlib.suppress(OSError):  # a relative path in the environment is meant from there
            os.chdir(directory)
    try:
        opts = runs.parse(args)
    except runs.Usage as e:
        raise Die(str(e)) from None
    entered.of(dict(os.environ))  # asked first, and so for all of it, as this job knows the services: a terminal's `env` names neither their addresses nor the HOME where the token is (USR-16)
    plan = runs.plan_of(opts, env, directory, record)
    ran, run_id, chat, resumed = plan["run"]["env"], plan["run"]["env"]["RUN_ID"], opts["chat"], record if opts["resume"] and record else {}
    project, group, demo = opts["project"] or "", opts["group"] or "", ran["SANDBOX_DEMO"] == "1"
    # The demo's project and branch as the run goes by them, not as it was asked for: a resumed project group's are its record's. A run on no project has no project's file.
    name, branch = config.project_name(ran.get("PROJECT_CONFIG_FILE") or ""), ran["RUN_BRANCH"]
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
